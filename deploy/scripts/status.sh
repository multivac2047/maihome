#!/usr/bin/env bash
# One-command health check for MAI-HOME. Read only: changes nothing.
#
#   deploy/scripts/status.sh            # works on the SURF host and on the new server
#
# Prints OK / WARN / FAIL per check and exits non-zero if anything failed.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ENVF="$ROOT/deploy/.env"; [ -f "$ENVF" ] || ENVF="$ROOT/compose/.env"
fail=0; warn=0
ok()   { printf '  \033[32mOK\033[0m    %s\n' "$*"; }
wn()   { printf '  \033[33mWARN\033[0m  %s\n' "$*"; warn=$((warn+1)); }
bad()  { printf '  \033[31mFAIL\033[0m  %s\n' "$*"; fail=$((fail+1)); }
envv() { grep -E "^$1=" "$ENVF" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"'"'"' \r'; }
http() { curl -s -o /dev/null -m 10 -w '%{http_code}' "$1"; }

echo "MAI-HOME status  $(date '+%F %T %Z')  host $(hostname)"

echo "Containers"
mapfile -t C < <(docker ps -a --format '{{.Names}}' | grep -E '^(maihome|rehearsal)-' | grep -v '^rehearsal-')
[ ${#C[@]} -gt 0 ] || bad "no maihome containers found"
for c in "${C[@]}"; do
  s=$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}} {{.HostConfig.RestartPolicy.Name}}' "$c")
  read -r state health policy <<<"$s"
  if [ "$state" != running ]; then bad "$c is $state"
  elif [ "$health" = unhealthy ]; then bad "$c unhealthy"
  elif [ "$policy" = no ]; then wn "$c running but has no restart policy"
  else ok "$c $state${health:+ ($health)}, restart=$policy"; fi
done

echo "Endpoints"
[ "$(http http://127.0.0.1:5678/healthz)" = 200 ] && ok "n8n /healthz" || bad "n8n /healthz"
code=$(http http://172.18.0.1:8099/rails/health); [ "$code" = 200 ] || code=$(docker exec maihome-rails curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8099/rails/health 2>/dev/null)
[ "$code" = 200 ] && ok "guardrail /rails/health" || bad "guardrail /rails/health ($code)"
code=$(http http://127.0.0.1:8088/api/meta/auth-policy); [ "$code" = 200 ] || code=$(http http://127.0.0.1:8090/api/meta/auth-policy)
[ "$code" = 200 ] && ok "portal API" || bad "portal API ($code)"
[ "$(http https://maihometools.com/)" = 200 ] && ok "https://maihometools.com" || bad "https://maihometools.com"

echo "Telegram webhook"
tok=$(envv TELEGRAM_BOT_TOKEN)
if [ -n "$tok" ]; then
  curl -s -m 10 "https://api.telegram.org/bot$tok/getWebhookInfo" | python3 -c '
import sys, json, re, time
r = json.load(sys.stdin).get("result", {})
url = re.sub(r"/webhook/.*", "/webhook/<id>", r.get("url", ""))
p, e, d = r.get("pending_update_count", 0), r.get("last_error_message"), r.get("last_error_date") or 0
recent = e and time.time() - d < 3600
nw = "no webhook set"
print(("FAIL" if not url else "WARN" if recent or p > 20 else "OK") + "|" + f"{url or nw}, pending {p}" + (f", last error: {e}" if e else ""))' |
  cat > /tmp/.maihome-status-webhook.$$
  IFS='|' read -r lvl msg < /tmp/.maihome-status-webhook.$$; rm -f /tmp/.maihome-status-webhook.$$
  case $lvl in OK) ok "$msg";; WARN) wn "$msg";; *) bad "${msg:-webhook check failed}";; esac
else wn "TELEGRAM_BOT_TOKEN not found in $ENVF"; fi
unset tok

echo "Scheduled work"
dir=$(ls -d "$ROOT"/backups/db 2>/dev/null || echo "")
if [ -z "$dir" ]; then dir=$(docker exec maihome-jobs ls -d /data/maihomestorage/maihome/backups/db 2>/dev/null && echo "(in jobs container)"); fi
newest=$(find "$ROOT/backups/db" -name '*.gpg' -type f -printf '%T@\n' 2>/dev/null | sort -n | tail -1)
if [ -n "$newest" ]; then
  age=$(( ( $(date +%s) - ${newest%.*} ) / 3600 ))
  [ "$age" -le 13 ] && ok "last encrypted backup ${age}h ago" || bad "last encrypted backup ${age}h ago (expected every 12h)"
else
  docker logs --since 13h maihome-jobs 2>&1 | grep -q 'Backup complete' && ok "backup ran in the jobs container in the last 13h" || wn "no backup found in the last 13h"
fi
if crontab -l 2>/dev/null | grep -q backup_db.sh; then ok "host crontab: backup, attack alert, backup e-mail"
elif docker ps --format '{{.Names}}' | grep -q '^maihome-jobs$'; then ok "jobs container runs the schedule (supercronic)"
else bad "no backup schedule found"; fi
if systemctl is-enabled --quiet maihome-erasure-drain.timer 2>/dev/null; then
  [ "$(systemctl show maihome-erasure-drain.service -p Result --value)" = success ] && ok "erasure drain timer, last run success" || bad "erasure drain last run failed"
elif docker ps --format '{{.Names}}' | grep -q '^maihome-jobs$'; then ok "erasure drain in the jobs container"
else bad "erasure drain not scheduled"; fi

echo "Watchdog"
if systemctl is-enabled --quiet maihome-watchdog.timer 2>/dev/null; then
  last=$(tail -1 "$ROOT/logs/watchdog/watchdog.log" 2>/dev/null)
  ok "watchdog timer active (every 5 min); last: ${last:-no runs yet}"
  [ -f "$ROOT/logs/watchdog/MAINTENANCE" ] && wn "watchdog in maintenance mode (no automatic recovery)"
  [ -s "$ROOT/logs/watchdog/UNSENT_ALERTS.txt" ] && bad "watchdog alerts could NOT be e-mailed: read logs/watchdog/UNSENT_ALERTS.txt, then delete it"
else wn "watchdog not installed (sudo deploy/scripts/install-watchdog.sh)"; fi

echo "Host"
for u in docker cloudflared; do systemctl is-active --quiet "$u" 2>/dev/null && ok "$u service active" || { [ "$u" = cloudflared ] && docker ps --format '{{.Names}}' | grep -q cloudflared && ok "cloudflared container" || bad "$u not active"; }; done
while read -r use mnt; do p=${use%\%}; [ "$p" -lt 85 ] && ok "disk $mnt ${use} used" || wn "disk $mnt ${use} used"; done < <(df --output=pcent,target / /data/maihomestorage 2>/dev/null | tail -n +2 | sort -u)
[ -f /var/run/reboot-required ] && wn "system restart required (kernel or library updates)" || ok "no restart required"
n=$(apt list --upgradable 2>/dev/null | grep -c upgradable); [ "$n" -eq 0 ] && ok "no pending package updates" || wn "$n package updates pending"

echo
if [ $fail -gt 0 ]; then echo "RESULT: $fail failed, $warn warnings"; exit 1
elif [ $warn -gt 0 ]; then echo "RESULT: healthy, $warn warnings"; else echo "RESULT: all healthy"; fi
