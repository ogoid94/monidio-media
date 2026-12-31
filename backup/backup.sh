#!/usr/bin/env bash
# ==============================================================================
# backup.sh - Automated PostgreSQL Backup Sidecar (M0.6 F-BAK-01..F-BAK-04)
#
# Performs nightly pg_dump -Fc backups at 03:00 Europe/Zurich, excluding
# rebuildable catalog tables, verifying dump TOC integrity, logging status
# to backup_runs table in PostgreSQL, and maintaining a 14-day retention window.
# Supports --now CLI argument for on-demand execution.
# ==============================================================================

set -euo pipefail

# Configuration
TZ="${TZ:-Europe/Zurich}"
export TZ
BACKUP_DIR="${BACKUP_DIR:-/backups}"
RETENTION_DAYS=14

# Parse DATABASE_URL for libpq or construct from environment
if [ -n "${DATABASE_URL:-}" ]; then
    DB_URI="${DATABASE_URL/postgresql+asyncpg:\/\//postgresql:\/\/}"
else
    DB_URI="postgresql://${PGUSER:-postgres}:${PGPASSWORD:-postgres}@${PGHOST:-db}:${PGPORT:-5432}/${PGDATABASE:-mediatracker}"
fi

if [ -n "${PGPASSWORD:-}" ]; then
    export PGPASSWORD
fi

# Ensure backup destination directory exists
mkdir -p "${BACKUP_DIR}"

log() {
    echo "[$(date -u +'%Y-%m-%dT%H:%M:%SZ')] [BACKUP] $*"
}

err() {
    echo "[$(date -u +'%Y-%m-%dT%H:%M:%SZ')] [BACKUP_ERROR] $*" >&2
}

generate_uuid() {
    if [ -r /proc/sys/kernel/random/uuid ]; then
        cat /proc/sys/kernel/random/uuid
    elif command -v uuidgen >/dev/null 2>&1; then
        uuidgen
    else
        psql "${DB_URI}" -t -A -c "SELECT gen_random_uuid()" 2>/dev/null || echo "$(date +%s)-$(od -vAn -N4 -tu4 < /dev/urandom | tr -d ' ')"
    fi
}

get_time_ms() {
    date +%s%3N 2>/dev/null || echo "$(($(date +%s) * 1000))"
}

prune_backups() {
    log "Pruning backup dump archives older than ${RETENTION_DAYS} days in ${BACKUP_DIR}..."
    find "${BACKUP_DIR}" -maxdepth 1 -name "*.dump" -type f -mtime +"${RETENTION_DAYS}" -print -delete 2>/dev/null || true

    log "Pruning backup_runs audit records older than 90 days..."
    psql "${DB_URI}" -v ON_ERROR_STOP=0 -c "
        DELETE FROM backup_runs WHERE started_at < now() - INTERVAL '90 days';
    " >/dev/null 2>&1 || true
}

perform_backup() {
    local run_id
    local start_ms
    local end_ms
    local duration_ms
    local dump_filename
    local dump_filepath
    local stderr_file
    local pg_dump_exit=0
    local restore_exit=0
    local backup_success=true

    run_id=$(generate_uuid)
    start_ms=$(get_time_ms)
    dump_filename="backup_$(date +%Y-%m-%d_%H%M%S).dump"
    dump_filepath="${BACKUP_DIR}/${dump_filename}"
    stderr_file="/tmp/backup_${run_id}.err"

    log "Starting backup run [${run_id}]: ${dump_filename}"

    # 1. Audit log: record running status
    # SQL goes through stdin: psql does not expand :'variables' in -c commands.
    psql "${DB_URI}" -v ON_ERROR_STOP=1 -v run_id="${run_id}" >/dev/null <<'SQL' || log "Warning: Could not record initial running state in backup_runs"
        INSERT INTO backup_runs (id, started_at, status, created_at)
        VALUES (:'run_id'::uuid, now(), 'running', now());
SQL

    # 2. Execute pg_dump with custom format and excluded rebuildable catalog tables
    set +e
    pg_dump "${DB_URI}" \
        -Fc \
        --exclude-table-data=movies \
        --exclude-table-data=shows \
        --exclude-table-data=anime_entries \
        --exclude-table-data=jobs \
        --exclude-table-data="seasons" \
        --exclude-table-data="episodes" \
        --exclude-table-data="anime_tags" \
        --exclude-table-data="anime_relations" \
        --exclude-table-data="anime_recommendations" \
        --exclude-table-data="anibridge_dataset_meta" \
        --exclude-table-data="anibridge_mappings" \
        --exclude-table-data="mal_stats" \
        --exclude-table-data="imdb_*" \
        --exclude-table-data="tmdb_external" \
        --exclude-table-data=games \
        --exclude-table-data=sync_connections \
        --exclude-table-data=sync_items \
        -f "${dump_filepath}" 2>"${stderr_file}"
    pg_dump_exit=$?

    # 3. Post-dump integrity verification via pg_restore --list
    if [ ${pg_dump_exit} -eq 0 ] && [ -s "${dump_filepath}" ]; then
        pg_restore --list "${dump_filepath}" >/dev/null 2>>"${stderr_file}"
        restore_exit=$?
    else
        restore_exit=1
    fi
    set -e

    end_ms=$(get_time_ms)
    duration_ms=$((end_ms - start_ms))

    if [ ${pg_dump_exit} -eq 0 ] && [ ${restore_exit} -eq 0 ]; then
        local file_size
        file_size=$(stat -c%s "${dump_filepath}" 2>/dev/null || stat -f%z "${dump_filepath}" 2>/dev/null || wc -c < "${dump_filepath}" || echo 0)
        file_size=$(echo "${file_size}" | tr -d '[:space:]')

        log "Backup run [${run_id}] succeeded: ${file_size} bytes in ${duration_ms} ms"

        psql "${DB_URI}" -v ON_ERROR_STOP=1 \
            -v run_id="${run_id}" \
            -v fname="${dump_filename}" \
            -v fsize="${file_size}" \
            -v dur="${duration_ms}" >/dev/null <<'SQL' || err "Could not record 'done' in backup_runs"
            UPDATE backup_runs
            SET status = 'done',
                finished_at = now(),
                file_name = :'fname',
                size_bytes = :fsize,
                duration_ms = :dur
            WHERE id = :'run_id'::uuid;
SQL

        rm -f "${stderr_file}"
        return 0
    else
        local error_msg
        error_msg=$(tail -c 2048 "${stderr_file}" 2>/dev/null || echo "pg_dump or integrity check failed with exit code ${pg_dump_exit}/${restore_exit}")

        err "Backup run [${run_id}] failed: ${error_msg}"

        psql "${DB_URI}" -v ON_ERROR_STOP=1 \
            -v run_id="${run_id}" \
            -v dur="${duration_ms}" \
            -v errmsg="${error_msg}" >/dev/null <<'SQL' || err "Could not record 'failed' in backup_runs"
            UPDATE backup_runs
            SET status = 'failed',
                finished_at = now(),
                duration_ms = :dur,
                error_message = :'errmsg'
            WHERE id = :'run_id'::uuid;
SQL

        # Clean up corrupted or partial dump file
        rm -f "${dump_filepath}" "${stderr_file}"
        return 1
    fi
}

calculate_sleep_seconds() {
    local now_epoch
    local target_epoch
    now_epoch=$(date +%s)
    target_epoch=$(date -d "03:00:00" +%s 2>/dev/null || true)
    if [ -z "$target_epoch" ] || [ "$target_epoch" -le "$now_epoch" ]; then
        target_epoch=$(date -d "tomorrow 03:00:00" +%s 2>/dev/null || echo $((now_epoch + 86400)))
    fi
    local sleep_secs=$((target_epoch - now_epoch))
    if [ "$sleep_secs" -le 0 ]; then
        sleep_secs=86400
    fi
    echo "$sleep_secs"
}

# Entrypoint execution mode selection
if [ "${1:-}" = "--now" ]; then
    log "Immediate backup requested via --now"
    if perform_backup; then
        prune_backups
        log "Immediate backup and retention pruning finished successfully"
        exit 0
    else
        err "Immediate backup failed"
        exit 1
    fi
fi

# Default daemon mode: scheduled execution at 03:00 Europe/Zurich
log "Starting backup daemon in timezone ${TZ}. Nightly schedule set to 03:00 Europe/Zurich."

trap 'log "Received shutdown signal. Exiting backup daemon."; exit 0' SIGTERM SIGINT

while true; do
    sleep_seconds=$(calculate_sleep_seconds)
    next_run=$(date -d "@$(($(date +%s) + sleep_seconds))" "+%Y-%m-%d %H:%M:%S %Z" 2>/dev/null || echo "in ${sleep_seconds} seconds")
    log "Next scheduled backup run at: ${next_run} (sleeping ${sleep_seconds} seconds)"

    sleep "${sleep_seconds}" &
    wait $!

    log "Waking up for scheduled nightly backup execution..."
    # Old dumps stay until a new one has succeeded: they may be the last good ones
    if perform_backup; then
        prune_backups
    fi
done
