#!/usr/bin/env bash
# Quiet or revive the OLD (SURF) server around moving day.
#
#   deploy/scripts/old-server.sh stop     # moving day, step 1
#   deploy/scripts/old-server.sh start    # rollback: everything back as before
#   deploy/scripts/old-server.sh status   # read only
#
# stop  pauses the watchdog first (otherwise it would restart what we stop),
#       stops and disables the bot, tunnel, portal API, guardrail, erasure timer
#       and watchdog timer, and comments out the MAI-HOME cron lines (backups,
#       attack alert, Gmail backup e-mail). Databases keep running so the
#       migration bundle can still be made. Nothing is deleted.
# start reverses every step.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CRONMARK="#MAIHOME-PAUSED# "
SYS_UNITS=(maihome-watchdog.timer cloudflared maihome-portal-api maihome-erasure-drain.timer)
uctl() { systemctl --user "$@"; }

status() {
  echo "containers:"; docker ps -a --format '  {{.Names}}\t{{.Status}}' | grep maihome-
  echo "system units:"; for u in "${SYS_UNITS[@]}"; do printf '  %-30s %s / %s\n' "$u" "$(systemctl is-active "$u")" "$(systemctl is-enabled "$u" 2>/dev/null)"; done
  printf '  %-30s %s / %s\n' "maihome-rails (user)" "$(uctl is-active maihome-rails)" "$(uctl is-enabled maihome-rails 2>/dev/null)"
  echo "cron (MAI-HOME lines):"; crontab -l 2>/dev/null | grep -E 'maihome' | sed 's/^/  /'
  [ -f "$ROOT/logs/watchdog/MAINTENANCE" ] && echo "watchdog: MAINTENANCE file present" || echo "watchdog: no MAINTENANCE file"
}

stop() {
  echo "[1] pause the watchdog"
  mkdir -p "$ROOT/logs/watchdog" && sudo touch "$ROOT/logs/watchdog/MAINTENANCE"
  sudo systemctl disable --now maihome-watchdog.timer 2>/dev/null
  echo "[2] stop the bot (Telegram queues messages meanwhile)"
  docker update --restart=no maihome-n8n >/dev/null && docker stop maihome-n8n
  echo "[3] stop and disable tunnel, portal API, erasure timer"
  sudo systemctl disable --now cloudflared maihome-portal-api maihome-erasure-drain.timer
  echo "[4] stop and disable the guardrail (user unit)"
  uctl disable --now maihome-rails
  echo "[5] pause MAI-HOME cron jobs (backups, attack alert, Gmail backup e-mail)"
  crontab -l > "$ROOT/logs/watchdog/crontab.before-move.txt"
  crontab -l | sed -E "/maihome/ s/^([^#])/${CRONMARK}\1/" | crontab -
  echo; status
  echo; echo "Old server is quiet. Databases still run for the bundle. Next: deploy/scripts/backup.sh --legacy ..."
}

start() {
  echo "[1] cron jobs back"
  crontab -l | sed -E "s/^${CRONMARK}//" | crontab -
  echo "[2] guardrail"
  uctl enable --now maihome-rails
  echo "[3] tunnel, portal API, erasure timer"
  sudo systemctl enable --now cloudflared maihome-portal-api maihome-erasure-drain.timer
  echo "[4] bot (re-registers the Telegram webhook on this server)"
  docker update --restart=unless-stopped maihome-n8n >/dev/null && docker start maihome-n8n
  echo "[5] watchdog"
  sudo rm -f "$ROOT/logs/watchdog/MAINTENANCE"
  sudo systemctl enable --now maihome-watchdog.timer
  echo; status
}

case "${1:-}" in
  stop) stop ;; start) start ;; status) status ;;
  *) sed -n '2,16p' "$0"; exit 2 ;;
esac
