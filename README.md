# CyberArena

CyberArena is a capture-the-flag platform where each participant competes on their own. Participants sign in with their VIT Google Workspace account, start a personal instance of a challenge, submit flags unique to them, unlock hints and climb a live leaderboard. Organizers run the event from an admin console. From there they can manage challenges, users, Docker instances, event access and backups.

![CyberArena landing page](docs/screenshots/landing.png)

## Features

**For participants**

- **Google sign-in** for verified VIT student and staff Workspace accounts. There are no passwords to manage.
- **Challenge catalog** you can search and filter by category or by unsolved.
- **Live instances.** Launch a private Docker copy of a challenge, then stop or revert it whenever you like.
- **Per-user dynamic flags** (`VIT{...}`) generated with an HMAC, so one participant's flag doesn't work for anyone else.
- **Hints** paid for with points, **first-blood** bonuses, and a **live leaderboard** updated over Socket.IO.
- **Profile** with your solve history and an optional profile picture. Every upload is sanitized.
- **Light and dark modes.**

**For organizers**

- **Dashboard** with participant, challenge, submission, solve and instance counts.
- **CTF control:** pause or resume the event, set a schedule, freeze the scoreboard or change who can see it.
- **Exclusive Access:** restrict the site to an uploaded `.xlsx` or CSV list of participant emails.
- **Challenge management.** Static or dynamic scoring, files, flags, hints, and Docker instance settings. You can also upload a zip containing a `Dockerfile` and `challenge.yml` to add a Docker challenge.
- **Users:** activate or deactivate accounts and adjust points.
- **Submissions, hint logs, notifications and dynamic-flag diagnostics.**
- **Backups and restore**, run by hand or on a schedule.
- **Technology versions:** a live list of every runtime, service and package version, for checking against security advisories.
- **Appearance:** a site-wide colour palette (Navy or Neon) and font.

## Screenshots

| Challenges (participant) | Admin dashboard |
| --- | --- |
| ![Challenge catalog](docs/screenshots/challenges.png) | ![Admin dashboard](docs/screenshots/admin-dashboard.png) |

**CTF control in light mode**, showing event status and Exclusive Access:

![CTF control, light mode](docs/screenshots/ctf-control-light.png)

## Architecture

```mermaid
flowchart LR
  Browser[Browser: React UI / admin pages] --> Proxy[Caddy or Nginx]
  Proxy --> App[Flask + Gunicorn/gevent + Socket.IO]
  Browser --> Google[Google sign-in]
  Google --> App
  App --> DB[(MariaDB)]
  App --> Redis[(Redis)]
  App --> Docker[Docker engine]
  Docker --> Instances[Per-user challenge instances]
```

- **Participant UI:** React 19, React Router 7 and Vite. Flask serves the built bundle from the same origin as the API.
- **Admin console:** server-rendered Jinja templates that use the same theme as the participant UI.
- **Backend:** Python 3.11, Flask 2.3, SQLAlchemy 2.0, Flask-Login, Authlib and Flask-SocketIO, running on Gunicorn with gevent.
- **Data:** MariaDB 10.11 stores the records. Redis 7 handles caching, standings and Socket.IO.
- **Challenges:** the app starts per-user containers through the Docker socket.

## Quick start (Docker)

**Prerequisites:** Docker Desktop with Compose, and a Google OAuth client of type **Web application**.

1. **Configure the environment.** Copy `.env.example` to `.env` and set at least these values:

   ```dotenv
   FLASK_ENV=development
   APP_BIND_ADDRESS=127.0.0.1
   SECRET_KEY=<random, at least 32 characters>
   FLAG_HMAC_SECRET=<separate random secret; never change it once set>
   GOOGLE_CLIENT_ID=<client id>
   GOOGLE_CLIENT_SECRET=<client secret>
   GOOGLE_REDIRECT_URI=http://localhost:8000/auth/google/callback
   GOOGLE_ADMIN_EMAILS=<organizer@vitstudent.ac.in>
   ```

   Also change the database credentials and `MYSQL_ROOT_PASSWORD` from their defaults. Never commit `.env`.

2. **Build and start** the app, database and cache:

   ```sh
   docker compose up -d --build --wait blackbox nginx
   docker compose ps
   ```

3. **Open** <http://localhost:8000>. To check that the app, database and Redis are all up, open <http://localhost:8000/health>.

4. **Sign in** with an address listed in `GOOGLE_ADMIN_EMAILS`, then open `/admin/`.

Routine operations:

| Situation | Command |
| --- | --- |
| After a code change | `docker compose up -d --build --wait blackbox nginx backup` |
| After changing `.env` only | `docker compose up -d --force-recreate --wait blackbox` |
| View app logs | `docker compose logs --tail=60 blackbox` |

> **Never run `docker compose down -v`** for routine maintenance. It deletes the database, uploads and backup volumes. Keep `FLAG_HMAC_SECRET` stable, because changing it changes every dynamic flag. Changing `SECRET_KEY` signs everyone out.

If Docker Desktop on Windows fails to mount this checkout with `mkdir
/run/desktop/mnt/host/d: file exists`, check the drive inside Docker's WSL
environment:

```powershell
wsl -d docker-desktop --cd / -u root -- ls -ld /mnt/host/d
```

If that reports an I/O error even after restarting Docker Desktop, and no running
containers are using that drive, reattach the failed mount and retry startup:

```powershell
wsl -d docker-desktop --cd / -u root -- sh -c 'umount /mnt/host/d && mount -t drvfs D: /mnt/host/d'
docker compose up -d --wait
```

These paths are for a checkout on `D:`; use the matching drive for your checkout.
The backup service builds its own image with cron and Redis tools installed, so
it can run on the isolated database network. After changing backup scripts, run
`docker compose up -d --build --wait backup`. With `DOMAIN=localhost`, nginx uses
the temporary self-signed certificate and certbot skips public certificate requests.

### Google sign-in setup

1. In Google Cloud, go to **Google Auth Platform → Branding** and set the app name and support email. Under **Audience**, pick **Internal** if the project is inside the VIT Workspace organization, or **External** if it isn't.
2. Under **Clients**, create a **Web application** client. Register the exact `GOOGLE_REDIRECT_URI` as an authorized redirect URI. No JavaScript origin is needed.
3. Put the client ID and secret in `.env`, then recreate the app.

Google accounts require a verified `@vitstudent.ac.in` or `@vit.ac.in` address and matching Workspace domain. Student addresses must also be allowed by `access/student_allowlist.xlsx`, which initially allows all students. Remove the wildcard and add individual addresses to restrict access. Staff are participants. Only eligible student addresses in `GOOGLE_ADMIN_EMAILS` are administrators. See [Google login authorization](documentation.md#google-login-authorization).

> Admin solves are test-only: they don't score and don't appear on the leaderboard. Test real solves with a separate non-admin account.

## Docker challenges

1. In **Admin → Docker config**, set the engine, allowed images, resource limits, instance lifetimes and port range. The app reaches the local engine through the `docker-proxy` service; leave the engine field empty to use it.
2. Add challenges in one of two ways:
   - Build or load an image and configure it in **Admin → Challenges**.
   - Upload a zip with a `Dockerfile` and `challenge.yml` in **Admin → Upload Docker challenge**. [static/docker/challenge.yml.example](static/docker/challenge.yml.example) shows the format.
3. Each instance gets its participant's flag in the `FLAG` environment variable.

Example challenges you can upload are in [examples/docker-challenges/](examples/docker-challenges/): Backstage (web), Postcard (crypto), Sunset (forensics) and Harbor Lane (OSINT). Each one comes with a `SOLUTION.md`.

To import the bundled **Roman Challenge** (crypto, 50 points), run:

```sh
docker load -i /path/to/roman-challenge.tar
docker build -t ctf-cyberarena-roman:local challenges/roman
docker compose exec -T blackbox python scripts/import_roman_challenge.py
```

Challenge connection links use the hostname from Docker config. If that is empty, they fall back to `CHALLENGE_HOST`, then to the request host. The port range must match the ports your firewall opens.

## Development

On Windows, with Python and Node installed:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

- The tests run against a SQLite fixture with a fake Redis ([tests/ui_fixture.py](tests/ui_fixture.py)). They don't need MariaDB.
- Before deploying frontend changes, run `npx eslint src` in `frontend/`. The Vite build does not catch undefined variables in JSX.
- To preview the UI without Google, see [docs/ui-requirements.md](docs/ui-requirements.md). It covers the disposable preview server and the browser smoke tests.

### Project layout

| Path | Contents |
| --- | --- |
| [app.py](app.py), [config.py](config.py) | App factory, configuration, session loader, health check |
| [routes/](routes/) | Auth, challenges, scoreboard, admin, hints, notifications, containers |
| [models/](models/) | SQLAlchemy models |
| [services/](services/) | Scoring, standings, Docker orchestration, backups, Exclusive Access, image sanitizing |
| [frontend/src/](frontend/src/) | React participant app |
| [templates/admin/](templates/admin/), [static/](static/) | Admin console templates, shared CSS and JS |
| [scripts/](scripts/) | Schema upgrades, import utilities, [deploy.sh](scripts/deploy.sh) |
| [tests/](tests/) | Unit, integration and browser tests |

## Deployment

For an IT-provided domain and production server, follow the detailed
[production deployment runbook](docs/production-deployment.md). It covers DNS,
certificate ownership, Google sign-in, challenge networking, backups and launch checks.

For a real event:

- Serve the site over HTTPS on a stable hostname, with `FLASK_ENV=production`.
- Register the exact HTTPS callback URL with Google.
- Put the app behind a reverse proxy. Compose trusts one forwarded hop.
- Review the firewall, the challenge port range, resource limits and backups.
- Turn on **Exclusive Access** with the participant list before opening the event.

[scripts/deploy.sh](scripts/deploy.sh) deploys the committed `main` branch to the test server. Section 10 of [documentation.md](documentation.md#10-deployment) has the details, including how to take a database dump first.

## Security notes

- Uploaded images are checked by magic bytes, then re-encoded with Pillow. This strips appended payloads and metadata. They are stored under random names and served with a strict Content Security Policy.
- Exclusive Access spreadsheets are size-capped and parsed with `defusedxml`.
- The app can control the Docker host through the Docker socket, so isolate untrusted challenge images.
- Before an event, check the versions under **Admin → Technology versions** against current security advisories.

## Documentation

- [documentation.md](documentation.md): full operations handoff, covering identity, admin features, flags, backups, deployment and troubleshooting.
- [AGENT.md](AGENT.md): map of which file or function to edit for each feature.
- [docs/ui-requirements.md](docs/ui-requirements.md): local UI preview and browser tests.

## License

[GNU General Public License v3.0](LICENSE)

For instance capacity, dedicated-network firewall setup, log limits and complete backup recovery, see [Event reliability](docs/event-reliability.md).
