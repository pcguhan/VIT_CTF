# CyberArena production deployment with an IT-provided domain

## Vulnerability disclosure policy deployment reminder

The public policy is at `/vdp`, linked on the right side of the homepage's lab
environment footer. Set `DOMAIN` in the production `.env` to the actual public
hostname before launch. Compose passes that value to the app and the policy's
Scope section displays it automatically. Localhost or an unset value shows only
"CyberArena production website"; the production domain has intentionally been
deferred by the operator. For a non-Compose deployment, export `DOMAIN` for Flask.
Recreate the app when changing it and check `/vdp` while signed out.

Confirm `hodcc.byb@vit.ac.in` is monitored, PGP can be supplied on request, and the
3-business-day acknowledgement, 14-day update and 90-day coordinated disclosure
commitments can be met. Update the policy's last-updated date when changing its
terms. The page contains no PGP key or fingerprint.

Prepared against this checkout on 20 December 2026. This runbook describes work
to perform on a production server; writing it does not provision a server or
change the running local deployment. Replace all example names, addresses, paths,
credentials and port ranges with values agreed with IT.

## Contents

1. [Required changes](#1-required-changes-at-a-glance)
2. [IT decisions](#2-obtain-these-decisions-from-it-first)
3. [Deployment topology](#3-choose-the-production-topology)
4. [Server preparation](#4-prepare-the-server)
5. [DNS and networking](#5-dns-and-network-configuration)
6. [Production environment](#6-create-the-production-environment-file)
7. [Google OAuth and access](#7-configure-google-oauth-and-application-access)
8. [HTTPS certificates](#8-https-certificates-and-renewal)
9. [Challenge connectivity](#9-challenge-connectivity-and-isolation)
10. [First startup](#10-first-production-startup)
11. [Acceptance checks](#11-acceptance-checks-before-opening-the-event)
12. [Backups and recovery](#12-backups-migration-and-recovery)
13. [Monitoring and updates](#13-monitoring-and-updates)
14. [Troubleshooting](#14-troubleshooting)
15. [Handover](#15-handover-record)

## 1. Required changes at a glance

For a new Linux server terminating HTTPS itself, the application does not need a
frontend URL rewrite or a separate frontend host. Docker builds React and Flask
serves the UI and API from the same origin. The main changes are deployment
configuration, infrastructure, identity settings and operational procedures.

The earlier Windows failure was Docker Desktop's broken WSL mount for `D:`. That
repair is specific to the workstation; do not run those drive-remount commands on
a Linux server. Keep the backup image fix: its tools must be installed at build
time because its runtime network is isolated. The localhost certificate exception
also stays: a real production domain automatically uses normal certificate issuance.

| Area | Change needed | Location |
| --- | --- | --- |
| Hosting | Dedicated supported Linux server, Docker Engine, Compose and storage | IT infrastructure |
| Domain | DNS pointing to the correct server/NAT/load-balancer endpoint | IT DNS |
| TLS | Choose who issues, installs and renews the certificate | Section 8 |
| Runtime | `FLASK_ENV=production`, `WORKERS=1` | Server `.env` |
| Secrets | Independent strong secrets and non-default database passwords | `.env` and IT secret store |
| Google login | Production OAuth client and exact HTTPS callback | Google Cloud and `.env` |
| Authorization | Eligible admin emails and student workbook | `.env`, `access/student_allowlist.xlsx` |
| Challenges | Reachable address, port range, images and resource limits | `.env`, Admin > Docker config, IT firewall |
| Isolation | Install and verify challenge-network firewall policy | `scripts/harden_challenge_network.sh` |
| Recovery | Offsite backups, secret recovery and a restore rehearsal | IT backup system and section 12 |
| Operations | Health, certificate, resource and backup-age alerts | IT monitoring |
| Automation | Replace test-server-specific deployment assumptions | `scripts/deploy.sh` |

## 2. Obtain these decisions from IT first

A domain does not by itself provide a server, a certificate or network access.
Complete this worksheet before deployment.

| Item | Information to record |
| --- | --- |
| Website hostname | For example `arena.example.edu`, without scheme, path or port |
| Intended audience | Public internet, campus networks only, or VPN only |
| Server addressing | Stable private IP, public/NAT IP if applicable, IPv6 decision |
| Server ownership | OS, patch owner, Docker access, maintenance/reboot windows |
| DNS ownership | Who creates A/AAAA records, changes TTL and handles cutover |
| Certificate ownership | Server ACME, IT-provided files, or IT edge termination |
| Validation access | Can the CA reach port 80, or will IT automate DNS-01? |
| CA restrictions | Institutional certificate policy and applicable CAA records |
| Proxy topology | Existing WAF, CDN, reverse proxy or load balancer |
| Challenge endpoint | Participant-reachable IP/name and TCP/UDP port allocation |
| Egress | DNS, time synchronization, registries, Google identity and ACME |
| Admin access | SSH via VPN/bastion, named operators, emergency access |
| Capacity | Expected users and simultaneous challenge instances |
| Backups | Off-host destination, retention, encryption and recovery owner |
| Recovery objectives | Maximum acceptable data loss and recovery time |
| Monitoring | Alert recipients and ownership outside event hours |
| Data policy | Retention/access rules for student data, uploads and logs |

Use a dedicated hostname served at `/`, such as `https://arena.example.edu/`.
Hosting at `/arena/` needs additional frontend, application, cookie, proxy and OAuth
work. The current Compose configuration trusts no forwarded URL prefix.

## 3. Choose the production topology

### A. Server nginx terminates TLS and obtains a public certificate

This matches the committed Compose setup most closely:

```mermaid
flowchart LR
    Browser -->|HTTPS 443| Nginx
    Nginx -->|HTTP 8000, Docker network| App
    App --> DB[(MariaDB)]
    App --> Cache[(Redis)]
    App --> Proxy[Docker socket proxy]
    Proxy --> Engine[Docker Engine]
    Browser -->|Allocated challenge port| Labs[Challenge containers]
    CA[Certificate authority] -->|HTTP 80 validation| Nginx
```

Use it when DNS and ports 80/443 route to this server and IT permits Let's Encrypt.
A fresh domain requires configuration changes, not new certificate code.

### B. Server nginx uses an IT-supplied certificate

IT supplies/installs a certificate chain and private key. Disable this project's
ACME services and mount IT's certificate directory into nginx. Section 8 provides
an override example. Ensure participant devices trust the issuing CA.

### C. IT's load balancer or reverse proxy terminates TLS

Choose the origin connection explicitly:

- **HTTPS origin:** keep nginx HTTPS and configure IT's proxy to use the correct
  Host and SNI and validate the origin certificate. Arrange validation routing if
  the origin uses this project's HTTP-01 automation.
- **HTTP origin:** provide a separate nginx origin configuration. The current
  port-80 server redirects normal requests to HTTPS; using it unchanged can cause
  a redirect loop behind an HTTPS-terminating proxy.

Restrict origin access to IT's proxy and approved monitoring sources. Review
`conf/nginx/snippets/proxy.conf`, `app.py`'s `ProxyFix`, and Compose's hardcoded
`PROXY_FIX_*` settings together. Current nginx overwrites forwarded headers using
its direct peer and local scheme: it can otherwise log the load balancer as every
client, or report HTTP for an HTTPS visitor at an HTTP origin.

Define which trusted hop overwrites each header. Do not blindly increase trust
counts or trust arbitrary `X-Forwarded-For`. Verify rate-limit identities, logged
client IPs, secure cookies and OAuth redirects. Preserve `/socket.io/` WebSocket
upgrades, upload limits and suitable idle/request timeouts across every proxy.

The first-start commands below assume topology A unless stated otherwise.

## 4. Prepare the server

Use an IT-managed supported Linux installation with Docker Engine and the Compose
plugin. It avoids a dependency on desktop login sessions and Windows drive sharing.
Follow Docker's current procedure for the selected OS; Ubuntu instructions are in
the [official installation guide](https://docs.docker.com/engine/install/ubuntu/).
Install Buildx as well. Commands here assume an authorized operator has Docker
access; restrict that highly privileged access to designated operators.

```bash
docker version
docker compose version
sudo systemctl enable --now docker
timedatectl status
df -h
docker system df
```

Size for the actual challenge workload. A small pilot could start planning around
4 vCPU, 8â€“16 GiB RAM and SSD storage; this is not a tested capacity guarantee. The
current Redis command permits up to 2 GiB for data, MariaDB configures a 512 MiB
InnoDB buffer pool, and each active challenge adds resource demand. Builds need
additional headroom. Thirty instances capped at 256 MiB can consume 7.5 GiB for
challenge memory alone, before the platform and OS.

Reserve disk for uploads, database growth, local backups, image layers and build
cache. Upload limits currently permit roughly 10 GiB files. Load-test the intended
number of users/instances and configure alerts before opening the event.

Use a stable local Linux path, for example `/srv/cyberarena`. The firewall systemd
unit records the script's absolute path. Before a fresh installation, choose a
stable `COMPOSE_PROJECT_NAME`, such as `cyberarena`, in `.env`. Changing project
identity later can select new named volumes and make the database appear empty.
Changing it on an existing installation requires an explicit volume migration.

The Compose file also uses fixed container names; two full stacks on one daemon
need further changes to container names and port bindings.

## 5. DNS and network configuration

### Website DNS

Ask IT to point the A record to the correct public/NAT endpoint, or internal
endpoint for a campus-only service. Publish AAAA only when IPv6 routing and firewall
policy work. Check from participant networks, not only from the server: split DNS
and NAT loopback can produce different results.

```bash
dig +short A arena.example.edu
dig +short AAAA arena.example.edu
dig CAA example.edu
```

Have IT check inherited CAA restrictions too. A stale AAAA record can route clients
or certificate validation to the wrong endpoint.

The built-in TLS flow uses HTTP-01, which requires external validation access on
port 80. For internal-only deployment without that access, use IT certificates or
arrange DNS-01 automation. This repository does not supply a DNS-provider plugin
or credentials workflow. DNS-01 uses public DNS validation without requiring the
web server itself to be public. See
[Let's Encrypt challenge types](https://letsencrypt.org/docs/challenge-types/).

### Inbound firewall/NAT policy

| Port | Intended exposure | Purpose |
| --- | --- | --- |
| TCP 443 | Participants, or IT proxy only for an origin | Website HTTPS |
| TCP 80 | Reachable by the CA for topology A | ACME validation and normal HTTP redirect |
| TCP 22 | Admin VPN/bastion/named networks only | SSH |
| Example TCP 30000â€“30400 | Intended participant networks | Allocated challenge services |
| TCP 8000 | Loopback only | Application origin and server-local health |
| TCP 3306, 6379, 2375, 2376 | No public publication | DB, Redis and Docker engine interfaces |

The challenge range is an example, not a required default. Match Admin > Docker
config, host firewall, campus firewall and NAT. Open UDP only when the actual
application/container configuration supports and needs it. A normal HTTP load
balancer will not forward arbitrary challenge TCP services.

Docker-published ports require Docker-aware firewall controls; do not assume UFW
alone blocks them. The supplied isolation script targets the iptables
`DOCKER-USER` path. A native nftables Docker backend needs equivalent enforcement;
creating an iptables chain does not prove packets traverse it. Have IT verify the
backend and exposure. See [Docker's iptables documentation](https://docs.docker.com/engine/network/firewall-iptables/).

### Outbound requirements

The host/build environment needs DNS and access to its image/package, Python and
Node registries. The app needs Google discovery/token endpoints; certbot needs
ACME. Agree proxy and CA trust configuration with IT if HTTPS inspection is used.
Do not disable certificate verification. Keep server time synchronized.

These permissions apply to management/application traffic. Retain restrictive
egress for participant challenge containers.

## 6. Create the production environment file

On a **new** installation:

```bash
cd /srv/cyberarena
umask 077
cp .env.example .env
chmod 600 .env
```

Do not overwrite an existing production `.env`. Use separate production
credentials and keep a protected recovery copy in IT's secret store. Never commit
secrets or paste resolved Compose output into tickets. Docker administrators can
inspect environment variables; file permissions do not replace secret management.

Generate each secret independently with an approved generator. If host Python is
available, one option is:

```bash
python3 -c 'import secrets; print(secrets.token_hex(32))'
```

Use separate outputs for each secret/password. Hexadecimal database passwords
avoid connection-URL and Compose interpolation characters. The current Compose
file embeds passwords directly in a URL; arbitrary passwords containing `@`, `:`,
`/`, `#`, `%` or `$` need careful URL encoding/interpolation handling.

Example values to replace:

```dotenv
COMPOSE_PROJECT_NAME=cyberarena
DOMAIN=arena.example.edu
LETSENCRYPT_EMAIL=it-operations@example.edu
LETSENCRYPT_STAGING=0

FLASK_ENV=production
SECRET_KEY=REPLACE_WITH_ONE_NEW_RANDOM_SECRET
FLAG_HMAC_SECRET=REPLACE_WITH_A_DIFFERENT_NEW_RANDOM_SECRET
WORKERS=1

CTF_NAME=CyberArena
CTF_DESCRIPTION=Authorized university CTF platform
DATABASE_NAME=cyberarena
DATABASE_USER=cyberarena_app
DATABASE_PASSWORD=REPLACE_WITH_A_NEW_RANDOM_HEX_PASSWORD
MYSQL_ROOT_PASSWORD=REPLACE_WITH_ANOTHER_RANDOM_HEX_PASSWORD

GOOGLE_CLIENT_ID=REPLACE_WITH_PRODUCTION_CLIENT_ID
GOOGLE_CLIENT_SECRET=REPLACE_WITH_PRODUCTION_CLIENT_SECRET
GOOGLE_REDIRECT_URI=https://arena.example.edu/auth/google/callback
GOOGLE_ADMIN_EMAILS=eligible-organizer@vitstudent.ac.in

APP_BIND_ADDRESS=127.0.0.1
CHALLENGE_BIND_ADDRESS=0.0.0.0
CHALLENGE_HOST=203.0.113.10
PUBLIC_IP=203.0.113.10
CHALLENGE_NO_NEW_PRIVILEGES=true
CHALLENGE_CAPABILITIES=CHOWN,DAC_OVERRIDE,FOWNER,SETGID,SETUID,NET_BIND_SERVICE,KILL

MAX_UPLOAD_SIZE=10737483776
DOCKER_UPLOAD_MAX_MB=10240
MAX_BACKUPS=48
MAX_UPLOAD_ARCHIVES=6
```

`203.0.113.10` is a documentation address: use the real participant-reachable
challenge endpoint. Website DNS and Google account email domains are separate;
changing the website domain does not change who can sign in.

### Important behavior in this checkout

- `FLASK_ENV=production` selects `ProductionConfig`, disables debug and enables
  secure session cookies. Production login requires HTTPS.
- Keep `WORKERS=1`. Gunicorn/Socket.IO currently holds some state in process
  memory. More workers or app replicas require architecture and integration work.
- Preserve `FLAG_HMAC_SECRET` when migrating an existing event: changing it changes
  per-user dynamic flags. A fresh independent event should have a new secret.
  Changing `SECRET_KEY` invalidates session cookies.
- `.env` supplies Compose interpolation; it is not passed wholesale to containers.
  Compose constructs `DATABASE_URL`, fixes Redis to `redis://cache:6379/0`, fixes
  upload/log/backup paths and sets proxy trust. Editing `.env` entries such as
  `DATABASE_URL`, `REDIS_URL`, `LOG_FOLDER`, `REVERSE_PROXY` or `PROXY_FIX_X_FOR`
  alone does not override those explicitly configured Compose values.
- `DEBUG=False` is not forwarded by Compose. Selecting production config is what
  disables debug here.
- `AUTO_INIT_DB` and `WITH_SAMPLE_DATA` are also not forwarded by current Compose.
  The default entrypoint creates tables and runs schema helpers without invoking
  the optional sample-data initializer. Those `.env` entries alone do not enable it.
- MariaDB initialization credentials apply when its data volume is empty. Editing
  `.env` later does not alter database accounts/passwords. Rotate credentials in
  MariaDB and synchronize the app/backup configuration.
- Redis is unauthenticated on an isolated internal network. Adding authentication
  needs coordinated app URL, health-check, backup and restore changes; setting a
  lone `.env` password is insufficient.
- Exported shell variables can override interpolation inputs. Remove stale
  development values from deployment shells and inspect effective configuration
  privately. See [Compose environment precedence](https://docs.docker.com/compose/how-tos/environment-variables/envvars-precedence/).

## 7. Configure Google OAuth and application access

Use a production OAuth client of type **Web application**, preferably separate
from development.

1. Establish the Google Cloud project owner, permitted audience and organizational
   app-access restrictions with Workspace administrators.
2. Configure Google Auth Platform branding/support contacts and audience. Verify
   access for intended student and staff Workspace populations; separate email
   domains are not necessarily the same Google organization.
3. Add this exact authorized redirect URI:

   ```text
   https://arena.example.edu/auth/google/callback
   ```

4. Put the matching ID, secret and callback in the production `.env`.
5. Complete authorized-domain/consent requirements requested by Google. Remove
   obsolete production callbacks after a controlled migration; keep localhost
   callbacks on the development client.
6. Test real browser sign-in with a participant and an eligible admin after TLS
   trust is working.

The redirect must exactly match Google's registered URI, including scheme, host,
path, port and trailing slash. The server-side flow does not need a separate
JavaScript origin for the bundled React UI. See
[Google's web-server OAuth guide](https://developers.google.com/identity/protocols/oauth2/web-server).

The app additionally requires verified `@vitstudent.ac.in` or `@vit.ac.in` accounts
and a matching Workspace hosted-domain claim. Supporting another account domain
requires an intentional authentication-policy change and tests, not a `DOMAIN` edit.

Deploy `access/student_allowlist.xlsx`. Its directory is mounted read-only into the
app; container UID 1001 must be able to traverse it and read the workbook. Limit
host write access to authorized operators; do not use `chmod 777`. Missing or
invalid workbooks deny students.

Remove `*@vitstudent.ac.in` and list individual student emails if access should be
restricted. `GOOGLE_ADMIN_EMAILS` designates administrators, but they must also pass
the student workbook policy. Staff `@vit.ac.in` accounts remain participants.
Event-level Exclusive Access is a separate restriction, not a replacement policy.

Workbook edits are observed by the running policy monitor. Changing admin emails
or OAuth environment values requires app container recreation.

## 8. HTTPS certificates and renewal

### 8.1 Built-in Let's Encrypt, fresh deployment

For topology A, set the real domain, a monitored contact and
`LETSENCRYPT_STAGING=0`. Ensure DNS and external port-80 routing work first.

The stack creates a seven-day bootstrap certificate in `certbot-init`, starts
nginx, then asks certbot to obtain a trusted certificate through the shared HTTP
webroot. nginx reads:

```text
/etc/letsencrypt/live/cyberarena/fullchain.pem
/etc/letsencrypt/live/cyberarena/privkey.pem
```

Certbot checks renewals every 12 hours. nginx watches the certificate every 300
seconds and tests configuration before reloading. The localhost exception in
`conf/certbot/run.sh` does not apply to normal production names.

Compose startup success does not prove trusted issuance: nginx can serve the
bootstrap certificate while certbot retries. Do not use `curl -k` for production
acceptance.

```bash
docker compose logs --tail=100 certbot-init certbot nginx
curl -I https://arena.example.edu/
openssl s_client -connect arena.example.edu:443 -servername arena.example.edu \
  </dev/null 2>/dev/null | openssl x509 -noout -subject -issuer -dates -ext subjectAltName
```

For immediate reload after successful issuance:

```bash
docker compose exec -T nginx nginx -t
docker compose exec -T nginx nginx -s reload
```

Monitor served certificate name, chain and expiry independently. A contact address
or a running certbot container is not an expiry-alert system.

### 8.2 Staging, existing certificate volumes and domain changes

Prefer isolated preproduction names/volumes for staging issuance tests. Staging
certificates are deliberately untrusted. Merely changing `LETSENCRYPT_STAGING` back
to `0` does not replace an existing lineage: this script sees its renewal file and
enters the renewal loop. Likewise, changing `DOMAIN` does not automatically replace
an existing certbot-managed certificate's domain set.

For a deliberate staging-to-production replacement or name change, confirm
DNS/HTTP validation, back up certificate state, update `.env`, stop the renewal
sidecar to avoid concurrent certbot operations, and explicitly request replacement:

```bash
docker compose stop certbot
docker compose run --rm --no-deps --entrypoint certbot certbot certonly \
  --webroot -w /var/www/certbot \
  --cert-name cyberarena -d arena.example.edu \
  --server https://acme-v02.api.letsencrypt.org/directory \
  --force-renewal --agree-tos --non-interactive \
  --email it-operations@example.edu
```

This example is for an existing certbot-managed lineage, not a replacement for
bootstrap handling on a fresh self-signed installation. Only after issuance
succeeds, restart certbot and test/reload nginx. For a changed domain, recreate
nginx to render its template, change Google callbacks, and verify externally.
Avoid repeated forced issuance and CA rate limits. See
[Certbot's user guide](https://eff-certbot.readthedocs.io/en/stable/using.html)
for lineage and ACME-server management.

### 8.3 IT-supplied PEM certificate: override template

If IT owns certificate renewal, obtain a certificate covering `DOMAIN`, its full
chain and a matching unencrypted PEM private key. nginx here has no interactive
passphrase workflow. Store keys outside the repository/images under IT-controlled
permissions. Example host files:

```text
/srv/cyberarena-tls/fullchain.pem
/srv/cyberarena-tls/privkey.pem
```

Create a server-specific `docker-compose.it-tls.yml`:

```yaml
services:
  certbot-init:
    profiles: ["unused-acme"]
  certbot:
    profiles: ["unused-acme"]
  nginx:
    depends_on: !override
      blackbox:
        condition: service_started
    volumes: !override
      - ./conf/nginx/nginx.conf:/etc/nginx/nginx.conf:ro
      - ./conf/nginx/templates:/etc/nginx/templates:ro
      - ./conf/nginx/snippets:/etc/nginx/snippets:ro
      - ./conf/nginx/entrypoint/40-reload-on-cert-change.sh:/docker-entrypoint.d/40-reload-on-cert-change.sh:ro
      - ./conf/nginx/50x.html:/usr/share/nginx/html/50x.html:ro
      - /srv/cyberarena-tls:/etc/letsencrypt/live/cyberarena:ro
      - certbot_www:/var/www/certbot:ro
      - nginx_cache:/var/cache/nginx
```

Use a recent Compose plugin supporting `!override`. It replaces lists instead of
silently retaining base dependencies/mounts; see
[Compose merge rules](https://docs.docker.com/reference/compose-file/merge/).

```bash
export COMPOSE_FILE=docker-compose.yml:docker-compose.it-tls.yml
docker compose config --quiet
docker compose up -d --build --wait --wait-timeout 180
```

The separator shown is for Linux. Ensure automation/future shells use the same file
set, through a deployment wrapper or production `.env` `COMPOSE_FILE` entry. Do not
enable the `unused-acme` profile. When converting a running stack, stop its existing
certbot container first; do not rely on a profile change to stop a previous service.

Mount the directory so atomic file replacement reaches nginx. IT must replace the
certificate/key as a consistent pair, keep the required filenames, and test/reload
nginx after renewal. The watcher notices changes to `fullchain.pem`; a key-only
replacement does not trigger it. Independent expiry/reload alerts are still needed.

This is a deployment template, not an IT configuration already installed. It
removes nginx's bootstrap dependency as well as disabling ACME. Disabling only the
certbot service would leave the bootstrap dependency and volume behavior in place.

## 9. Challenge connectivity and isolation

### Website domain versus challenge address

The platform is HTTPS on its domain; a challenge may be plain HTTP or another
service on an allocated port, for example `http://203.0.113.10:30017/`.
Set `CHALLENGE_HOST` to the participant-reachable IP/name, without scheme or path.
Behind NAT, that may differ from the host's interface address.
`CHALLENGE_BIND_ADDRESS` must refer to an address available on the Docker host;
`0.0.0.0` is typical, not an unassigned public NAT IP.

Keep the **Docker engine hostname** in Admin > Docker config empty for the local
engine setup: the app then uses `DOCKER_HOST=tcp://docker-proxy:2375`. That admin
field configures an engine endpoint and also takes precedence when building
challenge links. It is not a general website-domain setting. Clear stale local,
private-container or remote-engine values after a migration as appropriate.

### HSTS and plain-HTTP challenges

Website nginx sends HSTS with `includeSubDomains`. Browsers can upgrade requests
on that name to HTTPS even on a challenge's nonstandard port, while the challenge
only speaks HTTP. Use a separate reachable IP or a hostname outside the relevant
HSTS scope. An institutional parent's policy can cover a sibling too; check with IT.

Do not weaken website HTTPS/cookies to make challenge ports work. If IT requires
TLS for every challenge, design an additional routing/certificate layer; current
direct-port publication does not provide it automatically.

### Instance limits and host firewall

Configure allowed images, the agreed port range, instance lifetime, per-user
limits, total concurrency and memory/CPU caps in Admin > Docker config. Base limits
on load tests and leave headroom for the platform. Load/build the approved challenge
images separately; they are not all installed by building the platform image.

Before starting participant instances on Linux:

```bash
cd /srv/cyberarena
sudo bash scripts/harden_challenge_network.sh --install
sudo systemctl status cyberarena-lab-firewall.service
docker network inspect cyberarena_challenges
sudo iptables -S DOCKER-USER
sudo iptables -S CYBERARENA-LABS
```

The script creates `cyberarena_challenges` on bridge `ca-labs0`, disables inter-container
communication, blocks new outbound traffic to host/other networks/internet and
permits replies to participant connections. It installs a boot unit. If an old
network has incompatible settings and attached containers, it refuses replacement;
stop instances in a planned window, then rerun.

Verify rules after Docker service restarts, firewall changes and host reboot. The
unit runs at boot; it does not guarantee reapplication after every later Docker
or firewall operation. Confirm enforcement under IT's actual firewall backend.

Keep challenge hardening enabled. `CHALLENGE_NO_NEW_PRIVILEGES` is global; changing
it affects all new instances. The Docker API proxy limits endpoints but does not
make untrusted containers equivalent to VMs. Use a dedicated host/segment without
unrelated institutional workloads. A separate remote challenge engine requires
further authenticated transport, proxy-policy, routing and image-management work.

## 10. First production startup

For a new topology A server, after `.env`, DNS, workbook readability, firewall
policy and certificate validation access are ready:

```bash
cd /srv/cyberarena
docker compose config --quiet
docker compose pull
docker compose build blackbox backup
docker compose up -d --wait --wait-timeout 180
docker compose ps -a
docker compose logs --tail=100 blackbox nginx certbot backup
```

For topology B, select the IT TLS override consistently. A slow first startup can
need a longer wait; inspect logs rather than repeatedly reinitializing the DB.

Expected state: DB, cache, app and backup healthy; nginx/proxy running. The one-shot
`backup-storage` and, in topology A, `certbot-init` should exit with code 0. Their
normal completion is not a service failure. Certbot running is not proof of issuance.

Do not launch the Vite development server in production. The platform Docker build
already compiles the UI. Do not expose a frontend development port.

Do not run `scripts/deploy.sh` unchanged on the new system. It embeds a test URL,
the `blackbox-aws` SSH alias, an `aws` Git remote and a specific remote path. Review
automation for the actual server, branch, project name and topology. Also inspect
inherited Compose overrides/Caddy files: two proxies cannot both bind public 80/443.

## 11. Acceptance checks before opening the event

### Production reminder: serve fonts locally

Before launch, replace the Google Fonts stylesheet links in `frontend/index.html`
and `templates/base.html` with locally hosted WOFF2 fonts. This is pending work;
the application currently still loads that external stylesheet. Local diagnostics
measured about 2.5 seconds waiting for it, with the homepage heading appearing in
3.46 seconds normally versus 0.23 seconds when external font requests were blocked.
These are local measurements, not production performance guarantees.

- Store the required Inter, Sora and JetBrains Mono files locally, retain their
  licenses, and include only the weights and character sets the site needs.
- Define local `@font-face` rules with `font-display: swap` so fallback text can
  appear while fonts load. Preserve the current typography and branding.
- Preload only the fonts needed immediately on the initial page; avoid preloading
  every family and weight.
- Use versioned font filenames and long-lived browser caching. Remove the Google
  Fonts stylesheet and preconnect links after replacing them in both renderers.
- Rebuild **both** `blackbox` and `nginx` so their frontend assets stay in sync.
  Verify the homepage, participant pages and admin console over HTTPS in both
  themes, including a cold browser cache. Confirm there are no font requests to
  `fonts.googleapis.com` or `fonts.gstatic.com`, no missing files, and no clipped
  text or unexpected layout shifts. Remeasure loading time after deployment.

### Server-local probes

```bash
curl --fail --show-error http://127.0.0.1:8000/health
docker compose exec -T nginx nginx -t
docker compose exec -T backup crontab -l
docker compose exec -T blackbox test -r /opt/blackbox/access/student_allowlist.xlsx
```

The app health JSON must report healthy DB and Redis. From a participant network,
check the external website without disabling TLS validation:

```bash
curl -I http://arena.example.edu/
curl --fail --show-error -I https://arena.example.edu/
```

**The current nginx `/health` is static.** Its HTTPS response proves nginx/TLS
reachability, not Flask/DB availability. Monitor the loopback app endpoint separately.
If IT needs an external dependency-health endpoint, explicitly proxy a dedicated
restricted endpoint to Flask instead of treating the static response as app health.

### Browser and participant validation

- Trusted TLS, correct hostname and HTTP-to-HTTPS redirect.
- Student login, eligible admin login, staff behavior and unauthorized-account denial.
- Correct callback, secure persistent sessions and logout.
- Workbook/Exclusive Access restrictions matching event policy.
- React assets/routes and Socket.IO live updates through any IT proxy/WAF.
- A participant can start, reach, stop and revert an approved instance through
  the real allocated network path.
- Isolation works and unrelated host/management ports are externally inaccessible.
- A disposable participant solve/hint flow works. Admin solves are unscored and do
  not prove participant scoring; use preproduction or identified test content/accounts.
- A representative permitted upload succeeds across every proxy. nginx currently
  permits `10241M`; `.env` does not automatically change its literal limit or IT's
  WAF/load-balancer limits, timeouts and temporary-disk capacity.
- Reboot brings services and the challenge firewall back correctly.

Do not announce availability until the selected topology passes these checks.

## 12. Backups, migration and recovery

### Verify backup jobs, not only scheduler health

Both automatic schedules default to disabled: the admin application's schedule
and the separate Docker service. Leave `HOURLY_BACKUPS_ENABLED=false` for manual
backups only unless you explicitly configure an application schedule in Settings.
To opt into the independent full hourly/startup backups, set
`HOURLY_BACKUPS_ENABLED=true` and recreate the app and backup service:

```bash
docker compose up -d --build --wait blackbox nginx backup
```

The independent service does not follow the admin application schedule. Its
enabled state is shown separately in the admin help text. To stop it, set the
environment flag back to `false` and recreate the services. Existing backups are
preserved. With this flag false, a healthy backup container means intentionally
idle; it does not certify backup freshness.

The dedicated backup image installs cron/Redis tools during build. Runtime needs
no package download. Its root-readable environment snapshot supplies credentials
to cron when hourly automation is enabled. In that mode the health check checks
successful backup freshness, not just the scheduler process. See
[event reliability](event-reliability.md).

```bash
docker compose exec -T backup /bin/bash /usr/local/bin/backup.sh
docker compose exec -T backup tail -n 50 /var/backups/cyberarena/backup.log
docker compose exec -T backup tail -n 50 /var/backups/cyberarena/cron.log
```

The volume holds SQL dumps, metadata, Redis snapshots and uploads archives when
uploads change. Defaults retain 48 hourly database sets and six uploads archives.
These are counts, not guaranteed recovery windows. Frequent upload changes can
make older SQL backups outlive their needed upload archive; validate complete
recovery sets under the selected retention policy.

A local named volume is not offsite protection. Copy complete sets to separate
storage/account infrastructure with encryption, restricted access and age/failure
alerts. Hourly jobs do not automatically preserve:

- `.env` or persistent secrets.
- The student workbook and its history.
- Exact deployed source revision, overrides and IT configuration.
- ACME/certificate volume state or IT-managed PEM files.
- Challenge image artifacts/build inputs, registry access or running instances.

Preserve those separately. Backups contain sensitive event/student data and flags;
apply IT's access, encryption, retention and disposal requirements.

### Migration from Windows or another server

Decide whether this is a fresh event or a migration retaining users/solves/files.
For retained data, schedule a final write pause, prevent new instance starts,
take a complete backup and record the deployment revision. Transfer backup sets,
workbook, required secrets and approved image artifacts securely. Preserve
`FLAG_HMAC_SECRET`. Do not copy a live MariaDB data directory between hosts; use a
logical backup or database-supported consistent snapshot.

Rehearse restoration on an isolated hostname/server with separate OAuth credentials
and project volumes, without live traffic. Use compatible code/database versions
and verify artifact integrity. The existing restore script's usage is:

```text
docker compose exec backup /bin/bash /usr/local/bin/restore.sh backup_hourly_YYYYMMDD_HHMMSS
```

This overwrites state and prompts for confirmation. It is a recovery operation,
not a startup command. Stop application writes and automated backups in the planned
window, preserve current state, and follow the rehearsal-approved sequence.
Restoring SQL does not reset MariaDB's initialized users/passwords.

**Restore workflow:** the normal backup service mounts uploads read-only. Use the
maintenance-only `backup-restore` service after stopping application writes and
automatic backups. It validates the SQL archive and required uploads archive
before replacing data; failures are reported explicitly. See
[event reliability and restore rehearsal](event-reliability.md#restore-rehearsal).
Redis is cleared during this maintenance restore, invalidating old login sessions
and caches. Old Redis snapshots are not reinstated. Users must sign in again.

Old container IDs/instances do not migrate with SQL. Reconcile database instance
records with the destination engine, restore approved images and recreate instances
through the app. Verify logins, files, scoring, challenge addresses and backups
before returning traffic.

## 13. Monitoring and updates

| Signal | Required visibility |
| --- | --- |
| External website | DNS, trusted TLS and response from an actual app page |
| App dependencies | Loopback `:8000/health`, DB and Redis |
| Certificates | Name, chain, expiry and successful renewal/reload |
| Backups | Last SQL job, necessary upload archive and offsite-copy age |
| Resources | RAM, CPU, swap, disk/inodes, Docker storage and instance count |
| Services | Restarts, unhealthy containers, app and cron errors |
| Isolation | Rules after reboot/Docker/firewall changes |
| User path | Periodic login, live updates and approved challenge availability |

Configure container log rotation. For example, an IT-reviewed override can apply
this to **each** long-running service:

```yaml
services:
  blackbox:
    logging:
      driver: json-file
      options:
        max-size: "20m"
        max-file: "5"
```

This example affects only `blackbox`; repeat for nginx, DB, cache, backup, certbot
and Docker proxy as appropriate. Recreate affected containers. Files in application
log volumes and certbot's own logs need separate retention review. Preserve the
OAuth callback access-log policy; avoid collecting codes, credentials or personal
information unnecessarily.

Before updates: verify backups, record revision/image identities, test in
preproduction and schedule a rollback window. Pull/build images deliberately;
mutable tags do not guarantee reproducibility. Consider digest pinning with an
update process. Avoid a DB-image upgrade during an emergency app rollback.

```bash
# Reviewed application update, after backup:
docker compose up -d --build --wait --wait-timeout 300 blackbox nginx backup

# Backup script/image changes:
docker compose up -d --build --wait --wait-timeout 180 backup

# Application environment changes:
docker compose up -d --force-recreate --wait --wait-timeout 180 blackbox
```

Use the same override/project settings throughout. Rotate DB credentials in the
actual account and recreate both app and backup with synchronized settings.
`docker compose restart` does not apply changed environment values. Mounted nginx
configuration needs test/reload; changed template environment needs recreation.

Schema helpers run at startup. Image rollback does not undo schema/data changes;
rehearse compatibility and recovery. Do not use `docker compose down -v`, volume
pruning or indiscriminate cleanup as maintenance: they can destroy event data.
Coordinate OS/Docker patches and verify services/firewall after reboots.

## 14. Troubleshooting

| Symptom | Checks/actions |
| --- | --- |
| Domain unavailable | A/AAAA, NAT, 443 binding, source permissions, proxy Host/SNI |
| Bootstrap/wrong certificate | Inspect served chain and certbot logs; startup is not issuance |
| ACME failure | Public DNS, external port 80/webroot, AAAA, CAA and IT interception |
| Requests for localhost certificate | Wrong `.env`/exported domain; set real name and recreate affected services |
| Old certificate after domain change | Explicitly replace/update existing lineage and recreate nginx |
| Redirect loop | HTTP origin uses redirect-only listener or forwarded scheme is wrong |
| Google callback mismatch | Exact registered HTTPS URI, `.env`, then app recreation |
| Login button unavailable | Client ID/secret/URI and a non-placeholder secret of at least 32 characters |
| Student/admin denied | Workspace identity, readable workbook, admin eligibility and event access policy |
| nginx health passes but app fails | Static nginx health; check app loopback health/logs |
| Challenge links show old/private host | Stale Docker engine hostname or `CHALLENGE_HOST` |
| HTTP challenge gets TLS errors | HSTS scope and separate challenge endpoint |
| Challenge unreachable | Allocated port/protocol, bind, NAT and participant-network policy |
| Backup healthy but stale | Scheduler is not job success; cron log, SQL credentials, disk and transfers |
| DB rejects new password | `.env` did not update an initialized database account |
| Apparent empty DB after moving | Project name, volume identities and effective DB name before initializing |
| Upload 413/timeout | Flask/nginx/WAF limits, timeouts and temporary disk |
| Public port conflict | Effective Compose files, existing host proxies and stale overrides |

## 15. Handover record

Record actual addresses, selected topology, DNS/certificate owners, deploy
revision/image identities, project name, volume inventory, port range/resource
limits, OAuth owner, secret-store references, offsite destination and restore
rehearsal results. Record references to secrets, never their values.

Name owners/escalation paths for availability, certificates, host/Docker, DNS and
student access. Record measured capacity and remaining limitations. Keep the
runbook aligned with deployed topology, proxy trust, authentication and recovery
behavior.
