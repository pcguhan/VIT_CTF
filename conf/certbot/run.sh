#!/bin/sh
# Obtain and renew the site's Let's Encrypt certificate (HTTP-01 through nginx's
# port-80 webroot). nginx reloads itself when the certificate files change.
#
#   DOMAIN               public DNS name of the site (required)
#   LETSENCRYPT_EMAIL    expiry notices; optional
#   LETSENCRYPT_STAGING  set to 1 to test against the staging CA (untrusted certs)
set -u

: "${DOMAIN:?DOMAIN must be set}"
# Local development uses the certificate created by certbot-init. Public CAs
# cannot issue certificates for localhost; keep this sidecar idle in that case.
case "$DOMAIN" in
    localhost|*.localhost)
        echo "Local domain $DOMAIN: using the bootstrap certificate; ACME issuance disabled."
        exec sleep infinity
        ;;
esac
LE=/etc/letsencrypt
LIVE="$LE/live/cyberarena"
WEBROOT=/var/www/certbot
BOOTSTRAP_BACKUP="$LE/bootstrap-selfsigned"

staging=""
[ "${LETSENCRYPT_STAGING:-0}" = "1" ] && staging="--staging"

if [ -n "${LETSENCRYPT_EMAIL:-}" ]; then
    contact="--email $LETSENCRYPT_EMAIL"
else
    contact="--register-unsafely-without-email"
fi

issue() {
    # Move the bootstrap certificate aside so certbot can create the lineage at the
    # same path. nginx keeps serving the copy it already loaded until it reloads.
    rm -rf "$BOOTSTRAP_BACKUP"
    [ -e "$LIVE" ] && mv "$LIVE" "$BOOTSTRAP_BACKUP"

    # shellcheck disable=SC2086
    if certbot certonly --webroot -w "$WEBROOT" -d "$DOMAIN" --cert-name cyberarena \
        --key-type ecdsa --elliptic-curve secp256r1 \
        --agree-tos --non-interactive --keep-until-expiring $contact $staging; then
        rm -rf "$BOOTSTRAP_BACKUP"
        echo "Certificate issued for $DOMAIN."
        return 0
    fi

    # Put the bootstrap certificate back so nginx can still (re)start.
    if [ ! -e "$LIVE/fullchain.pem" ] && [ -e "$BOOTSTRAP_BACKUP" ]; then
        rm -rf "$LIVE"
        mv "$BOOTSTRAP_BACKUP" "$LIVE"
    fi
    return 1
}

# Give nginx a moment to start serving the ACME webroot.
sleep 10

while [ ! -f "$LE/renewal/cyberarena.conf" ]; do
    if issue; then
        break
    fi
    echo "Certificate request failed. Check that $DOMAIN resolves to this server and that port 80 is reachable. Retrying in 1 hour." >&2
    sleep 3600
done

while :; do
    certbot renew --quiet --no-random-sleep-on-renew
    sleep 12h
done
