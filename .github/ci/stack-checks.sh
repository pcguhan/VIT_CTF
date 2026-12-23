#!/usr/bin/env bash
# End-to-end checks against a running `docker compose up` stack (see tests.yml).
# Each check prints PASS/FAIL; the script exits non-zero if any check failed.
set -uo pipefail

DOMAIN="${DOMAIN:-arena.ci.test}"
CURL=(curl -sS --max-time 10 --resolve "${DOMAIN}:443:127.0.0.1" --resolve "${DOMAIN}:80:127.0.0.1")
failures=0

pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; failures=$((failures + 1)); }
check() { # check "description" command...
    local description="$1"; shift
    if "$@" >/tmp/check.out 2>&1; then pass "$description"; else fail "$description"; sed 's/^/      /' /tmp/check.out | tail -20; fi
}

# ---------------------------------------------------------------- HTTPS / nginx
redirect=$(curl -sS -o /dev/null -w '%{http_code} %{redirect_url}' -H 'Host: evil.example' http://127.0.0.1/some/path)
[ "$redirect" = "301 https://${DOMAIN}/some/path" ] && pass "HTTP redirects to https://DOMAIN, ignoring the Host header" || fail "HTTP redirect: got '$redirect'"

acme=$("${CURL[@]}" -o /dev/null -w '%{http_code}' "http://${DOMAIN}/.well-known/acme-challenge/missing")
[ "$acme" = "404" ] && pass "ACME webroot served on port 80 (not redirected)" || fail "ACME path returned $acme"

if curl -sk --max-time 10 https://127.0.0.1/ >/dev/null 2>&1; then fail "TLS handshake for an unknown name/IP should be refused"; else pass "TLS handshake refused for unknown names and the raw IP"; fi

for version in tls1_2 tls1_3; do
    check "TLS ${version} accepted" sh -c "echo | openssl s_client -connect 127.0.0.1:443 -servername ${DOMAIN} -${version} 2>&1 | grep -q 'BEGIN CERTIFICATE'"
done
for version in tls1 tls1_1; do
    if echo | openssl s_client -connect 127.0.0.1:443 -servername "${DOMAIN}" -"${version}" 2>&1 | grep -q 'BEGIN CERTIFICATE'; then
        fail "TLS ${version} should be refused"
    else
        pass "TLS ${version} refused"
    fi
done

headers=$("${CURL[@]}" -k -D - -o /tmp/index.html "https://${DOMAIN}/")
status=$(echo "$headers" | head -1)
echo "$status" | grep -q ' 200' && pass "App home page served through nginx over HTTPS" || fail "Home page status: $status"
# HTML can return 200 while nginx still serves a previous frontend build.
asset_paths=$(sed -nE 's/.*(src|href)="(\/arena-assets\/assets\/[^" ]+)".*/\2/p' /tmp/index.html)
if [ -z "$asset_paths" ]; then
    fail "Homepage did not reference a built frontend bundle"
else
    while IFS= read -r asset_path; do
        check "Homepage asset available: $asset_path" "${CURL[@]}" -k -f -o /dev/null "https://${DOMAIN}${asset_path}"
    done <<< "$asset_paths"
fi
[ "$(echo "$headers" | grep -ci '^x-frame-options:')" = "1" ] && echo "$headers" | grep -qi '^x-frame-options: DENY' \
    && pass "Exactly one X-Frame-Options header (DENY)" || fail "X-Frame-Options header count/value wrong"
echo "$headers" | grep -qi '^strict-transport-security: max-age=31536000' && pass "HSTS sent" || fail "HSTS missing"
echo "$headers" | grep -qi '^content-security-policy:' && pass "App CSP passes through" || fail "CSP missing"
echo "$headers" | grep -qiE '^server: nginx/[0-9]' && fail "nginx version leaked in Server header" || pass "nginx version hidden"

static=$("${CURL[@]}" -k -D - -o /dev/null "https://${DOMAIN}/static/css/cyberarena.css")
echo "$static" | head -1 | grep -q ' 200' && pass "Static file served" || fail "Static file: $(echo "$static" | head -1)"
[ "$(echo "$static" | grep -ci '^cache-control:')" = "1" ] && echo "$static" | grep -qi '^cache-control: public, max-age=3600' \
    && pass "Static files cached for one hour (single Cache-Control)" || fail "Static Cache-Control: $(echo "$static" | grep -i '^cache-control')"
echo "$static" | grep -qi '^x-frame-options: DENY' && pass "Security headers kept on /static/" || fail "Security headers missing on /static/"

socket=$("${CURL[@]}" -k "https://${DOMAIN}/socket.io/?EIO=4&transport=polling")
case "$socket" in 0\{*) pass "Socket.IO handshake through nginx";; *) fail "Socket.IO handshake: ${socket:0:80}";; esac

dot=$("${CURL[@]}" -k -o /dev/null -w '%{http_code}' "https://${DOMAIN}/.env")
[ "$dot" = "404" ] && pass "Dotfiles refused" || fail "/.env returned $dot"

trace=$("${CURL[@]}" -k -o /dev/null -w '%{http_code}' -X TRACE "https://${DOMAIN}/")
[ "$trace" = "405" ] && pass "TRACE refused" || fail "TRACE returned $trace"

big=$(head -c 2000000 /dev/zero | "${CURL[@]}" -k -o /dev/null -w '%{http_code}' -X POST --data-binary @- -H 'Content-Type: application/octet-stream' "https://${DOMAIN}/api/event-status")
case "$big" in 5*) fail "A 2 MB request body caused a server error ($big): nginx temp dirs must be writable";; *) pass "Request bodies spill to nginx's temp dir (status $big)";; esac

health=$("${CURL[@]}" -k "https://${DOMAIN}/health")
[ "$health" = "healthy" ] && pass "/health answered by nginx" || fail "/health: $health"

# ------------------------------------------------------------- app exposure
host_ip=$(hostname -I | awk '{print $1}')
if curl -s --max-time 5 "http://${host_ip}:8000/health" >/dev/null; then fail "App port 8000 reachable on ${host_ip}"; else pass "App port 8000 not reachable on public interface ${host_ip}"; fi
check "App port 8000 reachable on loopback" curl -fsS --max-time 5 http://127.0.0.1:8000/health

# ------------------------------------------------------------- app container
check "App runs as uid 1001 with no capabilities and no-new-privileges" docker exec blackbox-ctf sh -c \
    'test "$(id -u)" = 1001 && grep -q "^CapEff:[[:space:]]*0000000000000000" /proc/1/status && grep -q "^NoNewPrivs:[[:space:]]*1" /proc/1/status'
check "Docker socket not mounted in the app" docker exec blackbox-ctf sh -c '! test -e /var/run/docker.sock'
check "Upload directory is not world-accessible" docker exec blackbox-ctf sh -c 'test "$(stat -c %a /var/uploads)" = 750'
check "Gunicorn processes run with umask 027 (no world-readable files)" docker exec blackbox-ctf sh -c '
    found=0
    for status in /proc/[0-9]*/status; do
        grep -q "^Name:[[:space:]]*gunicorn" "$status" 2>/dev/null || continue
        found=1
        grep -q "^Umask:[[:space:]]*0027" "$status" || { cat "$status"; exit 1; }
    done
    test "$found" = 1'
check "Gunicorn worker recycling disabled" docker exec blackbox-ctf sh -c '! tr "\0" " " </proc/1/cmdline | grep -q max-requests'

# ------------------------------------------------ Docker API proxy + challenges
check "Docker proxy allows what the app needs and confines challenge containers" docker exec -i blackbox-ctf python - <<'PY'
import docker
from config import Config
from services.container_manager import (CHALLENGE_NETWORK, challenge_security_options,
                                        ensure_challenge_network)

client = docker.from_env()
assert client.version()['Version'], 'version'
client.info()
for forbidden in (client.volumes.list, lambda: client.api.df()):
    try:
        forbidden()
    except docker.errors.APIError as error:
        assert error.status_code == 403, error
    else:
        raise AssertionError('proxy allowed a forbidden endpoint')

ensure_challenge_network(client)
client.images.pull('alpine', tag='3.20')
config = {key: getattr(Config, key) for key in ('CHALLENGE_CAPABILITIES', 'CHALLENGE_NO_NEW_PRIVILEGES')}
container = client.containers.run(
    'alpine:3.20', ['sleep', '60'], detach=True, network=CHALLENGE_NETWORK,
    pids_limit=256, mem_limit='128m', **challenge_security_options(config, type('S', (), {'max_memory_mb': 128})()),
)
try:
    status = container.exec_run(['cat', '/proc/1/status']).output.decode()
    assert 'NoNewPrivs:\t1' in status, status
    cap_eff = int(next(line for line in status.splitlines() if line.startswith('CapEff')).split()[1], 16)
    assert not cap_eff & (1 << 13), 'NET_RAW must be dropped'
    assert not cap_eff & (1 << 27), 'MKNOD must be dropped'
    # The app writes the flag file as root through exec + put_archive.
    assert container.exec_run(['mkdir', '-p', '/opt/flagdir'], user='0').exit_code == 0
    egress = container.exec_run(['wget', '-T', '4', '-q', '-O-', 'http://1.1.1.1'])
    assert egress.exit_code != 0, 'challenge container reached the internet'
    print('challenge container confined; egress blocked')
finally:
    container.remove(force=True)
PY

# ------------------------------------------------------------- backups
check "Hourly backup writes the admin-visible layout, owned by the app, mode 600" docker exec blackbox-backup bash -c '
    set -e
    for i in $(seq 1 60); do command -v redis-cli >/dev/null && break; sleep 5; done
    bash /usr/local/bin/backup.sh >/dev/null
    dump=$(ls /var/backups/cyberarena/backup_hourly_*.sql.gz | tail -1)
    test "$(stat -c %u:%a "$dump")" = "1001:600"
    test -f "${dump%.sql.gz}.json"
    gunzip -c "$dump" | grep -q "CREATE TABLE"'
check "App can read the hourly backup" docker exec blackbox-ctf sh -c 'gunzip -c $(ls /var/backups/cyberarena/backup_hourly_*.sql.gz | tail -1) | head -c1 >/dev/null'

# ------------------------------------------------------------- certificates
check "Bootstrap certificate in place for nginx" docker exec blackbox-nginx test -s /etc/letsencrypt/live/cyberarena/fullchain.pem
check "Certificate reload watcher running" docker exec blackbox-nginx sh -c 'ps | grep -v grep | grep -q "sleep"'

echo
if [ "$failures" -eq 0 ]; then echo "All stack checks passed."; else echo "$failures stack check(s) failed."; fi
exit "$failures"
