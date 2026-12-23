#!/bin/bash
set -euo pipefail
if [ -f /run/cyberarena-backup.env ]; then
    source /run/cyberarena-backup.env
fi
if [ "${HOURLY_BACKUPS_ENABLED:-false}" != true ]; then
    echo 'Automatic hourly backups are disabled.'
    exit 0
fi
exec /bin/bash /usr/local/bin/backup.sh >> "$BACKUP_FOLDER/cron.log" 2>&1
