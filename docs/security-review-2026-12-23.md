# Security review — 23 December 2026

## Scope and limits

Reviewed application authorization, HTTP and socket audiences, input/upload limits,
admin rendering, container lifecycle/isolation, proxy configuration, credentials,
dependencies, backup retention and restore. Used behavioral tests, browser tests,
Bandit, pip-audit, npm audit, real Docker firewall probes and an isolated real
MariaDB/uploads/Redis restore rehearsal. Intentionally vulnerable challenge
applications remain lab content; their isolation is the relevant platform boundary.

This records the issues found, not a guarantee that every possible vulnerability
has been discovered. Live Google sign-in, production campus load and production-host
firewall persistence need deployment-specific acceptance checks.

Docker Scout was rejected by automatic approval review because it could transmit
image-derived data externally. The user chose to keep the review local. No image
was uploaded. OS/base-image advisory coverage is therefore incomplete; Python and
frontend package audits do not replace an OS image scan.

## Fixed in this change

| Issue | Impact before the change | Fix and evidence |
|---|---|---|
| Expensive pre-authentication form scanning | An anonymous form could consume disproportionate CPU | Removed the regex scan; bounded declared bodies, URL-encoded/JSON bodies, multipart text and part counts. Nginx caps ordinary requests and streams large authenticated upload routes instead of buffering multi-gigabyte anonymous bodies. Request regressions cover 413 responses. |
| Socket broadcasts to signed-out clients | Announcements and challenge metadata could cross the HTTP authorization boundary | Authenticated rooms, metadata-free challenge refresh messages and published/enabled checks on solve events. Anonymous socket regression. |
| Socket audience surviving logout/session/account changes | An already connected socket could continue receiving events | Logout disconnects sockets; broadcasts recheck Redis session registrations, active Google identity and Exclusive Access. Regressions cover expired sessions, deactivation, access changes and logout. Workbook revocation retains the existing monitor. |
| Unbounded container and routine backup logs | Lab traffic or failure loops could exhaust disk | Capped Compose/challenge logs, reduced routine proxy logging, rate-limited cache warnings and bounded backup text logs. Does not impose filesystem quotas. |
| Database example credentials | Local deployment used example values | Verified the project's database volume did not exist, generated strong local database/root passwords and synchronized the URL. Session/flag secrets preserved; unrelated volumes untouched. Compose/scripts require explicit credentials. |
| Startup/reconciliation races | A legitimate start could be retired or a cancelled start confirmed | Short serialized reservations, startup grace, name matching, final state checks and regression coverage. |
| Reporting removal success after Docker failure | Running containers could outlive records and released capacity | Retryable stopping state and central retirement shared by participant/admin/expiry cleanup; failed-removal regression. |
| Port conflicts and malformed settings | Starts could fail despite available capacity; invalid limits could persist | Reservation-aware port retry, atomic settings validation, finite values and port-range checks. |
| Migration overwriting an intended lifetime | A two-hour setting could become fifteen minutes on startup | Removed the value-based rewrite; status index added idempotently. |
| Backup scheduler health mistaken for backup success | Cron could be healthy while no recovery points existed | Fresh-success health check, startup backup after app/DB readiness, failed-archive handling and disk preflight. A real startup race was found and corrected. |
| SQL backups outliving their uploads | A retained SQL dump could lose its required archive | Explicit archive references, dependency-aware retention/manual deletion, and a shared nonblocking backup/deletion lock, with regressions. |
| Restore silently skipping uploads | SQL could restore while file recovery remained incomplete | Dedicated maintenance service with writable uploads, archive/SQL preflight and explicit failures. Real isolated restore rehearsal passed. |
| Manual SQL export value escaping | Backslashes/quotes/binary values could corrupt a dump or affect restored SQL | Database-driver escaping; quoted schema identifiers and serialization regression. |
| Unsafe recovery archive layouts | Traversal/links or nested historical layouts could damage or misplace files | Validate before deletion; reject links/special files/traversal; support both historical uploads/ and content-only archives. |
| Reinstating stale Redis sessions on restore | Old session registrations could be revived or disagree with restored SQL | Maintenance restore clears Redis and requires users to sign in again; isolated rehearsal verifies invalidation. |
| Stale proxy DNS after app recreation | Nginx could keep an obsolete app address | Dynamic Docker DNS resolution and a compatible pinned Nginx version. |
| Shared-IP sign-in throttling | Campus participants could block one another at the proxy | Increased proxy login rate/burst while retaining flood protection. Actual campus capacity remains a rehearsal item. |
| Outdated framework/server/socket/frontend dependencies | Known advisory exposure | Coordinated compatible Python upgrades, cache backend compatibility, explicit packaging dependency, clean image build, npm compatible fixes. |
| Sensitive build-context contents | Local access workbooks and artifacts could enter runtime image layers | Excluded access/, artifacts/ and environment variants; Compose still mounts the workbook directory read-only. |
| Shared challenge-network mismatch | Firewall rules targeted a bridge different from the existing shared network | User-approved dedicated cyberarena_challenges / ca-labs0 / CYBERARENA-LABS, updated boot service/tests/docs, and real functional isolation probes. Existing shared network unchanged. |

## Remaining findings and deployment conditions

Severity below describes the relevant deployment impact, not merely scanner labels.

### R1 — High availability risk: challenge filesystem growth has no quota

CPU, memory, PIDs and logs are bounded, but a participant can still write large
amounts into their container's writable layer. Images, build cache and uploads
also share host disk capacity. Docker log rotation and backup preflight do not
solve this. Use a storage driver/filesystem with supported per-container quotas,
separate storage budgets, alerts and a measured cleanup policy. Check actual image
compatibility before making container roots read-only.

### R2 — High trust boundary: the app's permitted Docker API is powerful

The socket proxy blocks several endpoint families, but allows container creation,
exec, image management and builds. It does not validate every Docker request body.
An attacker controlling the application process could use the allowed API in ways
the normal launch code does not, potentially reaching the engine host. Admin build
access also belongs to trusted operators. A separate challenge engine and a
purpose-specific launch broker would reduce this boundary; endpoint filtering
alone is not a complete sandbox.

### R3 — High deployment condition: Desktop VM firewall rules are not permanent

Current rules were applied and verified functionally. Docker Desktop VM resets
can discard host firewall state while the network itself persists. Reapply and
verify before opening labs after Desktop restarts. On Linux, install the updated
cyberarena-lab-firewall.service; it follows Docker starts/restarts. Firewall reloads
and the production host's actual backend still need verification. Network-option
validation alone does not prove that host iptables rules are installed.

### R4 — Medium: wildcard socket origins remain

services/websocket.py still permits all origins for deployment compatibility.
Audience authorization now applies, including session expiry, but a hostile page
on an origin for which the browser sends the site's cookies could connect as that
user. Same-site challenge subdomains deserve particular care. Configure and test
an explicit origin allowlist for the actual proxy topology before public use.
Prefer a different site for intentionally vulnerable browser labs.

### R5 — Medium defense-in-depth gap: permissive CSP

security_utils.py permits unsafe-inline and unsafe-eval and several external
origins. Current reviewed message rendering uses text insertion, but CSP would
provide limited containment for a future injection bug. Move inline code to
versioned assets/nonces and remove eval/unused origins through a separately tested
policy migration. External fonts and libraries also create availability/privacy
dependencies.

### R6 — Medium production condition: this local instance uses development mode

The ignored local environment deliberately remains FLASK_ENV=development and uses
localhost/self-signed TLS. Database credentials were hardened; production-mode
cookies and trusted public certificates were not silently substituted for this
local OAuth setup. Production requires explicit production configuration, correct
HTTPS OAuth URLs, certificate issuance/renewal and trusted-proxy acceptance tests.
Do not expose development settings as a public event deployment.

### R7 — Medium recovery risk: legacy web restore remains a separate workflow

The admin web SQL restore clears/replays data using a line-oriented parser and can
continue after statement errors. It is admin-only and CSRF protected, but should
not be treated as an atomic full SQL/uploads recovery operation. Use the validated
maintenance workflow for full restores. Disabling or replacing the legacy UI/API
is a follow-up product decision, especially for multiline SQL and partial failures.

### R8 — Medium recovery risk: snapshots are not one atomic database/files instant

The sidecar uses a transactional SQL dump, then archives uploads. Concurrent file
changes can make the two represent different instants; metadata-based upload
fingerprints are change detectors, not content-integrity guarantees. App-made SQL
exports also do not establish one consistent read across every table. Pause writes
for strict recovery points, consider storage snapshots and verify restored sets.

### R9 — Medium operational risk: offsite and secret recovery are operator-managed

Local backup files have restrictive permissions, but no offsite destination,
offsite encryption policy, external freshness alert or secret/workbook recovery
store is configured by this change. Loss of the host can lose both service and
backups. Preserve complete sets, secrets, workbook history and image/build inputs
separately. A Docker unhealthy state is not an operator notification by itself.

### R10 — Low/medium disclosure: some API errors still include exception details

Several authenticated container/admin error paths return str(error). The app's
loopback health endpoint can also include backend error text; Nginx's public
health response hides that endpoint. Unexpected errors may reveal internal paths,
service names or SQL diagnostics. Replace client-facing details with stable errors
and private correlation IDs, retaining useful server-side diagnostics.

### R11 — Low: temporary Docker client TLS key files are not explicitly cleaned up

The remote-engine TLS helper uses private NamedTemporaryFile files with
delete=False. They remain until container filesystem cleanup. Restrictive file
permissions limit access, but client-reset/teardown cleanup and read-only secret
mounts would reduce remnants.

### R12 — Low current reachability: unresolved Pillow advisory

pip-audit reports Pillow 13.0.0 / CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9), with no
fixed version in the audit result. It affects ImageMath integer divide/modulo.
The sanitizer permits PNG/JPEG/WebP and uses pixel decode, resize and re-encode;
it does not call ImageMath or accept TIFF. No reachable path for this advisory was
identified in this checkout. Keep the finding visible and update when a fix exists;
do not describe the dependency audit as clean.

### R13 — Low design limitation: waiting is not FIFO

Randomized retries and per-user limits reduce bursts, but do not guarantee fairness.
Many clients can compete for newly freed slots. Real campus/load rehearsal and
monitoring remain necessary. The 300/minute proxy login limit is not a measured
guarantee for hundreds of simultaneous users behind one public IP.

## Static-analysis disposition

The final Bandit source scan reports 20 findings, with no high-severity findings.
Every scanner result is retained in artifacts/static-security-audit.json. They
group as follows; a scanner warning is not automatically a confirmed vulnerability.

| Rule | Count | Disposition |
|---|---:|---|
| B104 | 7 | Server/challenge bind defaults are deployment choices; the two audit-log addresses and two request-IP fallbacks are strings, not listening sockets. App port is loopback-published in Compose. See R6 and exposure checks. |
| B608 | 4 | SQL uses dynamic table identifiers from SHOW TABLES. Export identifiers are quoted and values now use driver escaping. Legacy web restore is still a recovery concern (R7); schema-derived identifiers there require a privileged schema-changing actor. |
| B110 | 5 | Best-effort cleanup, notification and Redis/flag-file helper catches. Main lifecycle removal failures now remain retryable. Remaining diagnostics/recovery/key-remnant concerns are covered by R7–R11. |
| B311 | 1 | random.choice selects a host port; it is not used to generate a credential. Reservation and conflict retry provide allocation correctness. |
| B404/B607/B603 | 3 | Version inventory invokes a fixed docker --version argument list without a shell or user-controlled command. Partial executable lookup depends on the trusted runtime PATH. |

## Evidence

- artifacts/security-linux-tests.log — full Linux backend suite, including shell tests.
- artifacts/security-upgrade-tests.log — Windows backend suite; two Linux shell tests
  are skipped there and exercised by the Linux run.
- artifacts/browser-*-security.log and artifacts/browser-capacity.log — browser suites.
- artifacts/firewall-functional-tests.log — real-engine network isolation checks.
- artifacts/restore-rehearsal.log — isolated real MariaDB/uploads/Redis recovery.
- artifacts/dependency-audit.json — remaining Pillow advisory; build-tool pip upgraded.
- artifacts/frontend-audit-final.json — npm audit after compatible updates.
- artifacts/security-stack-start.log — local rebuild and service health checks.

No database volume was deleted. Credential rotation affected only this local
project's database passwords and their URL reference; session/flag secrets were
preserved. Disposable verification databases, volumes and containers are cleaned
up by their test helpers.

## Verification totals

- Linux backend: **248 tests passed, zero skipped**.
- Windows backend: **248 tests run successfully**, with the two Linux shell tests
  skipped on Windows and covered by the Linux run.
- Frontend ESLint and production Vite build passed. Final npm audit: **0 findings**.
- Python audit: the single Pillow advisory described in R12 remains.
- Existing CI full-stack checks, additional live-stack/container checks, real
  firewall probes and isolated recovery rehearsal passed.

Some backend fixtures intentionally simulate unavailable Docker/Redis/database
services and log errors during successful negative tests. Deprecation and fixture
resource warnings remain; they are not failed assertions. All six supported browser suites passed their final rerun: browser_ui_current,
browser_hold_stop, browser_capacity_wait, browser_ui, browser_arena and
browser_competition. Outcomes are recorded in artifacts/*-final.log.
The final legacy Stop initialization fix was included in the last Linux backend
run and deployed app image. The local stack remains running; disposable preview
servers and verification resources are stopped/removed.
