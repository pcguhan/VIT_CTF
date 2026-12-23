FROM mariadb:10.11

# The runtime network is internal-only; install dependencies while building.
RUN apt-get update && apt-get install -y --no-install-recommends cron redis-tools python3 \
    && rm -rf /var/lib/apt/lists/*

COPY backup.sh restore.sh /usr/local/bin/
COPY scripts/backup_sets.py /usr/local/bin/backup_sets.py
COPY scripts/restore_uploads.py /usr/local/bin/restore_uploads.py
COPY conf/backup/entrypoint.sh /usr/local/bin/backup-entrypoint.sh
COPY conf/backup/job.sh /usr/local/bin/backup-job.sh
RUN chmod 0755 /usr/local/bin/backup*.sh /usr/local/bin/restore.sh

ENTRYPOINT ["/bin/bash", "/usr/local/bin/backup-entrypoint.sh"]
CMD []
