#!/bin/sh
# Installs the last version, or repairs an installation without touching its data.
#   sh install.sh [--listen ADDRESS] [--port PORT] [--dir FOLDER] [--no-updater]
set -eu
umask 022
REPOSITORY=baardoon/ronda
NAME=ronda
DIR=/opt/$NAME LISTEN=127.0.0.1 PORT=8080 UPDATER=yes
fail() { echo "$*" >&2; exit 1; }
while [ $# -gt 0 ]; do
    case "$1" in
        --listen) LISTEN=${2:?}; shift 2 ;;
        --port) PORT=${2:?}; shift 2 ;;
        --dir) DIR=${2:?}; shift 2 ;;
        --no-updater) UPDATER=no; shift ;;
        *) fail "Unknown option: $1" ;;
    esac
done
[ "$(id -u)" = 0 ] || fail "Run it as root."
command -v curl >/dev/null || fail "curl is missing."
docker compose version >/dev/null 2>&1 || fail "Docker with Compose is missing: https://docs.docker.com/engine/install/"
docker info >/dev/null 2>&1 || fail "Docker is not running."

VERSION=${VERSION:-$(curl -fsSL "https://api.github.com/repos/$REPOSITORY/releases/latest" | sed -n 's/.*"tag_name": *"v\([0-9.]*\)".*/\1/p')}
[ -n "$VERSION" ] || fail "The last version could not be found."
FROM=${FROM:-https://raw.githubusercontent.com/$REPOSITORY/v$VERSION}

mkdir -p "$DIR/updater"
cd "$DIR"
for file in compose.yaml updater/update.sh; do
    curl -fsSL "$FROM/$file" -o "$file.new"
    mv "$file.new" "$file"
done
chmod 755 updater/update.sh
if [ -f .env ]; then
    echo "It was already installed: its settings and version stay."
else
    printf 'VERSION=%s\nLISTEN=%s\nPORT=%s\n' "$VERSION" "$LISTEN" "$PORT" > .env
fi
# What this shell has set must not win over .env.
compose() { env -u VERSION -u LISTEN -u PORT -u IMAGE docker compose "$@"; }
compose up -d --wait

if [ "$UPDATER" = yes ] && [ -d /run/systemd/system ]; then
    cat > "/etc/systemd/system/$NAME-updater.service" <<UNIT
[Unit]
Description=Updates $NAME when its web asks for it
After=docker.service
Requires=docker.service

[Service]
ExecStart="$DIR/updater/update.sh" loop
Restart=always
RestartSec=10
# Never cut in the middle of a change of version.
KillMode=process
TimeoutStopSec=infinity

[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload
    systemctl enable "$NAME-updater.service"
    systemctl restart "$NAME-updater.service"
elif [ "$UPDATER" = yes ]; then
    echo "There is no systemd here: run '$DIR/updater/update.sh loop' as a service to update from the web."
fi

. ./.env
echo
echo "Ready: http://$([ "$LISTEN" = 0.0.0.0 ] && hostname -I | cut -d' ' -f1 || echo "$LISTEN"):$PORT"
compose logs --no-log-prefix | grep -i 'code to create' | tail -n 1 || true
