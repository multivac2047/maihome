#!/usr/bin/env bash
# MAI-HOME moving day, automated. Every requirement is checked by the script;
# a step only runs when the previous one passed.
#
# OLD server (SURF), everything from here in two commands
#   migrate.sh prepare --to USER@NEWHOST --admin-cidr RANGE
#                      # before the day: SSH key, server setup, checks, dress rehearsal
#   migrate.sh go --to USER@NEWHOST
#                      # moving day: old-go, then new-go on the new server over SSH
#
# Single steps, still available
#   migrate.sh old-check [--to USER@NEWHOST]     # any day: requirements only, changes nothing
#   migrate.sh old-go [--to USER@NEWHOST]        # moving day: gate, quiet, pack, verify, copy
#
# NEW server (TU/e)
#   bash migrate.sh new-check BUNDLE_DIR         # before or on the day: preflight + mail login + bundle
#   bash migrate.sh new-go    BUNDLE_DIR         # moving day: check, restore, watchdog, tests, report
#
# The passphrase is read from ~/bundle.pass (mode 600) or asked for once.
# Rollback is printed whenever a step fails after the old server was quieted.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." 2>/dev/null && pwd)"
BRANCH=feat/compose-migration
BOTHOST=bot.maihometools.com
PORTAL=https://maihometools.com
TARGET=/opt/maihome
PASSFILE_OLD=/data/maihomestorage/migration-bundles/.bundle-passphrase
fails=0
ok()   { printf '  \033[32mPASS\033[0m  %s\n' "$*"; }
bad()  { printf '  \033[31mFAIL\033[0m  %s\n' "$*"; fails=$((fails+1)); }
info() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
die()  { printf '\n\033[31mSTOPPED:\033[0m %s\n' "$*"; exit 1; }
envv() { grep -m1 "^$2=" "$1" 2>/dev/null | cut -d= -f2- | sed -E "s/^'(.*)'$/\1/; s/^\"(.*)\"$/\1/"; }

pw_policy() { # TU/e KI: at least 32 characters, a letter, a number and a special character
  python3 -c 'import sys,re; p=sys.stdin.read().rstrip("\n"); sys.exit(0 if len(p)>=32 and re.search("[A-Za-z]",p) and re.search("[0-9]",p) and re.search(r"[^A-Za-z0-9]",p) else 1)'
}

# ------------------------------------------------------------------ OLD server
old_check() {
  info "Requirements on the old server"
  cd "$ROOT" || die "project folder not found"
  [ "$(git branch --show-current)" = "$BRANCH" ] && ok "git branch $BRANCH" || bad "git branch is $(git branch --show-current), expected $BRANCH"
  [ -z "$(git status --porcelain)" ] && ok "git clean: every file moves with the bundle" || bad "uncommitted files would not move: $(git status --porcelain | head -3 | tr '\n' ' ')"
  [ -s "$PASSFILE_OLD" ] && ok "bundle passphrase file present" || bad "bundle passphrase file missing: $PASSFILE_OLD"
  local tp; tp=$(envv "$ROOT/compose/.env" TUE_SMTP_PASSWORD)
  if [ -z "$tp" ]; then bad "TUE_SMTP_PASSWORD empty in compose/.env (TU/e mail password)"
  elif printf '%s' "$tp" | pw_policy; then ok "TU/e mail password saved and meets TU/e policy (32+ chars, letter, number, special)"
  else bad "TU/e mail password does not meet TU/e policy (32+ chars, letter, number, special)"; fi
  unset tp
  [ -n "$(envv "$ROOT/compose/.env" PORTKEY_API_KEY)" ] && ok "Portkey key present (optional)" || ok "Portkey key not set (optional)"
  getent hosts "$BOTHOST" >/dev/null && ok "DNS $BOTHOST resolves (Cloudflare CNAME)" || bad "DNS $BOTHOST does not resolve; add the CNAME in Cloudflare"
  local free; free=$(df -BG --output=avail /data/maihomestorage | tail -1 | tr -dc 0-9)
  [ "${free:-0}" -ge 2 ] && ok "disk space for the bundle (${free}G free)" || bad "less than 2G free on /data/maihomestorage"
  if "$ROOT/deploy/scripts/status.sh" >/dev/null 2>&1; then ok "live system healthy (status.sh)"
  else bad "live system not healthy; run deploy/scripts/status.sh and fix first"; fi
  if [ -n "${NEWHOST:-}" ]; then
    ssh -o BatchMode=yes -o ConnectTimeout=10 "$NEWHOST" true 2>/dev/null && ok "SSH to $NEWHOST works without a password prompt" \
      || bad "SSH to $NEWHOST failed (set up an SSH key first: ssh-copy-id $NEWHOST)"
    ssh -o BatchMode=yes "$NEWHOST" "test -d /opt/maihome-bundles -a -w /opt/maihome-bundles" 2>/dev/null && ok "/opt/maihome-bundles writable on $NEWHOST" \
      || bad "/opt/maihome-bundles missing or not writable on $NEWHOST (run setup-host.sh there)"
  fi
  echo; [ $fails -eq 0 ] && echo "RESULT: old server ready" || { echo "RESULT: $fails requirement(s) not met"; return 1; }
}

old_go() {
  old_check || die "requirements not met; nothing was changed"
  info "1/4 Quiet the old server"
  "$ROOT/deploy/scripts/old-server.sh" stop || { "$ROOT/deploy/scripts/old-server.sh" start; die "could not quiet the old server; everything restarted"; }
  info "2/4 Pack the bundle"
  local log; log=$(mktemp)
  if ! "$ROOT/deploy/scripts/backup.sh" --legacy --passphrase-file "$PASSFILE_OLD" | tee "$log"; then
    echo "  backup failed; restarting the old server automatically"; "$ROOT/deploy/scripts/old-server.sh" start
    die "bundle could not be made; the old server is running again as before"
  fi
  local B; B=$(grep -oE '/data/maihomestorage/migration-bundles/maihome-bundle-[0-9TZ]+' "$log" | tail -1); rm -f "$log"
  [ -d "$B" ] || { "$ROOT/deploy/scripts/old-server.sh" start; die "bundle folder not found; old server restarted"; }
  info "3/4 Verify the bundle"
  (cd "$B" && sha256sum -c --quiet SHA256SUMS) && ok "checksums of $(basename "$B")" || { "$ROOT/deploy/scripts/old-server.sh" start; die "checksum error; old server restarted"; }
  info "4/4 Copy to the new server"
  if [ -n "${NEWHOST:-}" ]; then
    rsync -a --info=progress2 "$B" "$HERE/migrate.sh" "$NEWHOST:/opt/maihome-bundles/" || die "copy failed; the bundle is safe at $B. Copy it by hand, or roll back with: deploy/scripts/old-server.sh start"
    ok "copied to $NEWHOST:/opt/maihome-bundles/"
    echo; echo "NEXT on the new server:  bash /opt/maihome-bundles/migrate.sh new-go /opt/maihome-bundles/$(basename "$B")"
  else
    echo "Copy $B and $HERE/migrate.sh to /opt/maihome-bundles/ on the new server, then run there:"
    echo "  bash /opt/maihome-bundles/migrate.sh new-go /opt/maihome-bundles/$(basename "$B")"
  fi
  echo "ROLLBACK at any time on this server:  $ROOT/deploy/scripts/old-server.sh start"
  BUNDLE="$B"
}

# ------------------------------------------------------------------ OLD server, driving the new one
SURF_IP=203.0.113.10
send_pass() { ssh -o BatchMode=yes "$NEWHOST" 'umask 077; cat > ~/bundle.pass' < "$PASSFILE_OLD"; }

prepare() {
  [ -n "${NEWHOST:-}" ] || die "--to USER@NEWHOST is required"
  info "A SSH key to $NEWHOST"
  if ssh -o BatchMode=yes -o ConnectTimeout=10 "$NEWHOST" true 2>/dev/null; then ok "SSH key already works"
  else
    echo "  Type your password for $NEWHOST once."
    ssh-copy-id -o ConnectTimeout=10 "$NEWHOST" >/dev/null 2>&1 || die "could not reach $NEWHOST over SSH (is inbound 22 from $SURF_IP open? see NetworkRequest.md)"
    ok "SSH key installed"
  fi
  info "B Server setup (Docker, firewall, folders)"
  if ssh -o BatchMode=yes "$NEWHOST" 'command -v docker >/dev/null && docker info >/dev/null 2>&1 && test -w /opt/maihome-bundles -a -w /opt/maihome' 2>/dev/null; then
    ok "server already set up"
  else
    [ -n "${ADMINCIDR:-}" ] || die "server not set up yet; run again with --admin-cidr <TU/e range from IT>"
    echo "  Type your password on $NEWHOST when sudo asks."
    scp -q "$HERE/setup-host.sh" "$NEWHOST:setup-host.sh" \
      && ssh -t "$NEWHOST" "sudo bash ~/setup-host.sh --admin-cidr '$ADMINCIDR' --admin-cidr $SURF_IP/32 --rdp; rc=\$?; rm -f ~/setup-host.sh; exit \$rc" \
      || die "setup-host.sh failed on $NEWHOST (output above)"
    ok "server set up (SSH also allowed from $SURF_IP until moving day)"
  fi
  fails=0; old_check || die "old server requirements not met (above)"
  info "C Dress rehearsal (the live bot keeps running)"
  local log B rc; log=$(mktemp)
  "$ROOT/deploy/scripts/backup.sh" --legacy --passphrase-file "$PASSFILE_OLD" > "$log" 2>&1 || { tail -5 "$log"; rm -f "$log"; die "test bundle could not be made"; }
  B=$(grep -oE '/data/maihomestorage/migration-bundles/maihome-bundle-[0-9TZ]+' "$log" | tail -1); rm -f "$log"
  [ -d "$B" ] || die "test bundle folder not found"
  rsync -a "$B" "$HERE/migrate.sh" "$NEWHOST:/opt/maihome-bundles/" && send_pass || die "copy to $NEWHOST failed"
  ok "test bundle copied ($(du -sh "$B" | cut -f1))"
  ssh -t "$NEWHOST" "bash /opt/maihome-bundles/migrate.sh new-check /opt/maihome-bundles/$(basename "$B")"; rc=$?
  info "Clean up the rehearsal"
  ssh -o BatchMode=yes "$NEWHOST" "rm -rf /opt/maihome-bundles/$(basename "$B") ~/maihome-tools-$(basename "$B") ~/bundle.pass" && rm -rf "$B" && ok "test bundle removed on both servers"
  echo; [ $rc -eq 0 ] && echo "RESULT: ready for moving day. On the day run:  deploy/scripts/migrate.sh go --to $NEWHOST" \
    || { echo "RESULT: the new server is not ready yet (FAIL lines above). Nothing live was changed."; return 1; }
}

go() {
  [ -n "${NEWHOST:-}" ] || die "--to USER@NEWHOST is required"
  old_go
  [ -n "${BUNDLE:-}" ] || die "no bundle"
  send_pass || die "could not send the passphrase; on $NEWHOST run: bash /opt/maihome-bundles/migrate.sh new-go /opt/maihome-bundles/$(basename "$BUNDLE")"
  info "Continue on $NEWHOST"
  echo "  Type your password on $NEWHOST when sudo asks."
  # The SURF key is removed in the same session: new-go has just closed SSH from SURF, so a new one would be refused.
  local keys; keys=$(cat ~/.ssh/id_*.pub 2>/dev/null | awk '{print $2}' | tr '\n' ' ')
  if ssh -t "$NEWHOST" "bash /opt/maihome-bundles/migrate.sh new-go /opt/maihome-bundles/$(basename "$BUNDLE") && for k in $keys; do grep -vF \"\$k\" ~/.ssh/authorized_keys > ~/.ssh/ak.tmp; mv ~/.ssh/ak.tmp ~/.ssh/authorized_keys; done; chmod 600 ~/.ssh/authorized_keys; echo 'SSH key of the old server removed.'"; then
    echo; echo "Done. The old server stays quiet as a safety net. Roll back only if needed: $ROOT/deploy/scripts/old-server.sh start"
    return 0
  fi
  echo; read -r -p "The new server reported problems. Roll back to the old server now? [y/N] " a
  if [ "${a:-n}" = y ]; then
    ssh -t "$NEWHOST" "cd $TARGET/deploy 2>/dev/null && docker compose down; sudo systemctl disable --now maihome-watchdog.timer 2>/dev/null; rm -f ~/bundle.pass"
    "$ROOT/deploy/scripts/old-server.sh" start && echo "Rolled back. The old server runs as before."
  else
    echo "No rollback. Fix the FAIL lines, or roll back later with the commands printed above."
  fi
  return 1
}

# ------------------------------------------------------------------ NEW server
passfile() {
  if [ ! -s "$HOME/bundle.pass" ]; then
    install -m 600 /dev/null "$HOME/bundle.pass"
    read -r -s -p "Bundle passphrase: " P; echo; printf '%s' "$P" > "$HOME/bundle.pass"; unset P
  fi
  echo "$HOME/bundle.pass"
}

new_check() {
  local B="$1"; [ -d "$B" ] || die "bundle folder not found: $B"
  B="$(cd "$B" && pwd)"
  local PF; PF=$(passfile)
  info "Bundle"
  (cd "$B" && sha256sum -c --quiet SHA256SUMS) && ok "checksums" || bad "checksum error: copy the bundle again"
  gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$PF" -d "$B/env.gpg" >/dev/null 2>&1 && ok "passphrase opens the bundle" || bad "passphrase does not open the bundle"
  TOOLS="$HOME/maihome-tools-$(basename "$B")"
  if [ ! -d "$TOOLS" ]; then
    local tmp; tmp=$(mktemp -d /dev/shm/mh.XXXX)
    gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$PF" -d "$B/project.gitbundle.gpg" > "$tmp/p.bundle" 2>/dev/null \
      && git clone -q "$tmp/p.bundle" "$TOOLS" 2>/dev/null && git -C "$TOOLS" checkout -q "$BRANCH" 2>/dev/null; rm -rf "$tmp"
  fi
  [ -x "$TOOLS/deploy/scripts/restore.sh" ] && ok "project scripts unpacked to $TOOLS" || bad "could not unpack the project from the bundle"
  info "Server (preflight)"
  if [ -f "$TOOLS/deploy/scripts/preflight.sh" ]; then
    bash "$TOOLS/deploy/scripts/preflight.sh" | sed 's/^/  /'; [ "${PIPESTATUS[0]}" -eq 0 ] && ok "preflight" || bad "preflight found problems (lines above)"
  else bad "preflight.sh not in this bundle (bundle made before 2026-11-25); make a new bundle"; fi
  [ -z "$(ls -A "$TARGET" 2>/dev/null)" ] && ok "$TARGET is empty" || bad "$TARGET is not empty (an earlier restore?)"
  getent hosts "$BOTHOST" >/dev/null && ok "DNS $BOTHOST resolves" || bad "DNS $BOTHOST does not resolve"
  info "TU/e mail login (smtp.tue.nl, password from the bundle; nothing is sent)"
  gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$PF" -d "$B/env.gpg" 2>/dev/null | python3 -c '
import sys, smtplib, ssl, re
env = dict(l.split("=", 1) for l in sys.stdin.read().splitlines() if "=" in l and not l.startswith("#"))
pw = re.sub(r"^([\x27\"])(.*)\1$", r"\2", env.get("TUE_SMTP_PASSWORD", "").strip())
if not pw: print("FAIL|TUE_SMTP_PASSWORD empty in the bundle"); sys.exit()
try:
    s = smtplib.SMTP("smtp.tue.nl", 587, timeout=20); s.ehlo(); s.starttls(context=ssl.create_default_context()); s.ehlo()
    s.login("service-account@university.example", pw); s.quit(); print("PASS|login as service-account@university.example accepted")
except smtplib.SMTPAuthenticationError: print("FAIL|login refused: wrong or still the initial password; change it (KI 8221), update TUE_SMTP_PASSWORD on the old server, make a new bundle")
except Exception as e: print(f"FAIL|smtp.tue.nl not usable: {e}")' > "$TOOLS.mailcheck" 2>&1
  local r m; IFS='|' read -r r m < "$TOOLS.mailcheck"; rm -f "$TOOLS.mailcheck"
  if [ "$r" = PASS ]; then ok "$m"; else bad "${m:-mail check did not run}"; fi
  echo; [ $fails -eq 0 ] && echo "RESULT: new server and bundle ready" || { echo "RESULT: $fails requirement(s) not met"; return 1; }
}

new_go() {
  local B="$1"
  new_check "$B" || die "requirements not met; nothing was installed. The old server can be restarted with old-server.sh start"
  B="$(cd "$B" && pwd)"
  rollback() { printf '\n\033[31mROLLBACK\033[0m\n  new server: cd %s/deploy && docker compose down; sudo systemctl disable --now maihome-watchdog.timer\n  old server: /data/maihomestorage/maihome/deploy/scripts/old-server.sh start\n' "$TARGET"; }
  info "1/5 Restore"
  "$TOOLS/deploy/scripts/restore.sh" "$B" --passphrase-file "$HOME/bundle.pass" --target "$TARGET" --bot-hostname "$BOTHOST" --keep-tunnel \
    || { rollback; die "restore failed (output above)"; }
  info "2/5 Automatic checks and recovery"
  sudo "$TARGET/deploy/scripts/install-watchdog.sh" >/dev/null && ok "watchdog installed (every 5 minutes)" || bad "watchdog not installed"
  info "3/5 Test e-mail from service-account@university.example"
  sudo python3 "$TARGET/scripts/watchdog.py" --test-mail | grep -q "mailed" && ok "test e-mail sent; check your inbox" || bad "test e-mail failed"
  info "4/5 Telegram webhook moves to $BOTHOST"
  local tok i url="" pend=0; tok=$(envv "$TARGET/deploy/.env" TELEGRAM_BOT_TOKEN)
  for i in $(seq 1 36); do
    read -r url pend < <(curl -s -m 10 "https://api.telegram.org/bot$tok/getWebhookInfo" | python3 -c 'import sys,json; r=json.load(sys.stdin).get("result",{}); print(r.get("url","-").split("/webhook")[0] or "-", r.get("pending_update_count",0))')
    [[ "$url" == *"$BOTHOST"* ]] && break; sleep 5
  done; unset tok
  [[ "$url" == *"$BOTHOST"* ]] && ok "webhook on $url, $pend message(s) waiting (being delivered now)" || bad "webhook still on ${url:-unknown} after 3 minutes"
  info "5/5 Full status"
  "$TARGET/deploy/scripts/status.sh" | sed 's/^/  /'; [ "${PIPESTATUS[0]}" -eq 0 ] && ok "status healthy" || bad "status reports failures (above)"
  [ "$(curl -s -o /dev/null -m 15 -w '%{http_code}' -A maihome-migrate "$PORTAL/")" = 200 ] && ok "portal $PORTAL" || bad "portal $PORTAL not answering"
  echo
  if [ $fails -eq 0 ]; then
    echo "MIGRATION COMPLETE. Last manual checks: send the bot a text and a voice message; log in to the portal; request a password reset."
    rm -f "$HOME/bundle.pass" && echo "Passphrase file removed."
    # Leave nothing behind that the running platform does not need.
    rm -rf "$TOOLS" "$B" /opt/maihome-bundles/migrate.sh && echo "Bundle copy and unpacked tools removed (the old server keeps its own until it is deleted)."
    chmod 755 "$TARGET" && echo "$TARGET writable by its owner only."
    sudo ufw delete allow from 203.0.113.10 to any port 22 proto tcp >/dev/null 2>&1 && echo "SSH from the old SURF server closed again."
  else
    echo "MIGRATION FINISHED WITH $fails PROBLEM(S). Fix them, or roll back:"; rollback; exit 1
  fi
}

cmd="${1:-}"; [ $# -gt 0 ] && shift
NEWHOST=""; ADMINCIDR=""
case "$cmd" in old-check|old-go|prepare|go)
  while [ $# -gt 0 ]; do
    case "$1" in --to) NEWHOST="$2"; shift 2 ;; --admin-cidr) ADMINCIDR="$2"; shift 2 ;; *) die "unknown argument $1" ;; esac
  done ;;
esac
case "$cmd" in
  prepare)   prepare ;;
  go)        go ;;
  old-check) old_check ;;
  old-go)    old_go ;;
  new-check) new_check "${1:?bundle folder}" ;;
  new-go)    new_go "${1:?bundle folder}" ;;
  *) sed -n '2,20p' "$0"; exit 2 ;;
esac
