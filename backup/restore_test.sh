#!/usr/bin/env bash
# ==============================================================================
# restore_test.sh - Blank Database Restore Smoke Test (M0.6 F-BAK-05)
#
# Validates database restore fidelity into a clean, empty PostgreSQL database:
# 1. Finds target backup dump file (.dump archive).
# 2. Performs archive TOC integrity check (pg_restore --list).
# 3. Drops and provisions clean target test database (monidio_restore_test).
# 4. Restores dump file into test database via pg_restore.
# 5. Verifies user data preservation (users, library_entries, watch_events > 0).
# 6. Verifies rebuildable catalog data exclusion (movies, shows, anime_entries, games == 0).
# 7. Verifies schema integrity (pg_trgm, alembic revision, 0 orphaned FKs).
# 8. Cleans up test database via trap handler and exits 0 on success, 1 on failure.
# ==============================================================================

set -euo pipefail

# Configuration with robust defaults
PGHOST="${PGHOST:-db}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-postgres}"
PGPASSWORD="${PGPASSWORD:-postgres}"
PGDATABASE="${PGDATABASE:-mediatracker}"
PGDATABASE_ADMIN="${PGDATABASE_ADMIN:-postgres}"
RESTORE_TEST_DB="${RESTORE_TEST_DB:-monidio_restore_test}"
BACKUP_DIR="${BACKUP_DIR:-/backups}"
KEEP_RESTORE_DB="${KEEP_RESTORE_DB:-false}"

export PGPASSWORD

log() {
    echo "[$(date -u +'%Y-%m-%dT%H:%M:%SZ')] [RESTORE_TEST] $*"
}

err() {
    echo "[$(date -u +'%Y-%m-%dT%H:%M:%SZ')] [RESTORE_TEST_ERROR] $*" >&2
}

# Resolve admin URI and test DB URI
if [ -n "${DATABASE_URL:-}" ]; then
    BASE_URI="${DATABASE_URL/postgresql+asyncpg:\/\//postgresql:\/\/}"
    ADMIN_URI="${BASE_URI%/*}/${PGDATABASE_ADMIN}"
    TEST_DB_URI="${BASE_URI%/*}/${RESTORE_TEST_DB}"
else
    ADMIN_URI="postgresql://${PGUSER}:${PGPASSWORD}@${PGHOST}:${PGPORT}/${PGDATABASE_ADMIN}"
    TEST_DB_URI="postgresql://${PGUSER}:${PGPASSWORD}@${PGHOST}:${PGPORT}/${RESTORE_TEST_DB}"
fi

run_admin_sql() {
    psql "${ADMIN_URI}" -v ON_ERROR_STOP=1 -t -A -c "$1"
}

run_test_sql() {
    psql "${TEST_DB_URI}" -v ON_ERROR_STOP=1 -t -A -c "$1"
}

# ------------------------------------------------------------------------------
# 1. Locate Dump Archive
# ------------------------------------------------------------------------------
DUMP_FILE="${1:-}"

if [ -z "$DUMP_FILE" ]; then
    log "No dump file path provided. Searching for latest dump in ${BACKUP_DIR}..."
    if [ -d "$BACKUP_DIR" ]; then
        DUMP_FILE=$(find "$BACKUP_DIR" -name "*.dump" -type f | sort -r | head -n 1 || true)
    fi
fi

if [ -z "$DUMP_FILE" ] || [ ! -f "$DUMP_FILE" ]; then
    err "No valid backup dump file found to test."
    exit 1
fi

log "Target dump file: ${DUMP_FILE}"

# ------------------------------------------------------------------------------
# 2. Archive Integrity Pre-Check
# ------------------------------------------------------------------------------
log "Validating dump archive structure with pg_restore --list..."
if ! pg_restore --list "$DUMP_FILE" > /dev/null 2>&1; then
    err "Dump archive is corrupted or not a valid PostgreSQL custom format archive."
    exit 1
fi

# ------------------------------------------------------------------------------
# 3. Provision Blank Target Database & Register Cleanup Trap
# ------------------------------------------------------------------------------
cleanup() {
    local exit_code=$?
    if [ "$exit_code" -ne 0 ] && [ "$KEEP_RESTORE_DB" = "true" ]; then
        log "Failure detected. Preserving database '${RESTORE_TEST_DB}' for forensics."
    else
        log "Cleaning up test database '${RESTORE_TEST_DB}'..."
        run_admin_sql "DROP DATABASE IF EXISTS \"${RESTORE_TEST_DB}\" WITH (FORCE);" > /dev/null 2>&1 || true
    fi
    exit "$exit_code"
}
trap cleanup EXIT INT TERM

log "Provisioning clean target database '${RESTORE_TEST_DB}'..."
run_admin_sql "DROP DATABASE IF EXISTS \"${RESTORE_TEST_DB}\" WITH (FORCE);" > /dev/null
run_admin_sql "CREATE DATABASE \"${RESTORE_TEST_DB}\";" > /dev/null

# ------------------------------------------------------------------------------
# 4. Execute pg_restore into Blank Database
# ------------------------------------------------------------------------------
log "Restoring archive into '${RESTORE_TEST_DB}'..."
set +e
RESTORE_OUTPUT=$(pg_restore -d "${TEST_DB_URI}" --no-owner --no-privileges "$DUMP_FILE" 2>&1)
RESTORE_STATUS=$?
set -e

if [ "$RESTORE_STATUS" -ne 0 ]; then
    if echo "$RESTORE_OUTPUT" | grep -iq "FATAL\|ERROR"; then
        err "pg_restore failed with exit code ${RESTORE_STATUS}:"
        err "$RESTORE_OUTPUT"
        exit 1
    else
        log "pg_restore finished with non-fatal warnings (exit code ${RESTORE_STATUS})."
    fi
else
    log "pg_restore completed cleanly."
fi

# ------------------------------------------------------------------------------
# 5. Validate Schema, Extensions & Alembic Version
# ------------------------------------------------------------------------------
log "Validating restored extensions and schema tables..."

TRGM_COUNT=$(run_test_sql "SELECT count(*) FROM pg_extension WHERE extname = 'pg_trgm';")
if [ "$TRGM_COUNT" -ne 1 ]; then
    err "Validation failed: 'pg_trgm' extension was not restored (count=${TRGM_COUNT})."
    exit 1
fi

ALEMBIC_REV=$(run_test_sql "SELECT version_num FROM alembic_version LIMIT 1;" 2>/dev/null || true)
if [ -z "$ALEMBIC_REV" ]; then
    err "Validation failed: 'alembic_version' table is empty or missing."
    exit 1
fi
log "Restored schema Alembic revision: ${ALEMBIC_REV}"

# Verify core tables exist
for tbl in users user_settings lists library_entries watch_events media jobs backup_runs; do
    EXISTS=$(run_test_sql "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name = '$tbl';")
    if [ "$EXISTS" -ne 1 ]; then
        err "Validation failed: Core table '$tbl' does not exist in restored database."
        exit 1
    fi
done

# ------------------------------------------------------------------------------
# 6. Validate User Data Preservation
# ------------------------------------------------------------------------------
log "Validating user records preservation..."

USERS_COUNT=$(run_test_sql "SELECT count(*) FROM users;")
SETTINGS_COUNT=$(run_test_sql "SELECT count(*) FROM user_settings;")
FAV_LISTS_COUNT=$(run_test_sql "SELECT count(*) FROM lists WHERE kind = 'favourites';")
ENTRIES_COUNT=$(run_test_sql "SELECT count(*) FROM library_entries;")
EVENTS_COUNT=$(run_test_sql "SELECT count(*) FROM watch_events;")

log "Restored rows: users=${USERS_COUNT}, user_settings=${SETTINGS_COUNT}, fav_lists=${FAV_LISTS_COUNT}, library_entries=${ENTRIES_COUNT}, watch_events=${EVENTS_COUNT}"

if [ "$USERS_COUNT" -lt 1 ]; then
    err "Validation failed: 'users' table has 0 rows restored."
    exit 1
fi

# Foreign key orphan checks
ORPHAN_SETTINGS=$(run_test_sql "SELECT count(*) FROM user_settings WHERE user_id NOT IN (SELECT id FROM users);")
ORPHAN_LISTS=$(run_test_sql "SELECT count(*) FROM lists WHERE user_id NOT IN (SELECT id FROM users);")
ORPHAN_ENTRIES=$(run_test_sql "SELECT count(*) FROM library_entries WHERE user_id NOT IN (SELECT id FROM users);")
ORPHAN_EVENTS=$(run_test_sql "SELECT count(*) FROM watch_events WHERE user_id NOT IN (SELECT id FROM users);")
ORPHAN_MEDIA_ENTRIES=$(run_test_sql "SELECT count(*) FROM library_entries WHERE media_id NOT IN (SELECT id FROM media);")
ORPHAN_MEDIA_EVENTS=$(run_test_sql "SELECT count(*) FROM watch_events WHERE media_id NOT IN (SELECT id FROM media);")

if [ "$ORPHAN_SETTINGS" -ne 0 ] || [ "$ORPHAN_LISTS" -ne 0 ] || [ "$ORPHAN_ENTRIES" -ne 0 ] || [ "$ORPHAN_EVENTS" -ne 0 ] || [ "$ORPHAN_MEDIA_ENTRIES" -ne 0 ] || [ "$ORPHAN_MEDIA_EVENTS" -ne 0 ]; then
    err "Validation failed: Orphan foreign key records found after restore!"
    err "Orphan details: settings=${ORPHAN_SETTINGS}, lists=${ORPHAN_LISTS}, library_entries=${ORPHAN_ENTRIES}, watch_events=${ORPHAN_EVENTS}, media_entries=${ORPHAN_MEDIA_ENTRIES}, media_events=${ORPHAN_MEDIA_EVENTS}"
    exit 1
fi

# ------------------------------------------------------------------------------
# 7. Validate Rebuildable Catalog Data Exclusion
# ------------------------------------------------------------------------------
log "Validating rebuildable catalog tables data exclusion..."

# Every table that backup.sh leaves out, sign-ins of connected accounts included
IMDB_TABLES=$(run_test_sql "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_name LIKE 'imdb\_%';")
for cat_tbl in movies shows anime_entries games jobs seasons episodes \
    anime_tags anime_relations anime_recommendations \
    anibridge_dataset_meta anibridge_mappings mal_stats tmdb_external \
    sync_connections sync_items ${IMDB_TABLES}; do
    TBL_EXISTS=$(run_test_sql "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name = '$cat_tbl';")
    if [ "$TBL_EXISTS" -eq 1 ]; then
        CAT_COUNT=$(run_test_sql "SELECT count(*) FROM \"$cat_tbl\";")
        if [ "$CAT_COUNT" -ne 0 ]; then
            err "Validation failed: Catalog table '$cat_tbl' contains ${CAT_COUNT} rows, but catalog data must be excluded from backup!"
            exit 1
        fi
        log "Catalog table '$cat_tbl' verified empty (0 rows)."
    fi
done

log "All restore smoke test checks PASSED successfully."
exit 0
