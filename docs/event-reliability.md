# Event reliability and recovery

This checkout uses individual Google sign-in, the React participant interface,
and server-rendered administration. The upstream team/password/setup features
must not be copied into this deployment.

## Network and firewall

Participant instances use **cyberarena_challenges**, Linux bridge **ca-labs0**.
The application, database, Redis, and Docker API proxy stay off that network.
The firewall chain is **CYBERARENA-LABS**. Never reuse a similarly named shared
network with different bridge options; startup validates the expected options.

On the Linux Docker host:

```bash
sudo bash scripts/harden_challenge_network.sh --install
sudo systemctl status cyberarena-lab-firewall.service
sudo iptables -S CYBERARENA-LABS
sudo iptables -C INPUT -i ca-labs0 -j CYBERARENA-LABS
sudo iptables -C DOCKER-USER -i ca-labs0 -j CYBERARENA-LABS
```

The installed service follows Docker starts/restarts. Recheck after firewall
reloads. Only established connection replies may leave the lab bridge; new
connections to the host, other networks, internet and metadata are blocked.
Container-to-container communication is disabled. IPv6 is not enabled on the
dedicated bridge.

On Docker Desktop these are Linux VM rules, not Windows Firewall rules. A VM
reset can discard them. Reapply and verify inside the engine host namespace
after Desktop restarts; a Linux production host uses the systemd service above.
The previously existing shared network is intentionally left untouched.

`tests/integration_firewall.py` starts only disposable probe containers, checks
published-port access and blocked host/sibling/internet connections, and removes
its own probes. It does not reset the database or alter firewall policy.

## Request and log limits

- URL-encoded forms and JSON bodies are limited to 1 MiB, subject to any smaller
  configured request limit. Multipart text fields are limited to 1 MiB and 200
  parts. Docker archives keep their configured 10 GiB allowance; avatar requests
  keep their smaller allowance.
- Nginx caps normal public requests at 2 MiB and avatar uploads at 3 MiB.
  Large admin uploads stream to Flask authorization without nginx disk buffering.
- Each Compose service with a container name uses five 20 MB log files.
- Participant and admin-test challenge containers use two 1 MB log files.
- Backup, cron and restore text logs rotate at the next backup after 10 MiB.
- File writes inside challenge containers, image layers, build caches and uploads
  still require disk monitoring; log limits are not filesystem quotas.

Recreate containers to apply new Docker logging options. Stop/recreate participant
instances in an announced maintenance window rather than disrupting active labs.

## Capacity and instance behavior

Reservations count starting, running and stopping instances. A failed Docker
removal retains its reservation until removal succeeds. Cleanup runs every minute,
allows a five-minute startup grace period, and retries failed removals. It checks
state again before acting on earlier observations.

`CHALLENGE_START_CONCURRENCY` defaults to 8 starts per application process. Keep
`WORKERS=1` for this deployment's socket/session design. The database remains the
cross-process capacity authority; the semaphore only limits local engine work.

Participants waiting for global capacity see a cancellable waiting state. Retries
are randomized and stop on leaving the detail page. This is not a FIFO queue or
a promise that a participant is next. Restart operations are not automatically
retried because doing so could reset an instance twice.

## Deploying assets

Build and update the app, Nginx and backup images together:

```bash
docker compose up -d --build --wait --wait-timeout 300 blackbox nginx backup
```

The Nginx image builds public assets from the same source as the app. Stable
`/static/` names cache for one hour; content-versioned React bundles cache for a
year. Protected avatars and attachments still go through Flask authorization.
Nginx re-resolves the app's Docker address after recreation.

## Database credentials

Compose and backup/restore scripts require explicit database passwords. Generate
strong values; a value being present does not mean it is strong. For an existing
database, change the accounts inside MariaDB before updating the corresponding
configuration. Environment changes do not reinitialize an existing data volume.
Never rotate the flag secret during this migration or delete volumes as a routine
deployment step.

## Complete backup sets

The sidecar's automatic backups are disabled by default. With
`HOURLY_BACKUPS_ENABLED=false`, it installs no cron job and takes no startup backup;
its healthy state means it is intentionally idle, not that a recent backup exists.
Manual invocation of `backup.sh` remains available. The application's admin
schedule is separate and also defaults to disabled.

Explicitly setting `HOURLY_BACKUPS_ENABLED=true` and recreating both the app and
backup service enables the independent startup/hourly backups. The admin pages
then show a notice that disabling the application schedule does not stop this
separate service. When enabled, health requires a successful backup newer than
130 minutes, with a ten-minute startup grace.
`MIN_FREE_MB` defaults to 5120. A failed archive or insufficient disk space does
not advance the successful-backup timestamp.

Each hourly SQL backup records the upload archive it needs. Unchanged uploads
reuse an archive. Retention and admin deletion preserve archives referenced by
remaining SQL backups. Manual deletion fails with a retry message while a sidecar
backup holds the shared lock, preventing archive-reference races. Archive-count preferences can therefore be exceeded to
preserve recoverability. SQL and metadata files are published after completion.

Keep complete sets offsite and preserve secrets, the access workbook, configuration,
source revision, and challenge images separately. Local named volumes are not
offsite recovery. The app's SQL-only backups are not substitutes for full hourly
sets and can require a separate uploads recovery plan.

## Restore rehearsal

Use a separate installation first. Verify that the intended SQL dump and its
referenced uploads archive are present. Stop application writes and the backup
sidecar during an actual restore:

```bash
docker compose stop blackbox backup
docker compose --profile maintenance run --rm backup-restore backup_hourly_YYYYMMDD_HHMMSS
docker compose up -d --wait blackbox backup
```

Restore validates compressed SQL and upload archive paths before destructive
steps. It supports both historical app-made `uploads/` archives and hourly
content-only archives. Missing uploads and read-only destinations fail explicitly.
The normal backup service keeps its upload mount read-only; only the maintenance
service can replace uploads.

Redis is cleared after restoring the database: existing sessions, caches and
rate-limit state are invalidated. Old Redis snapshots are not reinstated, so old
login sessions cannot be revived. Users must sign in again. Confirm participant
progress, uploads, admin access and a fresh backup before reopening.

## Event rehearsal

1. Measure memory, CPU and writable-layer growth for every actual lab image.
2. Select instance and port limits with host/database/proxy headroom.
3. Start many disposable instances concurrently and verify unique reservations.
4. Temporarily set a low global limit; verify waiting, cancellation and admission
   after a slot is released.
5. Verify failure/retry behavior when Docker cannot remove an instance.
6. Recreate the app and verify Nginx and sockets recover without proxy restart.
7. Confirm shared-campus sign-in works with the 300/minute login proxy limit.
8. Verify firewall rules after Docker restart and run the probe integration check.
9. Confirm backup freshness and restore a complete set on a separate database.
10. Record measured capacity. Upstream benchmark numbers are not guarantees for
    this host or these challenge images.
