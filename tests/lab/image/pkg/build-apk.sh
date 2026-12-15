#!/bin/sh
# The same packages as build.sh, for APK. They are signed with a key made here.
set -eu
repo=$1
src=$(cd "$(dirname "$0")" && pwd)
dir=$repo/$(apk --print-arch)
mkdir -p "$dir"
openssl genrsa -out /tmp/lab.rsa 2048
openssl rsa -in /tmp/lab.rsa -pubout -out "$repo/lab.rsa.pub"
cp "$repo/lab.rsa.pub" /etc/apk/keys/
for version in 1.0 2.0; do
  lib=/tmp/lib-$version app=/tmp/app-$version
  mkdir -p "$lib/usr/lib/lab" "$app/usr/lib/lab" "$app/etc/init.d"
  echo "const char *lab_version(void) { return \"$version\"; }" > /tmp/lab.c
  gcc -shared -fPIC -nostdlib -o "$lib/usr/lib/lab/liblab.so" /tmp/lab.c
  install -m 755 "$src/server.py" "$app/usr/lib/lab/server.py"
  echo "$version" > "$app/usr/lib/lab/VERSION"
  echo "# lab-app $version defaults" > "$app/etc/lab-app.conf"
  cat > "$app/etc/init.d/lab-app" <<'EOF'
#!/sbin/openrc-run
command=/usr/bin/python3
command_args=/usr/lib/lab/server.py
command_background=true
pidfile=/run/lab-app.pid
EOF
  chmod 755 "$app/etc/init.d/lab-app"
  for name in lib app; do
    depends=; [ "$name" = lib ] || depends="--info depends:lab-lib"
    # shellcheck disable=SC2086
    apk mkpkg --sign-key /tmp/lab.rsa --info "name:lab-$name" --info "version:$version-r0" --info "arch:$(apk --print-arch)" \
      --info "description:Test package" --info "license:MIT" $depends --files "/tmp/$name-$version" --output "$dir/lab-$name-$version-r0.apk"
  done
done
cd "$dir"
apk mkndx --sign-key /tmp/lab.rsa --output Packages.adb ./*.apk
