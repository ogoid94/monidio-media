#!/bin/sh
# Starts the backup without root rights (R140). The container starts as root only to hand over the
# dumps that an older version, which ran as root, left in the volume.
set -eu

if [ "$(id -u)" = 0 ]; then
    mkdir -p "${BACKUP_DIR}"
    find "${BACKUP_DIR}" ! -user monidio -exec chown -h monidio:monidio {} +
    exec su-exec monidio /usr/local/bin/backup.sh "$@"
fi
exec /usr/local/bin/backup.sh "$@"
