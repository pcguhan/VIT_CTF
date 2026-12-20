#!/bin/bash
set -euo pipefail
umask 077

BACKUP_FOLDER="${BACKUP_FOLDER:-/var/backups/cyberarena}"
export BACKUP_FOLDER
mkdir -p "$BACKUP_FOLDER"
touch "$BACKUP_FOLDER/backup.log" "$BACKUP_FOLDER/cron.log"

# Cron does not inherit the container's database credentials. Save shell-quoted
# exports for the job, readable only by root, outside the shared backup volume.
export -p > /run/cyberarena-backup.env
echo '0 * * * * /bin/bash /usr/local/bin/backup-job.sh' | crontab -
echo 'Backup service started. Automatic backups every hour.'
exec cron -f
