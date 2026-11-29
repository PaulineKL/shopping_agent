#!/bin/sh
# Mounted volumes (Fly, Docker) are often owned by root. Fix ownership, then drop privileges.
set -e
if [ "$(id -u)" = "0" ]; then
  mkdir -p "${DATA_DIR:-/data}"
  chown -R app:app "${DATA_DIR:-/data}"
  exec setpriv --reuid=app --regid=app --init-groups "$@"
fi
exec "$@"
