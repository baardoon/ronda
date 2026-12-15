#!/bin/sh
# Builds lab-app and lab-lib, versions 1.0 and 2.0, and a repository with them.
set -eu
repo=$1
src=$(dirname "$0")
arch=$(dpkg --print-architecture)

control() { # dir name version extra
  mkdir -p "$1/DEBIAN"
  printf 'Package: %s\nVersion: %s\nArchitecture: %s\nMaintainer: Lab <lab@example.com>\nDescription: Test package\n%b' \
    "$2" "$3" "$arch" "$4" > "$1/DEBIAN/control"
}

mkdir -p "$repo/pool/stable" "$repo/pool/stable-security"
for version in 1.0 2.0; do
  lib=/tmp/lib-$version
  control "$lib" lab-lib "$version" ''
  mkdir -p "$lib/usr/lib/lab"
  echo "const char *lab_version(void) { return \"$version\"; }" > /tmp/lab.c
  gcc -shared -fPIC -nostdlib -o "$lib/usr/lib/lab/liblab.so" /tmp/lab.c
  dpkg-deb --root-owner-group -b "$lib" "$repo/pool/stable-security/"

  app=/tmp/app-$version
  control "$app" lab-app "$version" 'Depends: lab-lib\n'
  mkdir -p "$app/usr/lib/lab" "$app/usr/lib/systemd/system" "$app/etc"
  install -m 755 "$src/server.py" "$app/usr/lib/lab/server.py"
  echo "$version" > "$app/usr/lib/lab/VERSION"
  cp "$src/lab-app.service" "$app/usr/lib/systemd/system/"
  echo "# lab-app $version defaults" > "$app/etc/lab-app.conf"
  echo /etc/lab-app.conf > "$app/DEBIAN/conffiles"
  dpkg-deb --root-owner-group -b "$app" "$repo/pool/stable/"
done

cd "$repo"
for suite in stable stable-security; do
  dir=dists/$suite/main/binary-$arch
  mkdir -p "$dir"
  apt-ftparchive packages "pool/$suite" > "$dir/Packages"
  apt-ftparchive -o APT::FTPArchive::Release::Label=Lab \
    -o APT::FTPArchive::Release::Suite="$suite" \
    -o APT::FTPArchive::Release::Codename="$suite" \
    -o APT::FTPArchive::Release::Components=main \
    -o APT::FTPArchive::Release::Architectures="$arch" \
    release "dists/$suite" > /tmp/Release
  mv /tmp/Release "dists/$suite/Release"
done
