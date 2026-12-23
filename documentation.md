# CyberArena â€” project and operations handoff

This document describes the code and deployment as of 17 December 2026 (branch `main`). It is intended for the next developer or event operator. The source code and the active deployment configuration remain the authority when they differ from this document. See [README.md](README.md) for the quick start and [AGENT.md](AGENT.md) for a compact code map and project history.

For a new production system with an IT-provided domain, use the detailed
[production deployment runbook](docs/production-deployment.md). Its configuration
notes distinguish the current Compose setup from the historical test-server setup below.

## Participant guide layout

The public React landing page presents Web and Local labs on a full-page interactive contour map.
Selecting a station changes the highlighted terrain, route direction and contextual guide link.
The homepage supports reduced motion and manual pause. Signed-in participants land on the guide.

The React `/guide` layout lives in `frontend/src/pages/Guide.jsx` and `Guide.css`.
It uses one reading surface, sticky numbered section navigation and optional
walkthrough examples opened with native disclosure controls. Existing anchors,
download links and theme/font tokens are retained. Rebuild the frontend/app image
when updating it. The retained Jinja fallback is `templates/about.html`.

## Optional solution PDF

To preview an attached PDF as an admin, submit the correct flag on the challenge page. The **Solution preview** panel offers viewing and downloading without awarding points or recording a solve. The current login session remembers the last 32 successful previews. Admins can test unpublished challenges outside event hours.

Use **Solution PDF** on the challenge form or the details step after a Docker build. Select one trusted PDF up to 10 MiB. Regular challenge files are available before solving, so keep the solution out of those uploads. Editing a challenge preserves the PDF unless you replace or remove it.

During the event, participants with a recorded solve can open the PDF in a new tab or download it from the solved panel. This includes earlier solvers if the attachment is added later. Every request checks login, event status, challenge visibility, enabled status and the participantâ€™s solve. The PDF is stored in the database table `solve_pdfs`, created automatically at startup. Treat database backups as sensitive.

## 1. What the site does

CyberArena is a capture-the-flag platform for individual participants. Participants sign in with Google, browse challenges, launch personal challenge instances when applicable, submit flags, unlock hints, view their score and solve history, and follow the leaderboard. Administrators manage the event, challenges, users, notifications, Docker settings, submissions, backups and event access.

The participant interface is a React application. Flask serves its built files and supplies the API. The admin interface uses server-rendered Jinja templates that share the same theme.

The competition model is **individual and linear**:

- Teams, shared scoring and team-only gates were removed.
- Challenge gating was removed as well: there are no prerequisites, flag-based unlocks, branching or ACT stages. Every published, enabled challenge is visible while the event runs. Hints remain.
- Automated flag-sharing and account-sharing detection was removed. Audit records, submission logs, rate limits, attempt caps and dynamic-flag diagnostics remain.
- Per-user dynamic flags (HMAC) remain.

## 2. Architecture

```mermaid
flowchart LR
  Browser[Browser: React participant UI / admin templates] --> Proxy[Caddy HTTPS on EC2, or Nginx]
  Proxy --> App[Flask + Gunicorn/gevent + Socket.IO]
  Browser --> Google[Google sign-in]
  Google --> App
  App --> DB[(MariaDB)]
  App --> Redis[(Redis)]
  App --> Docker[Docker engine via docker.sock]
  Docker --> Instances[Per-user challenge instances]
  Backup[Backup service] --> DB
  Backup --> Redis
  Backup --> Uploads[(Uploads volume)]
```

- **Image:** the Docker image builds the frontend with Node/Vite and copies the output into the Flask image. Flask serves the UI and APIs from one origin.
- **Data:** MariaDB stores durable records. Redis provides caching (settings, standings) and Socket.IO infrastructure.
- **Containers:** Docker starts challenge containers.
- **Compose services:** `blackbox`, `db`, `cache`, `nginx`, `backup` and `backup-storage`. The EC2 server adds Caddy (section 10).

**Technology:** Python 3.11, Flask 2.3, SQLAlchemy 2.0, Flask-Login, Authlib, Flask-SocketIO, Gunicorn/gevent, Pillow, openpyxl, MariaDB 10.11, Redis 7, React 19, React Router 7 and Vite 8, built with Node 22, plus Docker Compose.

Exact versions come from [requirements.txt](requirements.txt), [frontend/package-lock.json](frontend/package-lock.json) and the Docker images. The running deployment shows all of them live under **Admin â†’ Technology versions** (section 7), which is the place to check them against vulnerability advisories.

## 3. Repository map

| Location | Responsibility |
| --- | --- |
| [app.py](app.py), [config.py](config.py) | Flask app factory, configuration, Flask-Login user loader (enforces Exclusive Access), health check and blueprint registration. |
| [routes/](routes/) | Authentication, challenges, scoreboard, admin, hints, notifications, containers and React asset routes. |
| [models/](models/) | SQLAlchemy users, challenges, flags, submissions, solves, settings, hints, containers, notifications, audit records and the Exclusive Access allowlist. |
| [services/](services/) | Scoring, standings, cache, Docker orchestration, Docker uploads, backups, image sanitizing, Exclusive Access, version inventory and live events. |
| [frontend/src/](frontend/src/) | React participant pages, components, contexts, API client and styles. |
| [templates/admin/](templates/admin/) and [static/](static/) | Admin UI, shared styles ([static/css/terminal.css](static/css/terminal.css) holds the palettes and fonts) and scripts. |
| [utils/](utils/) | Identity formatting (names and registration numbers), flag HMAC and audit helpers. |
| [scripts/](scripts/) | Schema upgrades (`db_schema.py`, `individual_schema.py`), maintenance, import utilities and [deploy.sh](scripts/deploy.sh). |
| [examples/docker-challenges/](examples/docker-challenges/) | Example uploadable challenges: Backstage, Postcard (crypto), Sunset (forensics) and Harbor Lane (OSINT). Each has a `challenge.yml` and a `SOLUTION.md`. |
| [tests/](tests/) | Unit and integration tests (`ui_fixture.py` seeds a SQLite database with a fake Redis) and browser-oriented tests (`browser_*.py`). |
| [docker-compose.yml](docker-compose.yml), [Dockerfile](Dockerfile), [conf/nginx/](conf/nginx/) | Services, application image and reverse-proxy configuration. |
| [challenges/roman/](challenges/roman/) | Local adapter for the Roman challenge image. |

## 4. Local startup and routine operations

You need:

- Docker Desktop with Compose, running.
- A configured `.env`.
- Access to the Google OAuth client.
- Network access from the application container to Google.

Configure at least the following in `.env`. Replace the placeholders, and never commit real values.

```dotenv
FLASK_ENV=development
APP_BIND_ADDRESS=127.0.0.1
SECRET_KEY=<random-secret-at-least-32-characters>
FLAG_HMAC_SECRET=<separate-persistent-random-secret>
GOOGLE_CLIENT_ID=<google-client-id>
GOOGLE_CLIENT_SECRET=<google-client-secret>
GOOGLE_REDIRECT_URI=http://localhost:8000/auth/google/callback
GOOGLE_ADMIN_EMAILS=<organizer@vitstudent.ac.in>
# Optional: host shown in challenge connection links (defaults to the Docker host).
CHALLENGE_HOST=
# Required by Compose. Locally, localhost gives nginx a self-signed certificate.
DOMAIN=localhost
```

Also set non-default database credentials and `MYSQL_ROOT_PASSWORD`; [docker-compose.yml](docker-compose.yml) lists the full set of Compose variables. Never publish `.env` or credentials. Transfer secrets through a secure channel, separately from the source code and backups.

```powershell
docker compose up -d --build --wait blackbox nginx
docker compose ps
docker compose logs --tail=60 blackbox
```

Open `http://localhost:8000` and check `http://localhost:8000/health`.

- **After a code change:** rebuild with the first command.
- **After changing environment values only:** recreate the app with `docker compose up -d --force-recreate --wait blackbox`. Restarting a container does not apply changed Compose environment values.
- **`FLAG_HMAC_SECRET`:** keep it stable. Changing it changes every dynamic flag.
- **`SECRET_KEY`:** changing it signs everyone out.
- **Volumes:** never run `docker compose down -v` for routine maintenance. It deletes the database, uploads and backup volumes.

The Flask port is bound to `APP_BIND_ADDRESS`, which defaults to `127.0.0.1`; keep it on loopback anywhere public, because a client reaching port 8000 directly skips nginx and can forge `X-Forwarded-*` headers. Compose publishes nginx on ports 80 and 443. Challenge ports follow `CHALLENGE_BIND_ADDRESS`, which defaults to `0.0.0.0` because participants connect to them.

## 5. Google sign-in and identity

The server-side flow is in `routes/auth.py`. It uses Authlib with OAuth state, nonce and PKCE, and requests the OpenID, email and profile scopes. `GET /auth/google` starts it, and Google returns to `GET /auth/google/callback`.

The application accepts an account only if all three checks pass:

- The Google email is verified.
- The email ends exactly in `@vitstudent.ac.in` or `@vit.ac.in`, and the hosted-domain (`hd`) claim matches.
- Student addresses satisfy the workbook policy described below.

Google `sub` is the durable identity key. A verified matching email can link an older unlinked account once, keeping its ID and history. Disabled accounts and conflicting identities cannot sign in. When Exclusive Access is on, unlisted accounts are also refused (section 7).

**`@vit.ac.in` accounts are supported as participants.** Google Workspace organisation membership and the OAuth app's audience (Internal or External, plus test users) also decide who can authorise.

**Local OAuth client:** create a Google OAuth **Web application** client, register the exact redirect URI, and put its ID and secret in `.env`. No authorised JavaScript origin is needed. Never put the client secret in frontend code.

### User fields

| Field | Source and behaviour |
| --- | --- |
| Email | Verified Google email, lowercased and refreshed at each sign-in. |
| Full name | Google `name`, trimmed to 120 characters. |
| Shown name | Always derived from the Google name by `utils/identity.py`, with the registration number removed (for example "Anirudh Reddy B"). Users cannot choose a display name; the feature was removed to prevent abuse. The `display_name` column is kept but unused. |
| Registration number | Parsed from the Google name: two digits, three letters, four digits (for example `24BYB1004`). It appears under the person's name in the leaderboard, admin pages and menus. If the name has none, nothing is shown. |
| Username | Internal handle: the registration number, or the email local part as a fallback. **It is never displayed.** Existing accounts switch to their registration number on their next sign-in, if the number is available. |
| Google subject | Google `sub`, used to recognise returning users even if their email changes. |
| Profile picture | Optional upload (PNG, JPEG or WebP, up to 2 MB). The server re-encodes it; see section 9. |
| ID, creation date, last login and IP | Managed by the application. |
| Score, solves and first bloods | Derived from platform activity. |

### Administrators

Administrators are determined only by the comma-separated `GOOGLE_ADMIN_EMAILS` setting in `.env`. Recreate the app after changes. An administrator must have an allowed `@vitstudent.ac.in` address and sign in with Google. `@vit.ac.in` accounts are always participants. Database role flags do not grant access. Admin solves are test-only and do not score or appear on the leaderboard.

## 6. Participant workflow

1. Open the site and sign in with an allowed Google account.
2. Participants land on Guide after sign-in, including when they start from a link to a specific lab. In Challenges, choose Web to start a hosted instance or Local to download a VM image. Admins can set either category to Docker or static delivery. Browse challenges by category, search or unsolved. Every published, enabled challenge is listed while the event is running.
3. Open a challenge for its description, attachments, hints and flag form. If it uses a container, start the personal instance and use the connection details shown. Stop or revert it as needed.
4. Submit the flag. Flags have the form `VIT{...}`; dynamic flags are unique per user.
5. View unlocked hints, profile, solve history, score and leaderboard, as the event settings allow. Notifications announce event updates.

Endpoints and live updates:

| Data | Endpoint or mechanism |
| --- | --- |
| Session and CSRF token | `GET /api/session`. Mutations use the application's CSRF protection. |
| Challenge catalog | `/challenges/api/catalog` |
| Challenge detail | `/challenges/<id>/api` |
| Scoreboard | `/scoreboard/api/view` |
| Live updates | Socket.IO. Redis caches non-frozen standings. |

The front page also shows a scrolling credits strip at the bottom.

## 7. Admin operations

Access `/admin/` after signing in as an administrator.

- **Dashboard:** overview statistics.
- **CTF control:**
  - Event status (pause or resume) and the schedule.
  - Scoreboard visibility and freeze.
  - **Exclusive Access** for events: one button turns it on or off. Upload the access list as an Excel (`.xlsx`) or CSV file. Email addresses are picked up from any cell on any sheet, and only `@vitstudent.ac.in` addresses are kept. An upload replaces the list, or adds to it if "Add to the current list" is ticked. The list can be viewed and cleared.
  - While Exclusive Access is on, unlisted accounts are treated as signed out on every page, API call and socket connection, and see "Event going on right now, you don't have access." Admins are never locked out. Turning it off restores access without users signing in again.
  - Logic: `services/exclusive_access.py`, enforced in the user loader in `app.py`.
- **Challenges:**
  - Create and edit descriptions, categories, points (static or dynamic), files, flags, hints, images and instance settings.
  - Each row has a single **Enabled/Disabled** button that toggles the challenge.
  - The **Solves** column counts participant solves only.
- **Upload Docker challenge:** upload a zip containing a `Dockerfile` and `challenge.yml` (see [static/docker/challenge.yml.example](static/docker/challenge.yml.example); `flag_prefix` defaults to `VIT`). The examples in `examples/docker-challenges/` work as test uploads.
- **Users:**
  - Roles are clearly marked: a filled **Admin** badge with a coloured row edge, or an outlined **Player** badge.
  - Filter by status, admins or players.
  - View activity and solves, activate or deactivate accounts and adjust points.
- **Hints, notifications, submissions, dynamic flags:** manage hints and their costs, review hint logs, send notices, inspect or export submissions, and diagnose dynamic flags.
- **Settings:**
  - **Event** (name, subtitle, description, logo) and **Scoring** (first-blood bonus, decay function) each have their own Save button.
  - **Appearance:** four-blue palette with **Navy** (default) or **Neon** framing. Dark mode sets midnight panels (#0F2854) on a deeper canvas (#060F20), with ocean actions (#1C4D8D), blue accents (#4988C4) and ice text (#BDE8F5). Light mode reverses those roles. Choose a frame style, and a font chosen from Inter, Times New Roman, sans-serif, Comic Sans, Georgia, Verdana, Trebuchet MS or Courier New. Both apply site-wide to every visitor. Palettes and fonts are defined in [static/css/terminal.css](static/css/terminal.css). The custom background CSS feature was removed.
  - **System:** timezone and backup frequency.
- **Security â†’ Technology versions:**
  - A popup that reads versions live from the deployment: Python, OpenSSL, the app container's OS, MariaDB, Redis, Docker, and each service container and challenge image.
  - It also lists every pip and npm package and the bundled browser libraries.
  - **Copy as text** exports the list for advisory checks (OSV, GitHub Advisories, NVD).
  - Admins only. The bundled browser library versions are listed by hand in `services/version_inventory.py`, so update them if those files change.
- **Docker config and status, backups:** see sections 8 and 9.

Scores are individual. `services/scoring.py`, `models/submission.py`, `models/hint.py` and `models/challenge.py` define scoring: dynamic challenge values, hint costs and first-blood bonuses. Validate the event rules with test accounts before opening the competition.

## 8. Challenge containers and flags

**Docker settings.** In **Admin â†’ Docker config**, set the Docker engine, allowed images, resource limits, instance lifetimes and port range.

- Images must exist on the selected engine.
- A challenge's configuration specifies the image, container port, connection details and an optional flag path.
- Instances are tracked per user and reconciled in the background.
- Docker uploads are built by `services/docker_builder.py`. Review images, exposed ports and privileges.

**Connection links.** Links use the Docker settings hostname. If that's empty, they use `CHALLENGE_HOST`; otherwise, the request host. On EC2, `CHALLENGE_HOST` is set to the raw IP because the site's HSTS header would otherwise force `https://` onto the plain-HTTP challenge ports. The port range in Docker config must match the ports your firewall opens.

**Dynamic flags.**

- `utils/flag_hmac.py` generates them as `VIT{<hmac>}`, one per user and challenge.
- `services/container_manager.py` passes the flag to the instance in the `FLAG` environment variable, and the submit route checks it.
- On startup, `scripts/individual_schema.py` converts stored dynamic seeds from the old `CYS{...}` prefix to `VIT{...}`. Static flags are not rewritten.
- Instances started before a prefix change keep their old flag until restarted.

**Security.** Preserve `FLAG_HMAC_SECRET` when restoring or moving the service.

- **Docker API proxy.** The app has no Docker socket. It reaches Docker through the `docker-proxy` service (`tecnativa/docker-socket-proxy`) on the internal `docker_api` network, which allows only containers, images, builds, exec, networks, info and version. Volumes, swarm, plugins, secrets, registry auth and system endpoints return 403. This narrows what a compromised app can do, but container creation is still allowed, so the app remains a high-value target: keep the admin list short. For stronger isolation, point **Admin â†’ Docker config** at a separate Docker host over TLS.
- **Challenge containers** (`challenge_security_options` in `services/container_manager.py`, used for instances and admin test runs) start with every capability dropped except `CHALLENGE_CAPABILITIES` (default `CHOWN,DAC_OVERRIDE,FOWNER,SETGID,SETUID,NET_BIND_SERVICE,KILL`, which removes `NET_RAW`, `MKNOD` and other defaults), with `no-new-privileges`, a 256-process limit and no swap beyond the memory limit. They sit on the `cyberarena_challenges` bridge with inter-container traffic off.
- **Privilege-escalation challenges** that rely on `sudo`, `su` or SUID binaries need `CHALLENGE_NO_NEW_PRIVILEGES=false` in `.env`; the setting applies to every challenge, so prefer running such challenges on a separate Docker host.
- **Network isolation** comes from `scripts/harden_challenge_network.sh`, which blocks outbound traffic and access to the host from the challenge bridge. It is Linux-only (iptables); `scripts/deploy.sh` runs it on every deploy, and `--install` re-applies it at boot.

**Roman challenge import:**

```powershell
docker load -i <path-to-roman-challenge.tar>
docker build -t ctf-cyberarena-roman:local challenges/roman
docker compose exec -T blackbox python scripts/import_roman_challenge.py
```

## 9. Data, uploads, backups and migration

Compose passes `MAX_UPLOAD_SIZE` in bytes to Flask. The default allows 10 GiB across challenge attachments plus 64 KiB for form fields. Docker archives have a separate `DOCKER_UPLOAD_MAX_MB` limit of 10240 MiB. Extracted build contexts must also fit within 10 GiB. Nginx accepts 10241 MiB per request. Startup widens existing MariaDB challenge file sizes to BIGINT.

### Volumes

Compose defines named volumes for MariaDB (`mysql_data`), Redis (`redis_data`), uploads, logs and backups. Volume names may be prefixed with the Compose project name. This data is separate from the Git checkout.

### Upload security

Students on this platform study security, so treat every upload as hostile.

**Profile pictures** (`routes/auth.py`, `services/image_sanitizer.py`):

1. The extension and magic bytes must match PNG, JPEG or WebP.
2. The picture is then decoded with Pillow and re-encoded into a fresh file. This drops appended payloads such as HTML, JavaScript, PHP, web shells and ZIPs, along with EXIF, GPS and ICC metadata.
3. Animated images and images larger than 4096Ã—4096 are refused, and pictures are downscaled to 512px.
4. Files are stored under random names.
5. They are served with `nosniff` and a sandboxed `default-src 'none'` Content Security Policy. The global security-header hook keeps stricter per-route policies.

**Event logo:** goes through the same re-encoding (PNG, JPEG or WebP only).

**Exclusive Access lists:** capped at 5 MB and 50 MB uncompressed, which guards against zip bombs. Workbook XML is parsed with `defusedxml`.

**Tests:** [tests/test_avatar_security.py](tests/test_avatar_security.py) covers these cases.

### Backups

**Admin backups:** the admin UI can create, list, download, upload and restore backups (`routes/admin.py`, `services/backup_scheduler.py`).

**Hourly backups (opt-in):** Compose's `backup` service defaults to `HOURLY_BACKUPS_ENABLED=false`: no startup backup and no hourly cron job. Manual backups still work. To enable independent startup/hourly backups, explicitly set `HOURLY_BACKUPS_ENABLED=true` in `.env` and recreate the app and backup service with `docker compose up -d --build --wait blackbox nginx backup`. This service is separate from the admin application's schedule, which also defaults to disabled; the admin pages display a notice when the separate service is enabled. Its health check requires recent successful backups only while enabled. When enabled, it runs [backup.sh](backup.sh) every hour. It writes the same flat layout as the admin backups (`backup_hourly_<time>.sql.gz` with `.json`, `_redis.rdb` and, only when uploads changed, `_uploads.tar.gz`), so these also appear in **Admin â†’ Backups** and can be downloaded or restored there. It keeps `MAX_BACKUPS` (default 48) hourly backups and `MAX_UPLOAD_ARCHIVES` (default 6) uploads archives. Files are mode 600 and owned by the app user. Older backups in per-directory form still restore with `restore.sh`.

**Restore from the command line:** `docker exec -it blackbox-backup bash /usr/local/bin/restore.sh <backup_name>`. The backup service mounts uploads and Redis read-only, so the script prints the command for restoring uploads through the app container.

**Verify, don't assume.** Test a restore on an isolated stack before relying on it.

**Before risky deploys on EC2,** take a dump:

```bash
docker compose exec -T db sh -c 'mariadb-dump -u root -p"$MARIADB_ROOT_PASSWORD" ctf_platform' | gzip > ~/db-backups/<name>.sql.gz
```

The dumps taken so far are in `~/db-backups/` on the server.

### Schema upgrades

The Docker entrypoint and app startup run the schema upgrades in `scripts/db_schema.py` and `scripts/individual_schema.py`. They are idempotent and do the following:

- Add `google_sub`.
- Drop retired tables and columns: teams, challenge prerequisites, unlocks, ACT, and branching (`challenge_flags.unlocks_challenge_id`).
- Create new tables, such as `access_allowlist`.
- Convert `CYS` dynamic seeds to `VIT`.

Back up before upgrading an older database.

## 10. Deployment

### Current test server (AWS EC2)

| Item | Value |
| --- | --- |
| URL | https://3-25-104-123.sslip.io (Caddy terminates HTTPS with a Let's Encrypt certificate) |
| Instance | t3.medium, ap-southeast-2, Ubuntu 26.04, Docker and Compose |
| SSH | Host alias `blackbox-aws` (user `ubuntu`), configured in `~/.ssh/config` with the key file |
| Security group | Inbound 22, 80, 443 and the challenge port range 30000â€“30400 |
| Code location | Bare repo `~/blackbox.git` (the `aws` git remote). Its `post-receive` hook checks out `main` into `~/Blackbox`. |
| Server-only files | `~/Blackbox/.env` (`FLASK_ENV=production`, Google redirect `https://3-25-104-123.sslip.io/auth/google/callback`, `CHALLENGE_HOST=3.25.104.123`, `APP_BIND_ADDRESS=127.0.0.1`, `CHALLENGE_BIND_ADDRESS=0.0.0.0`). `docker-compose.override.yml` adds Caddy and caps Redis at 256 MB. `Caddyfile` proxies to `blackbox:8000`. None of these are in Git. |

**Deploy:** commit to `main`, then run:

```bash
bash scripts/deploy.sh
```

It pushes `main` to the server, rebuilds the `blackbox` service and waits for `/health` (about 40 seconds for a code-only change). The changes must be committed first; uncommitted work is not deployed. Take a database dump first if the change touches the schema. The remote also holds a `redesign-and-triage` branch from before the switch to `main`; the hook ignores it.

### Production hosting

**HTTPS (Linux).** Compose serves the site over HTTPS through nginx with a Let's Encrypt certificate:

1. Point a DNS name at the server and open ports 80 and 443 (plus the challenge port range).
2. In `.env`, set `DOMAIN=<that name>`, optionally `LETSENCRYPT_EMAIL=<address>` for expiry notices, `FLASK_ENV=production`, and `GOOGLE_REDIRECT_URI=https://<DOMAIN>/auth/google/callback` (register the same URI with Google). Set `LETSENCRYPT_STAGING=1` for a first trial run to avoid Let's Encrypt rate limits, then remove it and delete the staging certificate with `docker compose run --rm --entrypoint sh certbot -c 'rm -rf /etc/letsencrypt/live/cyberarena /etc/letsencrypt/archive/cyberarena /etc/letsencrypt/renewal/cyberarena.conf'`.
3. Run `sudo bash scripts/harden_challenge_network.sh --install`, then `docker compose up -d --build`.

`certbot-init` writes a temporary self-signed certificate so nginx can start; the `certbot` service then obtains the real one through the port-80 webroot (retrying hourly on failure) and renews it twice a day. nginx reloads itself within five minutes of a certificate change. Port 80 only serves ACME challenges and redirects to `https://<DOMAIN>`. TLS 1.2 and 1.3 are accepted; any other host name, and the raw IP, is refused at the TLS handshake.

**If an older Caddy override is present** (the EC2 test server's `docker-compose.override.yml`), remove its Caddy service before deploying: Caddy and nginx both need ports 80 and 443.

- **Callback and cookies:** production uses secure cookies, so plain HTTP won't work.
- **Reverse proxy:** nginx overwrites `X-Forwarded-For`, `-Proto`, `-Host` and `-Port` and strips `X-Forwarded-Prefix`; the app trusts exactly that one hop (`PROXY_FIX_X_*`, prefix off). Security headers are set once by nginx (shared in `conf/nginx/snippets/`); the app's Content Security Policy passes through. Static files are cached for one hour, so a redeploy reaches every browser within that time.
- **Infrastructure:** review the firewall, challenge port range, resource limits, backups, credentials and logging.
- **Before opening:** turn on Exclusive Access with the participant list.

The EC2 test setup is not evidence that load testing or isolation review is complete.

## 11. Development and testing

On Windows, with Python and Node installed:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

- **Status:** on 22 November 2026, all 198 tests passed. The suite uses `unittest`; `pytest` is not installed in the venv.
- **Fixtures:** tests run against a SQLite fixture with a fake Redis (`tests/ui_fixture.py`), not against MariaDB.
- **Browser tests:** `tests/browser_*.py` need Playwright and a running app.
- **Lint:** run `npx eslint src` in `frontend/` before deploying. The Vite build does not catch undefined variables in JSX, and an earlier runtime error of this kind left the challenges page blank.
- **Frontend files outside `frontend/`:** the Docker frontend build stage copies only `static/css/terminal.css` and `static/css/account-menu.css` from outside `frontend/`. If the React styles start importing another file from `static/`, add it to the `COPY` line in the [Dockerfile](Dockerfile).

## 12. Troubleshooting

| Symptom | Where to look |
| --- | --- |
| Google button unavailable, or sign-in returns to the login page | Check `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` and a real `SECRET_KEY` of at least 32 characters. Recreate the app after `.env` changes. Check app logs. |
| `redirect_uri_mismatch` | Register the exact callback URL, including scheme, host, port and path. |
| "Event going on right now, you don't have access" | Exclusive Access is on and the account's email isn't on the list. Add it in Admin â†’ CTF control, or turn the mode off. |
| Admin page inaccessible | Check the address in `GOOGLE_ADMIN_EMAILS` and recreate the app, or check grants in Admin â†’ Users. |
| Challenge link "not reachable" | Check that the instance port is inside the Docker config port range and open in the firewall or security group. Check that the link uses `http://` and the raw IP (`CHALLENGE_HOST`), not the HTTPS hostname. |
| Challenge instance fails | Check the Docker engine, image existence and allowlist, resource and port limits, `docker compose logs blackbox`, and `docker compose logs docker-proxy` (a 403 there means the app used a Docker API section the proxy does not allow). |
| Old `CYS{...}` flag shown | The instance predates the prefix change. Stop and restart it. |
| Page blank after a frontend change | Open the browser console. Usually a runtime error in a React component; run ESLint. |
| UI changes not visible | Rebuild the image (the React bundle is built into it), then hard-refresh the browser. |
| "Lost connection to MySQL" right after a restart | A one-off message while MariaDB reconnects. Harmless if `/health` is OK afterwards. |
| Health or database failure | Check `docker compose ps`, app, database and cache logs, volume capacity and credentials. |
| Restore incomplete | Inspect backup metadata and component files, and test restores on an isolated stack. |

## 13. Handoff checklist

1. Transfer repository access (`main` is the working branch). Include this file, README.md and AGENT.md.
2. Transfer Google Cloud project and OAuth client administration. Never send credentials in the repository.
3. Securely transfer the environment secrets, especially the persistent `FLAG_HMAC_SECRET`, and agree who may rotate them.
4. Transfer the AWS account access (an IAM user, not root), the EC2 key pair and the server-only files listed in section 10.
5. Inventory Docker volumes, off-host backups, challenge images and domains. Verify a restore away from the live stack.
6. Before an event, check the dependency versions in Admin â†’ Technology versions against current advisories.
7. Before an event, test end to end with one admin and one player account: sign-in, Exclusive Access, challenge launch, flag submission, scoreboard update and hints.
8. Decide whether `@vit.ac.in` access is needed, and implement and test it explicitly if so.


### Google login authorization

Google authenticates the account; the server requires a verified email and matching Workspace hosted-domain claim. `@vit.ac.in` accounts are participants, even if listed as admins. `@vitstudent.ac.in` accounts must be present in `access/student_allowlist.xlsx`. Initially the workbook contains the special entry `*@vitstudent.ac.in`, allowing every student account. To restrict access, remove that entry and add one full student email per cell, then save the same workbook. The app reads it on each request, so a removed student loses access on the next HTTP request. The workbook is fail-closed if missing, invalid or unreadable. Avoid editing it while an event is active unless a brief interruption is acceptable.

Compose mounts the `access` directory read-only into the app, so in-place and atomic spreadsheet saves both reach the container; keep that directory and its workbook on the production host when deploying. Protect its write access: anyone who can modify it can authorize student logins. Each app worker checks workbook file metadata roughly every two seconds; only a changed file triggers parsing and session reconciliation. It revokes removed students? sessions and disconnects their live sockets. A denied HTTP request also triggers reconciliation. Keep a removal in the workbook until it has been observed before re-adding the address: edits made and undone between checks, or entirely while the app is stopped, cannot be detected.

Only student addresses listed in `GOOGLE_ADMIN_EMAILS` receive admin access, and they must also pass the workbook check. Database role grants and the dashboard cannot grant administrator privileges. Recreate the app after changing `.env`. Exclusive Access mode is a separate event restriction on students; staff and configured admins bypass it.

Login sessions are registered in Redis for up to 24 hours. Logout revokes the current session server-side, including copies of its cookie, without signing out other sessions. Redis failure or eviction denies access until sign-in is retried; if logout cannot reach Redis it reports failure. Existing sessions from before the session registry must sign in again. When a valid workbook removes a student, the workbook monitor also revokes their sessions and disconnects their live sockets.
