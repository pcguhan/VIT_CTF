## Circular icons and dots restored, 24 December 2026

User clarified sharp borders apply to panels/cards only. Restored circular Web
and Local icon frames, topic dots (filled when selected), hub dot and SVG connector
sockets. Panel/card corners stay square; arrow-only controls remain.
This supersedes the square-station/socket choice below.
Build/lint and desktop-dark/mobile-light checks passed, including circular icon
frames, the topic dot changing fill on selection, square panel corners and no
overflow.

## Sharp tree borders, 24 December 2026

User requested square, sharp borders. Removed corner radii from the Labs map,
environment/topic cards, station frames, selected badge and results panel. SVG
connector sockets now use squares to match. Left-aligned unpaired topics remain.
User also removed Selected/Explore topic action text; only the arrow remains,
pointing upward for the selected topic. Button names and pressed state stay
available to assistive technology.
Build/lint and desktop-dark/mobile-light browser smoke passed: square corners,
arrow-only labels, topic selection, square connector sockets and no overflow or
JavaScript errors. Screenshots: artifacts/ui/tree-sharp-arrows-*.png.

## Left-aligned unpaired topics, 24 December 2026

User corrected the centred odd-topic layout: topics should occupy the left side
or both sides, never a middle column. The final unpaired desktop topic now occupies
column 1 at the same width and alignment as the other left-hand topics. Mobile
retains its full-width list. This supersedes the centred-fifth-topic choice below.
Updated artifacts/verify_tree_symmetry.py to check the left-column alignment.
Build and five desktop/mobile browser checks passed. App/nginx rebuilt and healthy;
HTTPS health and the new JS/CSS assets return 200.

## Symmetrical Labs tree, 24 December 2026

User requested an aesthetic tree with mirrored sides. LabMapConnections.jsx now
connects both environment cards at their centres, uses the desktop centre gutter
for subsequent topic forks, and centres the result-panel socket. Selected topic
routes use matching left/right perimeter rails; Local exits its bottom centre.
Mobile uses an outside topic rail to avoid crossing cards. LabMetroMap.css aligns
environment/topic column gaps, centres an odd final desktop topic, rounds map and
station panels, and replaces the asymmetric selected-topic edge with a top accent.
Challenges.css also removes the result panel's left-only inset accent. Existing
catalog grouping, flat leaf grids and solve-state icons remain intact.
Frontend lint/build and diff whitespace checks passed. Disposable browser smoke
passed at 1440 dark/light, 768 dark, 390 light and 320 dark, checking mirrored
environment geometry, a centred fifth topic, left/right topic and Local selection,
and no overflow or JavaScript errors. Script: artifacts/verify_tree_symmetry.py;
screenshots: artifacts/ui/tree-balanced-*.png. Rebuilt app/nginx together; healthy.
Pre-existing uncommitted changes were preserved.

## Keep status-dependent card icons, 23 December 2026

User briefly requested removing solve-state dots, then clarified to keep them
once confirmed they change with status. Final behavior retains Check for Solved
and the hollow circle for Unsolved, together with their filled/outlined badges.
The removal was reverted and app/nginx rebuilt. No other UI changes requested.

## Flat topic contents and card solve styling, 23 December 2026

User reversed the inner-card connector preference: Authentication and other topic
panels now use a plain card grid, with no tree/fork between their leaf cards.
Parent environment/topic metro navigation and the outer panel connector remain.
Removed Two environments. Your next route., All lines and the dot beside Lab
directory; retained a labelled accessible map region without an extra heading.
ChallengeCard metadata now orders status then points on the left, with the solve
count aligned right. Solved uses a filled check badge, stronger border/inset accent
and a subtle theme-based tint; Unsolved uses an outlined badge and hollow marker.
No new palette or changed instance control styles. Cards still show author names,
and at most two appear per row. Removed unused inner-connector CSS/reset props.
Verification deliberately limited per user's prior request: lint/build and one
quick desktop-dark/mobile-light smoke check passed for removed labels/inner
branches, metadata ordering/alignment, distinct statuses and no overflow. Rebuilt
blackbox/nginx together, both healthy. Artifacts: artifacts/lab-card-polish-*.

## Metro map refinement and disabled-lab visibility, 23 December 2026

User requested removing Explore the network, environment descriptions/captions,
Web-line helper heading and sort control. Removed them and their unused CSS.
Connected the selected lab panel to the first two card tops using a responsive
fork; on one-column mobile it connects to the first card. Unsolved only now
filters only visible leaf cards and never opens leaves or alters parent/topic
counts. Search can still open its matching leaves. Natural series order remains.
User clarified replacing Live instance/Files metadata with Solved or Unsolved;
ChallengeCard now shows that status beside points/solves, and the duplicate solved
footer badge is removed. Existing author/Stop controls remain. Updated the browser
competition selector to use the new solve-state span and removed its sort step.
The map is generated from catalog categories and name prefixes, not hardcoded to
12 or any fixed number of labs. Friendly aliases normalize names such as Auth.
Investigated why disabled labs were shown: catalog_challenges_for previously
explicitly included disabled rows for admins, and the enable toggle emitted no
refresh event. Catalog now requires visible AND enabled for every account; admin
management/preview remains available. Toggle now emits the existing generic
challenge_update refresh signal after committing and invalidating caches.
Verification kept limited per user: frontend lint/build, two targeted backend
checks for disabled visibility/re-enable/event delivery, and one desktop-dark /
mobile-light smoke covering leaf-only filtering, statuses, connectors and no
root overflow. All passed. Rebuilt app/nginx together; healthy. No real labs were
disabled by tests. Logs/screenshots: artifacts/lab-map-refine-* and
artifacts/ui/lab-map-refined-*.

## Trial Labs metro map, 23 December 2026

User requested a trial /labs navigation redesign with at most two lab cards per
row, Web -> topic -> numbered labs, and a flat Local list. After considering
alternatives, the user explicitly chose Metro-style branch map. New
components/LabMetroMap.jsx/.css render a directory hub, Web/Local lines, clickable
Web topic stations and an expanded two-column card panel (one column on mobile).
Selecting Local directly displays all Local labs. Topics are derived for this
trial from numbered lab-name stems in src/lib/labTree.js, with aliases such as
Auth -> Authentication. Numeric suffixes sort naturally (1, 2, 10); Local names
are preserved. Unnumbered Web labs remain accessible under Other Web labs.
Actual published catalog at review: Path Traversal 1-4 and IDOR 1, all Web; no
Local labs. No sample labs, schema changes or stored-name changes were made.
Search covers names/descriptions/authors; search and unsolved filtering can show
results across lines before selection. Existing points/solve sorts, progress,
author bylines, per-card Stop and bulk Stop controls remain. The old suggested-lab
aside/category pills/placeholder tile were replaced by the map. Updated active
browser-suite selectors to open their appropriate Web topic before finding cards.
User explicitly requested no extensive testing at this stage. Lint and production
build passed; three small grouping tests passed before that instruction, followed
by only a quick desktop-dark/mobile-light smoke check with disposable mocked
catalog data. Checked numeric ordering, expanding a topic, Local flat list, at
most two cards, no root overflow or page errors. Full backend/browser regression
suites deliberately not run. Deployed blackbox and nginx together; healthy.
Artifacts: artifacts/lab-map-*, artifacts/ui/lab-map-trial-*.

## Hourly backups disabled by default, 23 December 2026

User reported hourly backups despite the admin schedule showing Disabled and
explicitly requested disabling them by default. Cause: backup sidecar entrypoint
unconditionally ran a startup backup and installed hourly cron, independently of
Settings.backup_frequency (confirmed disabled). Added HOURLY_BACKUPS_ENABLED=false
default to both app/backup Compose environments, config.py and .env.example;
explicitly set it false in local ignored .env and recreated app/nginx/backup.
Disabled entrypoint removes the crontab and stays idle with no startup backup.
Scheduled wrapper also guards against disabled execution; backup.sh remains
available for explicit manual use. Health checks skip freshness only while the
service is disabled. Enabled mode retains successful-backup freshness checks.
Opt-in requires literal true and invalid values fail instead of enabling cron.
Admin Backups now labels the app's setting Application schedule, and Backups plus
Settings show an independent-service notice only if the deployment flag is true.
Updated production runbook, documentation.md and event-reliability.md to explain
both controls, defaults, manual backups and disabled-health semantics.
Verification: 50 targeted backend tests passed on Windows with four shell skips;
all four new tests passed in an isolated Linux container, including real shell
execution with command shims proving no default cron installation/startup dump.
Live backup flag false, no crontab, healthy; application schedule stays disabled.
An isolated no-network/no-production-volume opt-in container installed the hourly
job as expected and was removed with its anonymous test volume afterward. Existing
backups/data volumes were not removed. Logs: artifacts/backup-default-*.

## Homepage left extension and lab-card authors, 23 December 2026

User clarified that the homepage headline/buttons block should extend left.
Landing.css offsets only landing-intro by half the page gutter above 768px:
about 11.5px at 768px and 21.6px at 1440px. Mobile, masthead, markers and footer
remain positioned as before. Browser checks passed 320/390/768/1440px in both
themes, with actions visible and no overflow. User then explicitly approved
adding author names to /labs challenge cards. ChallengeCard.jsx displays a muted
By <author> line below description and above points/solves, using the existing
author API field. Trim whitespace; omit blank values; wrap long names. The legacy
challenge_card.html shows the same author when present. No migration or invented
author names. Admin already edits this through the challenge form's Author field.
Frontend lint/build and two backend participant/fallback tests passed. Browser
checks passed authored/blank/100-character author fixtures at 320/768/1440px in
both themes. Rebuilt app and nginx together; healthy. User asked why VDP section 8
has a heavier vertical rail: explained it is the intentional Safe harbour accent;
no VDP style change requested or made in this turn. Logs/screenshots are
artifacts/home-intro-left-* and artifacts/lab-author-*.

## VDP visual redesign and wordmark-only branding, 23 December 2026

User requested a substantially better /vdp design and the new cyberarena wordmark
without the VIT logo on that page. templates/vdp.html now has a large wordmark-led
intro, desktop report-contact panel, mobile reporting shortcut, 3/14/90 response
summary, sticky desktop section navigation and horizontal mobile navigation,
numbered reading sections and highlighted reporting/safe-harbour sections.
static/css/vdp.css scopes the responsive styling and retains the Labs backgrounds
and both themes. Native anchors work without added JavaScript. Shared brand.html
supports brand_show_mark/brand_show_tag; vdp disables the seal for header and hero.
Other pages retain the existing full brand. Preserved the user's current policy
edits: Where to report heading, vulnerable lab containers wording and removal of
the PGP sentence. Updated stale VDP test expectations accordingly; did not restore
retired wording. 16 backend UI/VDP tests passed; final three VDP checks passed.
Browser checks passed at 320/390/768/1440px in both themes: public access, branding,
section order, working anchors and no root overflow. Final mobile shortcut tested.
Rebuilt blackbox and nginx together. Screenshots/logs: artifacts/ui/vdp-redesign-*,
artifacts/ui/vdp-polished-* and artifacts/vdp-redesign-*.

## Translucent VDP link and wider Labs Stop, 23 December 2026

Landing.css gives atlas-vdp-link a bordered, 60%-surface translucent box with
hover/focus styling while keeping it right-aligned. ChallengeCard.css expands
only the catalog Stop control to Open lab width + 4rem (another 2rem wider than
the prior fix); height, colors and detail-page controls stay unchanged. Browser
checks confirm full hold text with about 41px clearance per side at
1440/768/390/320px in both themes. Frontend build passed; rebuilt blackbox and
nginx together and both became healthy. The user asked for a font-loading
proposal, not its implementation: recommend local WOFF2, only used weights,
font-display swap and selective preloading/caching. External fonts remain in
place until that change is requested. Logs: artifacts/stop-width-comfort-check.log,
artifacts/vdp-box-browser.log and artifacts/vdp-box-stop-width-build.log.

## HTTPS homepage asset mismatch repaired, 23 December 2026

The user reported very slow homepage loading. HTTPS HTML/API were fast (about
59ms/14ms), and container CPU/memory were low. Real HTTPS browser checks exposed
404s for the current hashed JS/CSS: the app had been rebuilt while nginx still
contained an older public-assets build. Rebuilt blackbox and nginx together;
current JS/CSS now return 200 with correct MIME types. Cold HTTPS browser renders
successfully with no HTTP errors. Updated routine deployment commands in this
file, README.md and documentation.md to rebuild both services. CI stack checks
now fetch every bundle referenced by the homepage, rather than trusting HTML 200.
Shell syntax and git diff whitespace checks passed. No data volumes removed.
Measured remaining delay: external Google Fonts stylesheet takes about 2.53s;
heading appears at 3.46s normally versus 0.23s with external font requests blocked
in the diagnostic browser only. Fonts have NOT been removed or self-hosted by
this diagnostic. Logo/favicon already local. Direct http://localhost:8000 also
showed ~2s connection delay while HTTPS localhost was fast; prefer HTTPS through
nginx or use 127.0.0.1 for direct loopback diagnostics. Logs are
artifacts/homepage-load-diagnosis.log, homepage-load-repaired.log and
homepage-assets-repair.log. Future verification must use HTTPS through nginx,
not just Flask's internal health/asset endpoints.

## Public vulnerability disclosure policy, 23 December 2026

Added anonymous GET /vdp in app.py, rendered by templates/vdp.html with
static/css/vdp.css and the existing Labs background/theme. It deliberately uses
server rendering and a normal homepage anchor so it works signed out and without
React. The link is right-aligned in Landing.jsx's atlas-dock next to the Web/Local
lab environment footer; the fallback index template also links to it. Vite proxies
/vdp and /static to Flask for development. Sections follow the user's specified
order; contact hodcc.byb@vit.ac.in, PGP on request, 3-business-day acknowledgement,
14-day status update, 90-day coordinated disclosure, safe harbour and no monetary
bounty. Last updated 23 December 2026. No key/fingerprint invented.
User deferred the exact production domain. Before deployment, set DOMAIN in .env;
Compose now forwards it to Flask's PUBLIC_DOMAIN config so Scope displays it.
Localhost/unset values display only CyberArena production website. Reminders are
in .env.example and docs/production-deployment.md. Verify public /vdp after changing
DOMAIN and recreating the app. Tests: 16 UI/VDP backend tests, frontend lint/build,
and browser checks at 320/768/1440px in both themes passed, including guest access,
section order, mailto, right alignment, matching Labs background and no overflow.
Local app rebuilt with existing volumes preserved. Artifacts: artifacts/vdp-*.

## Local VIT branding, 23 December 2026

User requested the supplied ca-brand wordmark design and confirmed replacement
everywhere, including landing/login/Guide, with a favicon cropped to the central
VIT lettering and emblem. Downloaded the exact supplied 210x210 WEBP once to
frontend/public/vit-logo.webp and static/img/vit-logo.webp. No runtime request to
vit.ac.in is made. BrandLogo.jsx uses React Router and import.meta.env.BASE_URL
for the /arena-assets/ deployment path; base.html includes partials/brand.html.
Brand CSS copies use the actual data-mode dark selector and preserve the white
logo chip. Fonts add Sora 300/700 while retaining existing Inter/JetBrains weights.
Favicons/mark SVGs embed the original WEBP with a central viewport/clip; no remote
image dependency. /favicon.ico now serves the local SVG instead of a missing ICO.
Frontend lint/build and 13 UI backend tests passed. Browser checks passed home,
login, guest Guide, signed-in Labs and admin at 320/768/1440px in both themes,
including loaded local images, colors, reduced motion, no overflow and zero VIT
fetches. Local app rebuilt; health/logo/CSS/favicon probes returned HTTP 200.
See docs/design/style-guide.md for current brand asset paths. Browser screenshots
and logs are under artifacts/vit-brand-* and artifacts/ui/vit-*.

## Unreachable challenge repaired, 23 December 2026

Path Traversal 1 (challenge 1, path_1:latest) exited immediately because UID 10001
could not create /app/reports in the root-owned /app directory. Preserved the
uploaded image as path_1:before-permissions-fix and rebuilt path_1:latest with
challenges/path_1/Dockerfile, creating/chowning only /app/reports and restoring
USER 10001:10001. Replaced user 1's crashed instance through the orchestrator.
Windows HTTP probe returned 200 (9190 bytes); Docker confirmed running, exit 0,
and user 10001:10001. Replacement URL at verification: http://localhost:32976/;
normal expiry applies. See challenges/path_1/README.md. No backend URL change or
application rebuild was needed; future starts use the corrected challenge image.

## Approved cleanup and latest CI failure, 23 December 2026

The user approved the reviewed unused files/imports and timezone helpers after
checking fallback routes. See docs/cleanup-2026-12-23.md for the deletion manifest
and verification. tests/test_ui.py now explicitly verifies missing-React-build
fallback rendering and static assets. Keep the fallback templates and routes.
Latest remote run 51275417898 (ef7bee8) passed unit, stack and five browser jobs;
browser_arena failed because its detail assertion matched two catalog headings
before navigation completed. It now waits for /labs/1 and checks the exact h1.
250 backend tests passed on Linux without skips and on Windows with two skips;
frontend lint/build and all six browser suites passed using Edge. Local Docker app
rebuilt and health returned 200. Changes are local, not committed or pushed.

## Startup credential mismatch repaired, 23 December 2026

A later startup used app/database container credentials that differed from the
saved .env and the existing MariaDB accounts. Verified .env root/app credentials
against the stored database without printing secrets, then recreated db, blackbox
and backup from the current Compose configuration. Database/volumes preserved.
DATABASE_URL in .env matches DATABASE_PASSWORD and the configured database identity.
Changing .env does not change an existing container's environment; recreate the
services to apply it. Do not reset the DB or replace correct saved credentials
with the stale container values.

## Event reliability and security hardening, 23 December 2026

The user approved all 16 recommended changes, detailed security review and all
supported tests. Use docs/event-reliability.md and docs/security-review-2026-12-23.md
for implementation, recovery and remaining-risk details. Local DB volume was
absent; generated strong DB/root passwords in ignored .env and synchronized its
URL while preserving session/flag secrets. No existing database volume deleted.
The user explicitly selected a separate cyberarena_challenges network, ca-labs0
bridge and CYBERARENA-LABS firewall chain; shared network untouched. Host/peer/
internet isolation and permitted inbound access were verified in Docker Desktop's
Linux host. Production boot service is cyberarena-lab-firewall.service; Desktop
VM resets require reapplying and verifying host rules. User declined external
Docker Scout metadata sharing, so OS image advisory scanning remains a gap.
Linux backend passed 248 tests with no skips; Windows passed with two Linux shell
skips. Rebuild app, nginx and backup together, and recreate nginx when changing
mounted templates so they render again. Final browser runs are in artifacts.
Legacy Stop stays disabled until its asynchronously imported hold helper attaches.

## Single-line hold label and browser/mobile verification, 22 December 2026

The user now explicitly requests browser and mobile testing, superseding the
earlier request to skip it. terminal.css gives ca-hold-hint white-space: nowrap.
Mobile navigation exposed a Guide ResizeObserver callback reading detached
sections and constructing -NaNpx observer margins. useGuideNavigation now skips
detached/disposed pages and nonfinite margins, and clamps tiny viewport heights;
the browser suite covers navigation away and transient 1px mobile viewports.
Mobile screenshot review also exposed positioned admin table controls escaping
the scroller. #challengeTable now establishes a positioned containing block.
Overflow checks compare root scrollWidth against clientWidth (mobile innerWidth
can grow to match overflowing content and conceal the problem).
tests/browser_hold_stop.py checks real text bounds for single-line, unclipped
hold and stopping labels at 1440/768/390/320px in both themes, equal idle button
widths, disabled pending state, no page overflow, and mouse/keyboard/native-touch
confirmation/cancellation using mocked APIs. tests/browser_ui_current.py checks
the homepage heading/contours/magnetism, themes, navigation, participant pages,
and admin Labs table against scripts/preview_ui.py --arena's disposable SQLite/
fake-Redis data. Screenshots are artifacts/ui/hold-confirm-*, stopping-*, and
current-*. No real instances or participant data are changed by these tests.
After verification, rebuild Docker and check the deployed UI assets/health.

## Catalog status and admin lab table refinements, 21 December 2026

ChallengeCard no longer displays Not started or Running; Solved remains. Shared
Stop controls use max-content minimum width and an unbroken action label so the
spinner plus Stopping... can expand beyond the idle Open lab width without
wrapping. The admin Labs table's Points header omits (current / initial), retaining
its numeric values. Scoped ca-admin-labs-table styles give Name 40% width with an
18rem minimum and allow long names to wrap. Verify lint/build and template syntax,
skip browser/mobile tests as requested, and rebuild/update local Docker.

## Match catalog Stop width to Open lab, 21 December 2026

The user wants only Stop's width matched to Open lab on /labs so its hold label
fits. ChallengeCard.jsx measures the existing Open lab button and observes its
size, setting --ca-open-lab-width on the footer. ChallengeCard.css applies that
width only to Stop; original card layout, metadata, status, height, and the Open
lab button remain as restored. Keep browser/mobile tests skipped and update Docker.

## Restore original lab cards, 21 December 2026

The user explicitly requested undoing all challenge-card changes except the
Stop instance enhancement. ChallengeCard.jsx, ChallengeCard.css and the legacy
challenge_card.html are restored to their original HEAD versions: decorative
header dots, original metadata/status text, flex footer, and compact Stop size.
The suggested-lab metadata row is restored as well. The shared StopButton still
provides hold-to-confirm with the requested theme styling and label behavior.
Other homepage, navigation, and challenge-detail work is outside this rollback.
Continue skipping browser/mobile tests; verify the build and update Docker.

## Instance button width and remaining lab metadata, 21 December 2026

Stop now matches Restart instance's natural width using an intrinsic max-content
grid in ChallengeDetail.css. The buttons retain their original height/padding,
with no fixed expanded row width; narrow layouts stack equal-width controls.
The user clarified that category/difficulty badges must remain. Individual cards
already omit the points/solves/live-instance metadata row; the remaining category/
points/unsolved row in the suggested-lab panel is now removed from Challenges.jsx.
Keep browser/mobile tests skipped, verify the build, and update Docker.

## Homepage heading clipping fix, 21 December 2026

The gradient-clipped labs heading now uses an inline-block with .12em of end
padding, compensated by a negative end margin. This gives the last glyph room
beyond the tight negative letter spacing without changing the heading layout.
The trailing-space workaround in Landing.jsx is removed. Continue skipping
browser/mobile tests; verify the build and update Docker.

## Challenge layout correction and full-page contours, 21 December 2026

The user corrected the expanded instance controls: challenge-instance-actions
again uses its original flex layout and natural button widths. Running is no
longer shown on instance details. ChallengeDetail.jsx replaces its breadcrumb
with a borderless ArrowLeft/Back link to /labs/, highlighted on hover. Lab-card
points now occupy the header position previously used by decorative dots; the
separate points/solves/live-instance/files metadata row is removed. The legacy
card also omits solves and instance/file labels. SignalField now belongs to the
whole .ca-landing rather than the atlas scene, covering header through footer.
The opaque header/dock and left-side contour masks are removed, with an added
left terrain origin and larger contour extent for full-page coverage. Keep
browser/mobile tests skipped; verify lint/build and Docker health/assets.

## Stop sizing and magnetic homepage action, 21 December 2026

Lab-card Stop and Open lab controls now use matching default button sizes and
equal grid columns in `components/ChallengeCard.css`. The instance-detail Stop
and Restart instance controls share equal columns in `pages/ChallengeDetail.css`.
The hold label is positioned over the action so it cannot expand the button.
Dark-mode Stop now uses the same primary fill and ink tokens as Submit flag;
light-mode Stop retains its dark fill. Lab cards omit Running, since Stop marks
the active instance. `components/ui/MagneticButton.jsx` gives the homepage Enter
the arena action bounded pointer attraction in a stationary hover field, with
reset on pointer exit/cancel/blur and no motion for touch or reduced motion.
Continue skipping browser/mobile tests as requested; use lint/build and Docker
health/served-asset checks, then update the local Docker instance.

## Ribbon and stop-label refinements, 21 December 2026

The user requested no browser or mobile testing for this set of UI refinements.
The header now uses `static/js/tab-glide.js` for a sliding navigation highlight
on selection, pointer hover, and keyboard focus, bound in React's `NavBar.jsx`
and the server-rendered `templates/base.html`. Shared styles live in terminal.css
and honor reduced motion. StopButton and the legacy container panel show only
Stop at rest, replacing it with Hold to confirm during the active hold; the
overlaid labels keep the button width stable. `/labs/` omits Not started and
only shows stop controls for running instances. Theme controls are borderless,
and the public homepage ribbon no longer contains Guide or Rules links.
Verify with frontend lint/build and Docker health/served-asset checks only for
this change, as requested. Rebuild Docker after completing changes.

## Local Docker update preference, 21 December 2026

The user requests updating the local Docker instance after every set of changes.
After completing and verifying changes, run `docker compose up -d --build --wait blackbox nginx`
and verify application health and the served changes. Preserve existing data volumes.

## Participant hold-to-confirm stop controls, 21 December 2026

All participant stop actions, including individual lab cards, lab instance details,
and Stop all instances, use `frontend/src/components/StopButton.jsx`. It binds
`attachHoldToConfirm` from `static/js/hold-to-confirm.js`: hold mouse, touch, Space,
or Enter for 1.2 seconds; release, move outside, cancel, or lose focus to abort.
Assistive activation without a physical press uses an explicit confirmation.
Progress respects reduced motion, and pending stops retain their disabled spinner.
The legacy `templates/components/container_panel.html` binds the same helper.
Shared styles in `static/css/terminal.css` use light-theme ice (#BDE8F5) in dark
mode and dark-theme background (#0A1A33) in light mode. Docker's frontend build
stage copies the shared helper so Vite can bundle it. `tests/browser_hold_stop.py`
exercises cards, bulk, details, legacy rendering, cancellation, keyboard, touch,
and both theme colors using mocked APIs without affecting live instances.

## Labs regression fixes, 20 December 2026

Participant routes use `/labs/` and `/labs/<id>`. Admin lab routes use `/admin/labs`.
Legacy challenge page URLs redirect. `app.py` now requires the legacy prefix before
recognizing numeric detail paths. `ChallengeCard.jsx` uses Open lab.
Unit expectations and browser selectors follow Labs terminology. Browser UI coverage
uses current components at 1440, 768, 390 and 320 pixels in both modes. Competition
coverage exercises search, reset, sorting, unsolved filtering, legacy navigation and
standings refresh. Browser arena covers hints, solve, freeze, profile upload and admin pages.
Verification passed 229 backend tests in Linux with no skips, 229 on Windows with two
backup shell tests skipped, all three browser suites, frontend lint and Vite build.
Local app rebuilt and homepage returned HTTP 200. Tests used isolated fixture data.
Logs are under artifacts with fixed in their names.

# CyberArena agent handoff

## Four-blue site palette

Both renderers share the four reference swatches in static/css/terminal.css. Mode
changes reverse their roles. The optional Neon appearance uses blue framing
and glow. The standalone Nginx fallback follows the system color preference.

## Interactive lab atlas

The homepage now connects the Web and Local lab choices to a full-bleed contour map
and contextual guide link. This supersedes the separate knot artwork and cycling verbs.
Browser tests for the previous homepage need revisiting when testing resumes.

## Kinetic homepage artwork

The React homepage now renders a rotating trefoil sculpture with blue ribbon strands,
traveling highlights and pointer-responsive perspective. On narrow screens the
sculpture has a dedicated area below the entry actions. The rotating verbs reveal
letter by letter. Both effects use the existing pause and reduced-motion controls.

## Animated homepage correction, 20 December 2026

User clarified that the front page should focus on a dynamic background and text,
with instructional content remaining on the separate guide. Removed the sample
walkthrough, method/environment cards and extra CTA sections from Landing, and
deleted unused LabPreview component/styles. `components/SignalField.jsx` renders
a rotating blue network sphere with moving signals and pointer parallax behind
the original Pentesting labs headline. Drawing is capped at 30 fps/DPR 2, pauses
when the page is hidden, responds to theme changes and cleans up observers/RAF.
Landing has rotating Explore/Investigate/Discover text, a pause/resume control,
automatic reduced-motion support and direct guide/format links. Existing fonts,
palette tokens and participant landing redirects are preserved. Other page changes
from the preceding iteration remain; this correction is scoped to the homepage.

Frontend build and ESLint passed. `artifacts/verify_signal_home.py` checks eight
viewport/theme combinations with mocked public session data, canvas/text changes,
pause/resume, reduced-motion stillness, theme switching, links and text fit.
Screenshots are `artifacts/ui/signal-home-*`. The field-station browser script now
checks the revised homepage rather than the removed walkthrough.
The local Docker app was rebuilt and became healthy; the homepage returned HTTP
200 over HTTPS and served the matching rebuilt bundle. Temporary Vite preview stopped.

## Interactive field-station redesign, 20 December 2026

User requested a creative React front-page redesign and permitted extending it
to other pages, preserving the blue pentesting-lab identity and existing fonts.
`Landing.jsx`/`Landing.css` now feature an interactive Web/Local lab walkthrough,
an SVG topology and a sample console in `components/LabPreview.jsx`/`.css`, plus
environment and method sections. The preview uses local React state only, labels
all output as illustrative and makes no lab/engine requests. Existing participant
post-login/home redirects to `/guide` remain.

`components/FieldHeader.jsx`/`.css` supplies consistent numbered headers for Guide,
Challenges and Leaderboard. Challenges recommends an unsolved easy lab (falling
back to another unsolved lab) only when results are available, and offers sorting
by points, solves or name without mutating shared catalog state. Leaderboard
summarizes its first three API rows with score bars under the existing visibility
and event-start gates. Admin `dashboard.html` and scoped `cyberarena.css` styles
add an operations header, real event-state snapshot and three shortcuts. Admin
refresh is explicit; no fabricated live telemetry was added. Select controls have
explicit accessible names. Existing palette/font tokens and theme controls stay.

Verification: frontend build/ESLint, existing public/player/admin route checks and
participant login-destination regression. `artifacts/verify_field_station.py`
checks eight viewport/theme combinations on a disposable SQLite/fake-Redis preview
on port 5054, with sample catalog/scoreboard responses, keyboard interaction,
sorting/search, hidden standings and admin shortcuts. Screenshots are under
`artifacts/ui/field-station-*`. No production event data is used in those tests.
The broader `tests/browser_arena.py` smoke test also passed: mobile participant
navigation, hints/flag submission, live frozen standings, avatar save, admin pages
and logout. Its stale headline/theme/profile assumptions were updated to the
current design and avatar-only settings. The local Docker app was rebuilt and
healthy; homepage and guide HTTPS probes returned 200. Signed-in participants
still land on `/guide`, so inspect the public homepage in a signed-out context.

## Guide layout refresh, 20 December 2026

User requested a less cluttered guide while preserving theme, fonts and links.
`frontend/src/pages/Guide.jsx` and `Guide.css` now use one reading surface with
spaced sections, numbered sticky contents, a readable intro surface and native
expandable walkthrough examples. Existing section IDs, links, download URLs,
conditional leaderboard access and theme controls remain. Repeated CTA reference
text was removed. Sticky offsets now find the actual app header; page resize is
observed so expanded examples update section tracking. Frontend build and ESLint
passed. Browser checks cover guest/player, dark/light, 1440/768/390/320px widths,
anchors, sticky offsets, keyboard expansion and overflow using mocked read-only
session data. Screenshots are under `artifacts/ui/guide-redesign-*`. The local
Docker app was rebuilt and became healthy; `/guide` returned HTTP 200 through
HTTPS and the served bundle matched the new build. No live participant data was
used for browser interaction checks.

## Production deployment runbook, 20 December 2026

User requested extensive Markdown instructions for deploying on a production
system with an IT-provided domain. `docs/production-deployment.md` covers server
and DNS preparation, three TLS ownership models, actual Compose environment
behavior, Google login/workbook policy, challenge ports/HSTS/isolation, startup,
acceptance, backups/restore limitations and operational handover. README and
documentation link to it. No production deployment was performed. The earlier
Windows startup blocker was repaired by reattaching Docker Desktop's WSL D: mount;
that system repair is not a production application-code requirement. Both documented
Compose override examples passed `docker compose config --quiet` when merged with
the base file; production DNS, certificates and IT proxy behavior still require
deployment acceptance checks.

## Optional solution PDF, 17 December 2026

Admin tests use `_test_admin_flag` and `_can_view_solution` to grant a session preview for the last 32 correct tests with attachments. Admin tests remain unscored. The expanded run including tests.test_admin_challenge_solves passed all 13 tests.

Admins can attach a PDF during standard or Docker challenge creation and replace or remove it on edit. See `templates/admin/_solve_pdf.html`, `routes/admin.py` and `SolvePDF` in `models/challenge.py`. The startup schema helper creates the private table. In `routes/challenges.py`, `view_challenge` adds the link after a solve and `solution_pdf` rechecks access on every request. Both `frontend/src/pages/ChallengeDetail.jsx` and `templates/challenge_detail.html` show view and download actions. The local Compose app was rebuilt and healthy, with the table verified. All 11 tests in tests.test_solve_pdf and tests.test_docker_upload_routes passed. Browser PDF rendering remains untested.

## 10 GiB upload fix

The user reported failed 10 GB uploads. Compose now forwards both upload limits from `.env`. The challenge form displays the configured request limit. `ChallengeFile.file_size` and the startup migration in `scripts/db_schema.py` use BIGINT. Rebuilt the local app and verified health, the live column type and the Flask request limits for challenge creation and Docker uploads. A full 10 GiB transfer remains untested.

For the operator and developer handoff, see `documentation.md`; keep it aligned with future deployment and behavior changes.

## User requests, in order

1. Read the repository and maintain an AI-agent guide with exact file and symbol pointers. An agent editing a UI header should be able to jump directly to its component or template. Keep this file current with the full request, implementation decisions, verification, deployment status, and future work for handoff.
2. Remove the nonworking built-in cheating detection, including automated flag-sharing and account-sharing analysis. Preserve dynamic flag hashing.
3. Remove team creation, invitations, membership, shared scoring, and team-only gates. Competition state belongs to individuals.
4. Replace all prior login methods with Google sign-in for verified `@vitstudent.ac.in` accounts and support designated admins.
5. Use the extensively tested Blackbox backend in this checkout with the frontend of [Ace-9999/cyberarena](https://github.com/Ace-9999/cyberarena). Apply the CyberArena name and look to both the participant site and admin console while keeping the backend features and information.
6. Deploy the result on the user's Windows system. The user created the Google Web OAuth client and confirmed the local environment is configured.
7. Import the challenges bundled with CyberArena and make the admin background solid black without the inherited decorative photograph.
8. Match the operator profile reference throughout the participant and admin interfaces, with square panels, green headers, amber labels, light and dark modes, and Inter headings and the original JetBrains Mono panel type. The profile grid and window styling follow the original implementation in commit `963e398`.

## Implementation and decisions

- Imported the React frontend at commit `e8a0aae3bad3770228cca2ffd254980cd3562ae0`. Vite builds it for Flask to serve on the same origin as the HTTP and Socket.IO APIs. The imported Supabase client, JWT storage, team screens, and calls to the other backend were removed.
- Blackbox still owns event state, challenge content, submissions, scoring, hints, ACT and branch progression, scoreboard visibility and freezes, notifications, file uploads, backups, and container lifecycles. The CyberArena admin console uses the existing Jinja forms and routes with a shared light and dark theme. Site administrators retain the existing event settings.
- Google OpenID Connect uses Authlib with state, nonce, and PKCE. The server checks verified email, exact domain, and Workspace hosted-domain claims. Returning accounts are keyed by `google_sub`. A verified matching legacy email can bind its original participant ID once. Configured admin addresses in `GOOGLE_ADMIN_EMAILS` bootstrap admin access. Administrators can grant or revoke roles for other linked users in Admin → Users. Legacy password sessions use a different cookie and cannot authenticate.
- Submissions, solves, attempts, hints, and unlocks use the participant ID. Existing activity travels with its recorded actor. Legacy rows with shared ownership alone have no individual recipient. The migration adds `google_sub`, drops old password hashes and the retired abuse-report table, and captures a fresh individual snapshot if an old scoreboard freeze is present.
- The HMAC implementation in `utils/flag_hmac.py` is byte-for-byte unchanged. Individual container flag creation and validation call the existing user-scoped HMAC path. General submissions and login audit records, rate limits, attempt caps, and dynamic flag diagnostics remain available.
- The admin shell uses the CyberArena light and dark palettes, starts in dark mode for new browsers, and shares the ca-mode preference with React. The shared template omits the decorative photograph. Admin pages omit custom background CSS.
- The upstream Roman Challenge is a Crypto puzzle worth 50 points. Its original archive app used a static flag. The local Docker adapter switches that assignment to the existing per-instance `FLAG` environment variable. The original puzzle interaction and assets are preserved.

## Jump directly to the code

| Change | Start here |
| --- | --- |
| Participant header, navigation, admin link, sign out | `frontend/src/components/NavBar.jsx` |
| Landing headline and call to action | `frontend/src/pages/Landing.jsx` and `frontend/src/components/GlitchLogo.jsx` |
| Login page and session state | `frontend/src/pages/Login.jsx`, `frontend/src/context/AuthContext.jsx`, `routes/auth.py` |
| API headers, JSON/form payloads, frontend live connection | `frontend/src/api/client.js`, `frontend/src/api/live.js` |
| Challenge filters, cards, and progress header | `frontend/src/pages/Challenges.jsx`, `frontend/src/context/ProgressContext.jsx` |
| Challenge detail, flag forms, Docker actions | `frontend/src/pages/ChallengeDetail.jsx`, `frontend/src/components/FlagSubmit.jsx`, `frontend/src/context/InstancesContext.jsx` |
| Shared colour palette and panel headings | `static/css/terminal.css`, `frontend/src/styles/components.css`, `frontend/src/components/ui/Card.jsx` |
| Leaderboard filters, refresh, ranks, and visibility UI | `frontend/src/pages/Leaderboard.jsx` |
| Participant identity and solve history | `frontend/src/pages/Profile.jsx`, `routes/auth.py` → `profile`; `services/scoring.py` → `get_user_progress` |
| Display name and profile picture | `frontend/src/pages/ProfileSettings.jsx`, `frontend/src/components/UserMenu.jsx`, `routes/auth.py` → `profile_settings`, `serve_avatar`; `models/user.py` → `public_name`; `scripts/db_schema.py` → `ensure_user_profile_schema` |
| Participant notifications and read action | `frontend/src/components/Notifications.jsx`, `routes/notifications.py`, `models/notification.py`, `models/notification_read.py` |
| Admin navigation and common page header | `templates/admin/_sidebar.html`, `templates/base.html` |
| Admin light and dark styles, colour-mode controls, and shared components | `static/css/cyberarena.css`, `static/js/app.js`, `templates/admin/_macros.html` |
| Admin dashboard metrics and recent solves | `templates/admin/dashboard.html`, `routes/admin.py` → `dashboard` |
| Admin challenge configuration, file upload, and flags | `templates/admin/create_challenge.html`, `templates/admin/edit_challenge.html`; `routes/admin.py` → `create_challenge`, `edit_challenge` |
| Admin event settings, theme, visibility, and scheduling | `templates/admin/settings.html`, `templates/admin/ctf_control.html`; `routes/admin.py` → `update_event_config`, `update_background_theme`, `ctf_control` |
| Admin backup and restore | `templates/admin/backups.html`; `routes/admin.py` → `list_backups`, `create_backup`, `restore_backup`; `services/backup_scheduler.py` |
| Admin submission inspector and CSV | `templates/admin/submissions.html`; `routes/admin.py` → `submissions`, `export_submissions` |
| App factory, route registration, session loader | `app.py` → `create_app` |
| Built React document and assets | `routes/arena.py` → `arena_page`, `assets` |
| OAuth allowlist and deployment options | `config.py`, `.env.example`, `docker-compose.yml` |
| Account linking and Google claims | `routes/auth.py` → `_google_identity`, `_sign_in_google_user`, `google_callback` |
| Admin permissions and score adjustments | `models/user.py` → `User.is_admin`, `routes/admin.py` → `toggle_admin`, `adjust_user_points` |
| Challenge visibility, catalog, and detail | `routes/challenges.py` → `list_challenges`, `view_challenge`; `models/challenge.py` → `is_unlocked_for_user` |
| Flag validation and solve scoring (challenges are linear: no prerequisites, flag unlocks, or ACTs) | `routes/challenges.py` → `submit_flag`; `models/challenge.py` → `check_flag`; `models/branching.py` (accepted flags) |
| HMAC contract | `utils/flag_hmac.py` → `generate_hmac_flag`, `verify_hmac_flag`; user-scoped callers in `services/container_manager.py` and `models/challenge.py` |
| Container lifecycle and cleanup | `routes/container.py`, `services/container_manager.py`, `services/container_reconciliation.py` |
| Hint content, purchase, and logs | `routes/hints.py` → `get_challenge_hints`, `unlock_hint`; `models/hint.py`; `templates/admin/hint_logs.html` |
| Docker settings, health, and flag diagnostics | `templates/admin/docker_settings.html`, `templates/admin/docker_status.html`, `templates/admin/dynamic_flags.html`; `routes/admin.py` → `docker_settings`, `docker_status`, `dynamic_flags_monitor` |
| Roman Challenge image and catalog registration | `challenges/roman/Dockerfile`, `challenges/roman/use_instance_flag.py`, `scripts/import_roman_challenge.py` |
| Standings, freeze, and live events | `routes/scoreboard.py`, `services/scoring.py`, `services/standings.py`, `services/websocket.py` |
| Schema compatibility and Docker initialization | `scripts/individual_schema.py`, `scripts/db_schema.py`, `docker-entrypoint.sh` |
| Admin form helpers and CSRF headers | `static/js/app.js` → `fetchWithCSRF`; `security_utils.py` → `CSRFProtection` |
| Legacy Jinja challenge, standings, and help pages | `templates/challenges.html`, `templates/challenge_detail.html`, `templates/scoreboard.html`, `templates/about.html` |
| Local browser fixture and checks | `scripts/preview_ui.py`, `tests/ui_fixture.py`, `tests/browser_arena.py` |

## Request flow

- `GET /login` serves the sign-in page. `GET /auth/google` starts the authorization flow and `GET /auth/google/callback` establishes the Flask session. React reads the session, event branding, and CSRF token through `GET /api/session`. Sign-out posts to `/logout`.
- React uses `GET /challenges/api/catalog` and `GET /challenges/<id>/api` for challenge data. The same challenge handlers serve the older Jinja pages when a React build is unavailable. Flags post as form data to `/challenges/<id>/submit` or `/challenges/<id>/explore`; hints and containers use their existing blueprints.
- `GET /scoreboard/api/view` returns Top 100 and nearby rankings using the same standings access policy as the existing score API. React refreshes on Socket.IO visibility, freeze, and score events. Redis caches the individual rankings that are not frozen.
- Profile settings use `GET` and CSRF-protected multipart `POST` at `/api/profile/settings`. Avatar files live in `AVATAR_UPLOAD_FOLDER` and are served to signed-in users at `/avatars/<filename>`. Frozen standings read the current profile names and pictures alongside the recorded scores.
- Admin pages under `/admin/` use `admin_required` and submit to the existing Flask handlers. Shared HTML navigation and style are in `templates/base.html` and `static/css/cyberarena.css`.

## Verification and local deployment

- D1, D2, and D16 passed all 94 unit tests, including route coverage for the admin pages. The disposable Edge preview verified both colour modes, the mobile admin navigation, the dashboard actions, and sign-out. Screenshots are in `artifacts/ui/admin-light.png` and `artifacts/ui/admin-dark.png`.
- `npm --prefix frontend run build` passed. `python -m unittest discover` reported 33 passing tests, including Google claim acceptance and rejection, unknown OAuth state, retirement of legacy endpoints, idempotent legacy schema upgrade, individual HMAC flag validation, standings freeze and visibility, hints and submissions, and the bounded-query scoreboard test. The fixture uses SQLite and fake Redis.
- The Edge smoke test passed against `scripts/preview_ui.py --arena`: mobile layout, hint purchases, flag submission, first blood, live leaderboard freeze, admin pages, solid-black admin body, absence of a background image, and sign-out. Preview sign-in exists only in the disposable loopback process.
- Docker Desktop and Compose are running the app, MariaDB, and Redis. The web image bundles React, and [CyberArena](http://localhost:8000/) binds the web port to loopback. `/health`, built assets, database, cache, admin protection, and the removed team route were checked on the deployed instance. The app connected to the Docker engine using the actual socket group.
- The user saved credentials and admin addresses in the ignored local `.env`. A request on the deployed instance reached Google's authorization endpoint with hosted-domain hint, state, nonce, PKCE S256, and redirect URI `http://localhost:8000/auth/google/callback`. Keep credentials out of this file and all tracked files.
- A live Google callback linked one account in MariaDB. The linked account has admin access under the configured allowlist. Browser coverage of the admin pages used a disposable admin fixture.
- The local Docker daemon loads challenge instances on the `cyberarena_challenges` network. Their host ports follow `CHALLENGE_BIND_ADDRESS`, which inherits the loopback app bind here. For Roman Challenge import commands, see [README.md](README.md#import-roman-challenge).
- [Roman Challenge](http://localhost:8000/challenges/1) is registered once in the live catalog. The end-to-end Docker test used a disposable SQLite entrant and isolated Redis database to verify container launch, loopback binding, puzzle response, individual HMAC flag acceptance, 50 points, and cleanup. No test score was submitted to the live event. The deployed admin dashboard also returned HTML without the inherited photo.
- Use `docker compose ps` for status, `docker compose logs --tail=60 blackbox` for app logs, and `docker compose up -d --build --wait blackbox nginx` to redeploy. After editing OAuth environment values alone, use `docker compose up -d --force-recreate --wait blackbox`.

## Future handoff

- Google sign-in now uses a registration number found in the Google profile name as the username, including for existing accounts at their next login. If the number is absent or already taken, a unique existing or email-derived username is retained. Admin bootstrap addresses remain in `GOOGLE_ADMIN_EMAILS` in `.env`.
- Before a future upgrade of an existing event, take a database backup and complete the individual migration. Restart any challenge instances launched with shared flags. For a public deployment, register its HTTPS callback and enable the production Flask configuration.
- The source repository also bundles SQL injection, cookie-tampering, and IDOR exploit lab images. Those intentionally vulnerable images were excluded from the deployed catalog.
- For future features, update this file with the changed entry points, commands, outcomes, and pending work. Keep verified results and actual blockers distinguishable from planned work.

## Login authorization update

`services/login_allowlist.py` checks the operator-maintained workbook on login and each user load; Compose mounts its directory read-only. Remove `*@vitstudent.ac.in` and add individual addresses to restrict students. Missing or invalid workbooks deny student access. The per-worker workbook monitor revokes removed students? sessions and disconnects their sockets after observing a valid change. It polls approximately every two seconds; changes undone between checks or while stopped cannot be observed. See documentation.md for operation and deployment. Google login and exclusive-access tests passed locally; Docker and a real Google sign-in were unavailable for end-to-end verification.

Login session revocation: `services/login_sessions.py` stores per-login random IDs in Redis; the Flask-Login loader checks them and logout deletes the current ID. Redis failure denies authentication. Existing pre-registry sessions must sign in again; other sessions are unaffected by logout. Workbook-driven socket and session revocation is handled by `services/login_policy_monitor.py`.

Workbook monitor: metadata is checked every two seconds; parsing, database lookups and Redis scans are skipped when the file is unchanged. A denied request forces reconciliation. Student authorization on HTTP requests still reads the workbook separately.
