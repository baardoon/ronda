#!/bin/sh
# Changes the container for a newer official version when the application asks.
#
# It runs on the server, outside the container, so the application never has access to
# Docker. All it takes from the application is a version number, and only a later one.
# If the new version does not start, the previous one comes back with its data.
set -u
umask 077
cd "$(dirname "$0")/.." || exit 1
SERVICE=ronda
KEPT=3          # copies of the data

say() { echo "$*"; }
inside() { timeout 30 docker compose exec -T "$SERVICE" sh -c "$1" </dev/null 2>/dev/null; }
setting() { sed -n "s/^$1=//p" .env | tail -n 1; }
use() { sed -i "s/^VERSION=.*/VERSION=$1/" .env; }
start() { docker compose up -d --wait --wait-timeout "${START_TIMEOUT:-180}" >/dev/null 2>&1; }
valid() { printf '%s' "$1" | grep -Eqx '[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}'; }
later() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -n 1)" = "$1" ]; }
report() {
    say "$*"
    inside "echo '$*' > /data/update/result.new && mv /data/update/result.new /data/update/result"
}
# Copies between two folders or volumes as they are, owners included.
copy() { docker run --rm --network none --user 0 --entrypoint sh -v "$1:/from:ro" -v "$2:/to" "$3" \
    -c 'find /to -mindepth 1 -delete && cp -a /from/. /to/' </dev/null; }

update() {
    new=$1 old=$(setting VERSION)
    if ! valid "$new" || ! valid "$old" || ! later "$new" "$old"; then
        valid "$new" && report "failed $new version"
        return
    fi
    say "Updating from $old to $new"
    image=$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -aq "$SERVICE")")
    data=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{or .Name .Source}}{{end}}{{end}}' \
        "$(docker compose ps -aq "$SERVICE")")
    if ! VERSION=$new docker compose pull -q "$SERVICE" </dev/null; then
        report "failed $new download"
        return
    fi
    docker compose stop "$SERVICE" >/dev/null 2>&1     # waits for the hosts in progress
    saved="$PWD/backups/$old-$(date +%Y%m%d-%H%M%S)"
    if [ -z "$data" ] || ! mkdir -p "$saved" || ! copy "$data" "$saved" "$image"; then
        rm -rf "$saved"
        start
        report "failed $new backup"
        return
    fi
    use "$new"
    if start; then
        report "ok $new"
        docker image rm "$image" >/dev/null 2>&1
        # Only folders made here, by their names.
        ls -1d backups/[0-9]*.*.*-*-* 2>/dev/null | sort -t- -k2 | head -n "-$KEPT" | while read -r extra; do rm -rf "./$extra"; done
        return
    fi
    say "It does not start. Its last words:"
    docker compose logs --no-log-prefix --tail 20 "$SERVICE" 2>&1
    docker compose stop -t 30 "$SERVICE" >/dev/null 2>&1
    use "$old"
    if copy "$saved" "$data" "$image" && start; then
        report "failed $new start"
    else
        say "The previous version does not start either. Its data is in $saved"
    fi
}

once() {
    # The application knows that this is running by the file it touches.
    wanted=$(inside 'touch /data/update/alive; cat /data/update/wanted && rm -f /data/update/wanted' | head -c 32)
    [ -z "$wanted" ] || update "$wanted"
}

case "${1:-}" in
    once) once ;;
    loop)
        # A stop waits for a change of version to end.
        ended=
        trap 'ended=yes' TERM INT
        while [ -z "$ended" ]; do once; sleep 20 & wait $!; done ;;
    *) echo "Usage: $0 once|loop" >&2; exit 2 ;;
esac
