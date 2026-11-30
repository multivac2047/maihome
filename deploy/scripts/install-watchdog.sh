#!/usr/bin/env bash
# Install the MAI-HOME watchdog as a systemd timer (every 5 minutes, also after boot).
#
#   sudo deploy/scripts/install-watchdog.sh            # install or update
#   sudo deploy/scripts/install-watchdog.sh --remove   # uninstall
#
# Pause automatic recovery during planned maintenance:
#   touch <project>/logs/watchdog/MAINTENANCE   ... work ...   rm <project>/logs/watchdog/MAINTENANCE
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

if [ "${1:-}" = "--remove" ]; then
  systemctl disable --now maihome-watchdog.timer 2>/dev/null || true
  rm -f /etc/systemd/system/maihome-watchdog.{service,timer}
  systemctl daemon-reload
  echo "watchdog removed"; exit 0
fi

cat > /etc/systemd/system/maihome-watchdog.service <<EOF
[Unit]
Description=MAI-HOME watchdog: check, recover, alert
Documentation=file://$ROOT/scripts/watchdog.py
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 $ROOT/scripts/watchdog.py
TimeoutStartSec=20min
Nice=5
# exit 1 means "something failed"; that is a result, not a unit failure
SuccessExitStatus=1
EOF

cat > /etc/systemd/system/maihome-watchdog.timer <<EOF
[Unit]
Description=Run the MAI-HOME watchdog every 5 minutes

[Timer]
OnBootSec=4min
OnUnitActiveSec=5min
AccuracySec=30s
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now maihome-watchdog.timer
systemctl list-timers --no-pager maihome-watchdog.timer
echo "Installed. Log: $ROOT/logs/watchdog/watchdog.log"
