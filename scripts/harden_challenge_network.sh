#!/usr/bin/env bash
# Lock down the network that participant challenge containers run on.
#
#   sudo bash scripts/harden_challenge_network.sh            # apply now
#   sudo bash scripts/harden_challenge_network.sh --install  # also re-apply on every boot
#
# What it enforces for the "cyberarena_challenges" bridge (interface ca-labs0):
#   * containers cannot reach each other (Docker enable_icc=false)
#   * containers cannot open any new outbound connection: no internet, no other
#     Docker networks (app, database, redis), no cloud metadata (169.254.169.254)
#   * containers cannot reach services on the host itself (sshd, docker-proxy, ...)
#   * participants can still connect IN through each container's published port,
#     because replies on those connections are allowed.
# Safe to run repeatedly. Must stay in sync with CHALLENGE_NETWORK* in
# services/container_manager.py.
set -euo pipefail

NETWORK=cyberarena_challenges
BRIDGE=ca-labs0
CHAIN=CYBERARENA-LABS

if [ "$(id -u)" -ne 0 ]; then
  echo "Run as root (sudo)." >&2
  exit 1
fi

create_network() {
  docker network create --driver bridge \
    --label ctf.role=challenges \
    -o com.docker.network.bridge.name="$BRIDGE" \
    -o com.docker.network.bridge.enable_icc=false \
    "$NETWORK" >/dev/null
  echo "Created network $NETWORK on bridge $BRIDGE."
}

# 1. Make sure the network exists with the isolated settings.
if docker network inspect "$NETWORK" >/dev/null 2>&1; then
  icc=$(docker network inspect "$NETWORK" --format '{{index .Options "com.docker.network.bridge.enable_icc"}}')
  br=$(docker network inspect "$NETWORK" --format '{{index .Options "com.docker.network.bridge.name"}}')
  if [ "$icc" != "false" ] || [ "$br" != "$BRIDGE" ]; then
    attached=$(docker network inspect "$NETWORK" --format '{{len .Containers}}')
    if [ "$attached" -ne 0 ]; then
      echo "ERROR: $NETWORK uses old, unisolated settings but $attached container(s) are still attached." >&2
      echo "Stop the running challenge instances (and redeploy the app so it leaves this network), then rerun." >&2
      docker network inspect "$NETWORK" --format '{{range .Containers}}  {{.Name}}{{"\n"}}{{end}}' >&2
      exit 1
    fi
    docker network rm "$NETWORK" >/dev/null
    echo "Removed old $NETWORK network."
    create_network
  fi
else
  create_network
fi

# 2. Firewall rules, kept in a dedicated chain so reruns replace them cleanly.
iptables -N "$CHAIN" 2>/dev/null || true
iptables -F "$CHAIN"
iptables -A "$CHAIN" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -A "$CHAIN" -j DROP

# Traffic leaving the bridge for anywhere else (internet, metadata, other networks).
# DOCKER-USER is evaluated before Docker's own forwarding rules.
iptables -N DOCKER-USER 2>/dev/null || true
iptables -C DOCKER-USER -i "$BRIDGE" -j "$CHAIN" 2>/dev/null \
  || iptables -I DOCKER-USER 1 -i "$BRIDGE" -j "$CHAIN"
# Traffic from the bridge to the host itself.
iptables -C INPUT -i "$BRIDGE" -j "$CHAIN" 2>/dev/null \
  || iptables -I INPUT 1 -i "$BRIDGE" -j "$CHAIN"

echo "Firewall rules applied for $BRIDGE."

# 3. Optional: re-apply after every boot (iptables rules do not survive a reboot).
if [ "${1:-}" = "--install" ]; then
  script_path=$(readlink -f "$0")
  cat > /etc/systemd/system/cyberarena-lab-firewall.service <<EOF
[Unit]
Description=Isolate CTF challenge containers
After=docker.service
Requires=docker.service
PartOf=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/env bash $script_path

[Install]
WantedBy=multi-user.target docker.service
EOF
  systemctl daemon-reload
  systemctl enable cyberarena-lab-firewall.service >/dev/null
  echo "Installed cyberarena-lab-firewall.service (runs at boot)."
fi
