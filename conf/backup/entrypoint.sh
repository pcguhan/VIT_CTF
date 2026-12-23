#!/bin/bash
set -euo pipefail
umask 077

BACKUP_FOLDER="${BACKUP_FOLDER:-/var/backups/cyberarena}"
export BACKUP_FOLDER
mkdir -p "$BACKUP_FOLDER"
touch "$BACKUP_FOLDER/backup.log" "$BACKUP_FOLDER/cron.log"

export HOURLY_BACKUPS_ENABLED="${HOURLY_BACKUPS_ENABLED:-false}"
case "$HOURLY_BACKUPS_ENABLED" in
    false)
        crontab -r 2>/dev/null || true
        echo 'Automatic hourly backups are disabled. Manual backups remain available.'
        exec cron -f
        ;;
    true) ;;
    *)
        echo 'HOURLY_BACKUPS_ENABLED must be true or false.' >&2
        exit 1
        ;;
esac

# Cron does not inherit the container's database credentials. Save shell-quoted
# exports for the job, readable only by root, outside the shared backup volume.
export -p > /run/cyberarena-backup.env
echo '0 * * * * /bin/bash /usr/local/bin/backup-job.sh' | crontab -

# Establish a successful set immediately instead of waiting for the next hour.
/bin/bash /usr/local/bin/backup-job.sh || echo 'Initial backup failed; cron will retry.'
echo 'Backup service started. Automatic backups every hour.'
exec cron -f
