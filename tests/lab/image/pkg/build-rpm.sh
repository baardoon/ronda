#!/bin/sh
# The same packages as build.sh, for DNF. The library update has a security advisory.
set -eu
repo=$1
src=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$repo"
for version in 1.0 2.0; do
  echo "const char *lab_version(void) { return \"$version\"; }" > /tmp/lab.c
  gcc -shared -fPIC -nostdlib -o /tmp/liblab.so /tmp/lab.c
  echo "$version" > /tmp/VERSION
  echo "# lab-app $version defaults" > /tmp/lab-app.conf
  cat > /tmp/lab.spec <<EOF
%global debug_package %{nil}
%global __requires_exclude .*
Name: lab-app
Version: $version
Release: 1
Summary: Test package
License: MIT
Requires: lab-lib
%description
Test package
%package -n lab-lib
Summary: Test library
%description -n lab-lib
Test library
%install
install -D -m 755 $src/server.py %{buildroot}/usr/lib/lab/server.py
install -D -m 644 /tmp/VERSION %{buildroot}/usr/lib/lab/VERSION
install -D -m 644 $src/lab-app.service %{buildroot}/usr/lib/systemd/system/lab-app.service
install -D -m 644 /tmp/lab-app.conf %{buildroot}/etc/lab-app.conf
install -D -m 755 /tmp/liblab.so %{buildroot}/usr/lib/lab/liblab.so
%files
/usr/lib/lab/server.py
/usr/lib/lab/VERSION
/usr/lib/systemd/system/lab-app.service
%config(noreplace) /etc/lab-app.conf
%files -n lab-lib
/usr/lib/lab/liblab.so
EOF
  rpmbuild -bb --define "_rpmdir $repo" --define "_build_id_links none" /tmp/lab.spec
done
arch=$(uname -m)
createrepo_c "$repo"
cat > /tmp/updateinfo.xml <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<updates><update from="lab@example.com" status="final" type="security" version="1">
<id>LAB-2026-1</id><title>lab-lib</title><severity>Important</severity><issued date="2026-01-01 00:00:00"/>
<description>Test advisory</description><pkglist><collection short="lab"><name>lab</name>
<package name="lab-lib" version="2.0" release="1" epoch="0" arch="$arch" src="lab-app-2.0-1.src.rpm"><filename>lab-lib-2.0-1.$arch.rpm</filename></package>
</collection></pkglist></update></updates>
EOF
modifyrepo_c /tmp/updateinfo.xml "$repo/repodata"
