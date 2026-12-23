#!/bin/bash

# Restore script for CTF Platform
# Restores database, uploads, and Redis data from a backup

set -euo pipefail
umask 077

BACKUP_DIR="${BACKUP_FOLDER:-/var/backups/cyberarena}"

# MySQL credentials from environment
DB_HOST="${DB_HOST:-db}"
DB_USER="${DATABASE_USER:-blackbox_user}"
DB_PASSWORD="${DATABASE_PASSWORD:?Set DATABASE_PASSWORD}"
DB_NAME="${DATABASE_NAME:-ctf_platform}"
ROOT_PASSWORD="${MYSQL_ROOT_PASSWORD:?Set MYSQL_ROOT_PASSWORD}"

# Check if backup name is provided
if [ -z "${1:-}" ]; then
    echo "Usage: $0 <backup_name>"
    echo ""
    echo "Available backups:"
    {
        find "${BACKUP_DIR}" -maxdepth 1 -type f -name "backup_*.sql.gz" -printf '%f\n' | sed 's/\.sql\.gz$//'
        find "${BACKUP_DIR}" -maxdepth 1 -type d -name "backup_*" -printf '%f\n'
    } | sort -r | head -20
    exit 1
fi

BACKUP_NAME="${1:-}"
case "${BACKUP_NAME}" in
    backup_*) ;;
    *) echo "Error: backup names start with backup_"; exit 1 ;;
esac
case "${BACKUP_NAME}" in
    */*|*..*) echo "Error: invalid backup name"; exit 1 ;;
esac

# Two layouts exist: flat files (current: backup_<name>.sql.gz and companions, as
# written by backup.sh and the app) and one directory per backup (older backup.sh).
if [ -f "${BACKUP_DIR}/${BACKUP_NAME}.sql.gz" ]; then
    BACKUP_PATH="${BACKUP_DIR}"
    DB_FILE="${BACKUP_DIR}/${BACKUP_NAME}.sql.gz"
    METADATA_FILE="${BACKUP_DIR}/${BACKUP_NAME}.json"
    REDIS_FILE="${BACKUP_DIR}/${BACKUP_NAME}_redis.rdb"
    UPLOADS_FILE="${BACKUP_DIR}/${BACKUP_NAME}_uploads.tar.gz"
    BACKUP_HELPER="${BACKUP_HELPER:-$(dirname "$0")/scripts/backup_sets.py}"
    [ -f "$BACKUP_HELPER" ] || BACKUP_HELPER=/usr/local/bin/backup_sets.py
    UPLOADS_FILE=$(python3 "$BACKUP_HELPER" resolve "$BACKUP_DIR" "$BACKUP_NAME")

elif [ -d "${BACKUP_DIR}/${BACKUP_NAME}" ]; then
    BACKUP_PATH="${BACKUP_DIR}/${BACKUP_NAME}"
    DB_FILE="${BACKUP_PATH}/database.sql.gz"
    METADATA_FILE="${BACKUP_PATH}/metadata.json"
    REDIS_FILE="${BACKUP_PATH}/redis.rdb"
    UPLOADS_FILE="${BACKUP_PATH}/uploads.tar.gz"
else
    echo "Error: Backup '${BACKUP_NAME}' not found in ${BACKUP_DIR}"
    exit 1
fi

# Preflight every component before changing the database.
[[ "$DB_NAME" =~ ^[a-zA-Z0-9_]+$ && "$DB_USER" =~ ^[a-zA-Z0-9_]+$ ]] || { echo 'Invalid database identifier'; exit 1; }
[ -f "$DB_FILE" ] && gzip -t "$DB_FILE" || { echo 'Missing or corrupt SQL dump'; exit 1; }
[ -n "$UPLOADS_FILE" ] && [ -f "$UPLOADS_FILE" ] || { echo 'Missing required uploads archive'; exit 1; }
[ -w /var/uploads ] || { echo 'Use the maintenance backup-restore service; uploads must be writable.'; exit 1; }
[ "${RESET_REDIS_ON_RESTORE:-0}" = 1 ] || { echo 'Set RESET_REDIS_ON_RESTORE=1: restoring clears sessions and caches.'; exit 1; }
RESTORE_HELPER="${RESTORE_HELPER:-$(dirname "$0")/scripts/restore_uploads.py}"
[ -f "$RESTORE_HELPER" ] || RESTORE_HELPER=/usr/local/bin/restore_uploads.py
python3 "$RESTORE_HELPER" validate "$UPLOADS_FILE"

echo "WARNING: This will restore from backup and"
echo "OVERWRITE ALL CURRENT DATA!"
echo ""
echo "Backup: ${BACKUP_NAME}"
echo "Location: ${BACKUP_PATH}"
echo ""

# Check what will be restored
if [ -f "${METADATA_FILE}" ]; then
    echo "Backup contents:"
    cat "${METADATA_FILE}" | grep -E '(timestamp|database|uploads|redis)' || true
    echo ""
fi

# Confirmation (skip if FORCE_RESTORE=1)
if [ "${FORCE_RESTORE:-0}" != "1" ]; then
    echo "Type 'YES' to continue with restore:"
    read CONFIRM
    if [ "${CONFIRM}" != "YES" ]; then
        echo "Restore cancelled."
        exit 0
    fi
fi

echo "Starting restore..." | tee -a "${BACKUP_DIR}/restore.log"
echo "Time: $(date)" | tee -a "${BACKUP_DIR}/restore.log"

# Restore MySQL database
if [ -f "${DB_FILE}" ]; then
    echo "Restoring MySQL database..." | tee -a "${BACKUP_DIR}/restore.log"
    
    # Drop and recreate database
    MYSQL_PWD="${ROOT_PASSWORD}" mysql -h"${DB_HOST}" -uroot -e "DROP DATABASE IF EXISTS ${DB_NAME};"
    MYSQL_PWD="${ROOT_PASSWORD}" mysql -h"${DB_HOST}" -uroot -e "CREATE DATABASE ${DB_NAME} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
    MYSQL_PWD="${ROOT_PASSWORD}" mysql -h"${DB_HOST}" -uroot -e "GRANT ALL PRIVILEGES ON ${DB_NAME}.* TO '${DB_USER}'@'%';"
    
    # Restore from backup
    if gunzip < "${DB_FILE}" | MYSQL_PWD="${DB_PASSWORD}" mysql -h"${DB_HOST}" -u"${DB_USER}" "${DB_NAME}"; then
        echo "Database restored successfully" | tee -a "${BACKUP_DIR}/restore.log"
    else
        echo "Database restore failed!" | tee -a "${BACKUP_DIR}/restore.log"
        exit 1
    fi
else
    echo "No database backup found, skipping" | tee -a "${BACKUP_DIR}/restore.log"
fi

# Restore uploads only after archive validation. Include dotfiles and discard old files.
python3 "$RESTORE_HELPER" restore "$UPLOADS_FILE"
# Old session registrations must never be resurrected from a snapshot.
redis-cli -h "${REDIS_HOST:-cache}" FLUSHDB | grep -qx OK

echo ""
echo "Restore completed successfully!"
echo "Backup: ${BACKUP_NAME}"
echo "Time: $(date)"
echo ""
echo "NOTE: Please restart the application containers:"
echo "  docker compose restart blackbox"

exit 0
