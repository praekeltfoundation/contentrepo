#!/usr/bin/env sh
set -eu

# To enable gunicorn access logs
if [ "${1:-}" = "gunicorn" ] && [ -n "${GUNICORN_ACCESS_LOGS:-}" ]; then
    set -- "$@" --access-logfile -
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "docker-entrypoint.sh must start as root" >&2
    exit 1
fi

# Do a chown of the /app/media & /app/mediafiles directories (if they exist)
# at runtime in case the directory was mounted as a root-owned volume.
for media in /app/media /app/mediafiles; do
    mkdir -p "$media"
    chown -R django:django "$media"
done

# Run the migration as the django user so that if it creates a local DB
# (e.g. when using sqlite in development), that DB is still writable.
# Ultimately, the user shouldn't really be using a local DB and it's difficult
# to offer support for all the cases in which a local DB might be created --
# but here we do the minimum.
if [ "${1:-}" = "gunicorn" ] && [ -z "${SKIP_MIGRATIONS:-}" ]; then
    gosu django django-admin migrate --noinput
fi

exec gosu django "$@"

