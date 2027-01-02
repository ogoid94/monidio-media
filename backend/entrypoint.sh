#!/bin/sh
# Starts the app, worker and migrations without root rights (R139).
# The container starts as root only to hand over files in the volumes that an older version, which
# ran as root, left behind. `setpriv` then gives the root rights up for good.
set -eu

if [ "$(id -u)" = 0 ]; then
    find /app/uploads /app/downloads ! -user monidio -exec chown -h monidio:monidio {} +
    exec setpriv --reuid=monidio --regid=monidio --init-groups --no-new-privs "$@"
fi
exec "$@"
