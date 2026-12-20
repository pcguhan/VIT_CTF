#!/bin/bash
set -euo pipefail
source /run/cyberarena-backup.env
exec /bin/bash /usr/local/bin/backup.sh >> "$BACKUP_FOLDER/cron.log" 2>&1
