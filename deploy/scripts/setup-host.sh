#!/usr/bin/env bash
# Prepare a fresh Ubuntu 22.04 or 24.04 server for MAI-HOME. Run as root once.
#
#   sudo ./setup-host.sh --admin-cidr 131.155.0.0/16 [--user maihome] [--direct] [--rdp]
#                        [--docker-pool 10.201.0.0/16] [--data-root /srv/docker]
#
#   --admin-cidr   who may reach SSH (22/tcp). Repeatable. Required.
#   --direct       also open 80/443 (only if Cloudflare Tunnel is NOT allowed).
#   --rdp          also allow remote desktop (3389/tcp) from the admin CIDRs.
#   --docker-pool  address pool for Docker networks, if the default 172.17-31
#                  ranges collide with the university network (ask IT).
#   --data-root    put Docker's data (volumes, images) on a separate disk.
#   --operator     admin login that runs migrate.sh (default: the sudo caller).
#                  Gets docker access and owns /opt/maihome and /opt/maihome-bundles.
#
# Installs only Docker Engine + Compose plugin from Docker's apt repository,
# plus ufw and unattended-upgrades. Nothing else of the platform touches the host.
set -euo pipefail

SVC_USER=maihome; DIRECT=0; RDP=0; POOL=""; DATAROOT=""; CIDRS=(); OPERATOR="${SUDO_USER:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    --admin-cidr) CIDRS+=("$2"); shift 2 ;;
    --user) SVC_USER="$2"; shift 2 ;;
    --operator) OPERATOR="$2"; shift 2 ;;
    --direct) DIRECT=1; shift ;;
    --rdp) RDP=1; shift ;;
    --docker-pool) POOL="$2"; shift 2 ;;
    --data-root) DATAROOT="$2"; shift 2 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown argument $1" >&2; exit 2 ;;
  esac
done
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
[ ${#CIDRS[@]} -gt 0 ] || { echo "--admin-cidr is required (never open SSH to the world by accident)" >&2; exit 2; }
. /etc/os-release
case "$VERSION_CODENAME" in jammy|noble) ;; *) echo "untested on $PRETTY_NAME" >&2 ;; esac

echo "[1] base packages, time zone, automatic security updates, fail2ban"
apt-get update -q
apt-get install -y -q ca-certificates curl gnupg ufw unattended-upgrades git fail2ban
systemctl enable --now fail2ban            # default sshd jail, as on the SURF server
timedatectl set-timezone Europe/Amsterdam
timedatectl set-ntp true
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "[2] Docker Engine + Compose plugin (official repository)"
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update -q
apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

python3 - "$POOL" "$DATAROOT" <<'PY'
import json, sys
pool, root = sys.argv[1:]
cfg = {"log-driver": "json-file", "log-opts": {"max-size": "50m", "max-file": "3"},
       "live-restore": True}
if pool: cfg["default-address-pools"] = [{"base": pool, "size": 24}]
if root: cfg["data-root"] = root
open("/etc/docker/daemon.json", "w").write(json.dumps(cfg, indent=2) + "\n")
PY
systemctl enable docker containerd
systemctl restart docker

echo "[3] service user $SVC_USER"
id "$SVC_USER" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$SVC_USER"
usermod -aG docker "$SVC_USER"
if [ -n "$OPERATOR" ] && [ "$OPERATOR" != root ]; then
  # The admin who runs migrate.sh receives the bundle and restores into /opt/maihome.
  usermod -aG docker,"$SVC_USER" "$OPERATOR"
  install -d -o "$OPERATOR" -g "$SVC_USER" -m 2770 /opt/maihome-bundles /opt/maihome
else
  install -d -o "$SVC_USER" -g "$SVC_USER" -m 0750 /opt/maihome-bundles
fi

echo "[4] firewall"
ufw --force reset >/dev/null
ufw default deny incoming
ufw default allow outgoing
for c in "${CIDRS[@]}"; do
  ufw allow from "$c" to any port 22 proto tcp comment 'SSH admin'
  if [ "$RDP" = 1 ]; then ufw allow from "$c" to any port 3389 proto tcp comment 'RDP admin'; fi
done
if [ "$DIRECT" = 1 ]; then
  ufw allow 80/tcp comment 'HTTP (redirect only)'
  ufw allow 443/tcp comment 'HTTPS'
fi
ufw --force enable
ufw status verbose

echo "[5] check"
docker version --format 'docker {{.Server.Version}}'
docker compose version
echo "Done. Next: copy the bundle to /opt/maihome-bundles as $SVC_USER and run deploy/scripts/restore.sh"
