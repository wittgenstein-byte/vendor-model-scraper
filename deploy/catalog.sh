#!/bin/sh
set -eu
cd "$(dirname "$0")"

usage() {
    echo "Usage from the release directory: sh catalog.sh backup|restore /absolute/path/catalog.backup.tar" >&2
    exit 2
}

[ "$#" -eq 2 ] || usage
operation=$1
archive=$2
case "$archive" in /*) ;; *) usage ;; esac
case "$operation" in
    backup|restore) ;;
    *) usage ;;
esac
docker compose config --quiet
volume=$(docker compose config --volumes)
# Resolve the actual volume name from the rendered Compose definition.
volume_name=$(docker compose config | awk -v key="$volume:" '
    /^volumes:/ { volumes=1; next }
    volumes && $1==key { catalog=1; next }
    catalog && $1=="name:" {print $2; exit}
')
[ -n "$volume_name" ] || exit 1
containers=$(docker ps -q --filter "volume=$volume_name")
if [ -n "$containers" ]; then
    echo "Stop the services using $volume_name before $operation" >&2
    exit 1
fi
image_ref=$(docker compose config --images)
image_id=$(docker image inspect "$image_ref" --format '{{.Id}}')
code=$(cat catalog.py)
if [ "$operation" = backup ]; then
    [ ! -e "$archive" ] && [ ! -e "$archive.sha256" ] || exit 1
    umask 077
    temporary=$(mktemp "$archive.partial.XXXXXXXX")
    trap 'rm -f -- "$temporary"' EXIT HUP INT TERM
    docker compose run --rm --no-deps --pull never -T --entrypoint python dashboard \
        -c "$code" backup --image-ref "$image_ref" --image-id "$image_id" >"$temporary"
    ln -- "$temporary" "$archive"
    (cd "$(dirname "$archive")" && sha256sum -- "$(basename "$archive")") >"$archive.sha256"
else
    (cd "$(dirname "$archive")" && sha256sum -c -- "$(basename "$archive").sha256")
    docker compose run --rm --no-deps --pull never -T --entrypoint python dashboard \
        -c "$code" restore <"$archive"
fi
