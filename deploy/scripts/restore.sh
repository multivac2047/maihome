#!/usr/bin/env bash
# MAI-HOME restore from a migration bundle onto a server that has only Docker.
#
#   restore.sh BUNDLE_DIR --passphrase-file FILE [--target DIR]
#              [--rehearsal [--test-bot-token-file FILE]] [--bot-hostname HOST]
#              [--cf-token-file FILE | --keep-tunnel] [--keep-gmail] [--set KEY=VALUE ...]
#
# E-mail: by default the TU/e relay (KI 5227, ADR-012) is configured, smtp.tue.nl:587
# STARTTLS as service-account@university.example, with the password carried in the bundle as
# TUE_SMTP_PASSWORD. Gmail is not used. --keep-gmail keeps the old Gmail settings
# (only for a server outside the TU/e network). --tue-mail is accepted as a no-op.
#
# --keep-tunnel reuses the tunnel token from the bundle (simple route: the same
# tunnel moves to this server). Stop cloudflared on the old server FIRST.
#
# cloudflared starts only when --cf-token-file is given. The bundle carries the
# OLD server's tunnel token; a second connector on that tunnel would split live
# traffic between the two servers, so it is never started from the bundle.
#
# Production restore (new server):
#   restore.sh /srv/bundles/maihome-bundle-<ts> --passphrase-file ~/bundle.pass \
#              --target /opt/maihome --bot-hostname bot.maihometools.com
#
# Rehearsal (any server, even beside production): separate project name,
# container prefix and loopback ports, no cloudflared, no scheduled jobs, and
# NO internet egress at all. With --test-bot-token-file the Telegram
# credentials and TELEGRAM_BOT_TOKEN are replaced by the test bot before n8n
# first starts, and only then is egress opened.
#
# Order: checksums -> decrypt -> project -> images -> databases -> volumes ->
# workflow host fix -> start -> verify against MANIFEST.txt. Stops at the
# first failed check.
set -euo pipefail

BUNDLE=""; PASSFILE=""; TARGET=/opt/maihome; REHEARSAL=0; TESTBOT=""; BOTHOST=""; CFTOKEN=""; KEEPTUN=0; TUEMAIL=1; SETS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --passphrase-file) PASSFILE="$2"; shift 2 ;;
    --target) TARGET="$2"; shift 2 ;;
    --rehearsal) REHEARSAL=1; shift ;;
    --test-bot-token-file) TESTBOT="$2"; shift 2 ;;
    --bot-hostname) BOTHOST="$2"; shift 2 ;;
    --cf-token-file) CFTOKEN="$2"; shift 2 ;;
    --set) SETS+=("$2"); shift 2 ;;
    --keep-tunnel) KEEPTUN=1; shift ;;
    --tue-mail) TUEMAIL=1; shift ;;
    --keep-gmail) TUEMAIL=0; shift ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
    -*) echo "unknown option $1" >&2; exit 2 ;;
    *) BUNDLE="$(cd "$1" && pwd)"; shift ;;
  esac
done
[ -d "$BUNDLE" ] || { echo "bundle directory required" >&2; exit 2; }
[ -s "$PASSFILE" ] || { echo "--passphrase-file required" >&2; exit 2; }
[ -z "$TESTBOT" ] || [ "$REHEARSAL" = 1 ] || { echo "--test-bot-token-file only with --rehearsal" >&2; exit 2; }
[ -n "$(ls -A "$TARGET" 2>/dev/null)" ] && { echo "$TARGET exists and is not empty" >&2; exit 2; }

step() { printf '\n[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
dec()  { gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$PASSFILE" -d "$BUNDLE/$1"; }
setenv() { # setenv KEY VALUE  (replace or append in deploy/.env)
  local f="$TARGET/deploy/.env"
  if grep -q "^$1=" "$f"; then
    python3 - "$f" "$1" "$2" <<'PY'
import sys; f,k,v=sys.argv[1:]
lines=open(f).read().splitlines()
open(f,"w").write("\n".join(f"{k}={v}" if l.startswith(k+"=") else l for l in lines)+"\n")
PY
  else printf '%s=%s\n' "$1" "$2" >> "$f"; fi; }
manifest() { grep -m1 "^$1=" "$BUNDLE/MANIFEST.txt" | cut -d= -f2-; }

step "1 verify checksums"
( cd "$BUNDLE" && sha256sum -c SHA256SUMS )

step "2 project from git bundle -> $TARGET"
umask 077
TMPB=$(mktemp -d /dev/shm/maihome-restore.XXXX); trap 'rm -rf "$TMPB"' EXIT
dec project.gitbundle.gpg > "$TMPB/project.gitbundle"
git bundle list-heads "$TMPB/project.gitbundle" >/dev/null   # verify needs a repo on git 2.34
git clone -q "$TMPB/project.gitbundle" "$TARGET"
git -C "$TARGET" checkout -q "$(manifest git_branch)"
[ "$(git -C "$TARGET" rev-parse HEAD)" = "$(manifest git_head)" ] || { echo "HEAD differs from MANIFEST git_head" >&2; exit 1; }
umask 022

step "3 .env"
dec env.gpg > "$TARGET/deploy/.env"; chmod 600 "$TARGET/deploy/.env"
[ -n "$BOTHOST" ] && setenv BOT_HOSTNAME "$BOTHOST"
COMPOSE=(docker compose --project-directory "$TARGET/deploy" -f "$TARGET/deploy/compose.yaml")
if [ "$REHEARSAL" = 1 ]; then
  setenv COMPOSE_PROJECT_NAME maihome-rehearsal
  setenv STACK_PREFIX rehearsal
  setenv JOBS_DISABLED 1
  setenv N8N_ADMIN_PORT 15678
  setenv PROXY_ADMIN_PORT 18090
  setenv BOT_HOSTNAME "${BOTHOST:-rehearsal.invalid}"
  [ -n "$TESTBOT" ] || [ -z "$CFTOKEN" ] || { echo "a tunnel in rehearsal needs --test-bot-token-file" >&2; exit 2; }
  COMPOSE+=(-f "$TARGET/deploy/compose.rehearsal.yaml")
fi
if [ -n "$CFTOKEN" ]; then
  setenv CF_TUNNEL_TOKEN "$(cat "$CFTOKEN")"; setenv COMPOSE_PROFILES tunnel
elif [ "$KEEPTUN" = 1 ] && [ "$REHEARSAL" = 0 ]; then
  setenv COMPOSE_PROFILES tunnel
  echo "  --keep-tunnel: using the bundle's tunnel. cloudflared on the old server must be stopped."
else
  setenv COMPOSE_PROFILES ""
  echo "  no --cf-token-file: cloudflared will NOT start (set CF_TUNNEL_TOKEN + COMPOSE_PROFILES=tunnel later)"
fi
if [ "$TUEMAIL" = 1 ]; then
  TP=$(grep -m1 '^TUE_SMTP_PASSWORD=' "$TARGET/deploy/.env" | cut -d= -f2-); TP=${TP#\'}; TP=${TP%\'}; TP=${TP#\"}; TP=${TP%\"}
  [ -n "$TP" ] || { echo "TU/e mail: TUE_SMTP_PASSWORD is empty in the bundle. Fill it in compose/.env and make a new bundle, or pass --keep-gmail" >&2; exit 1; }
  case "$TP" in *"'"*) echo "--tue-mail: password contains a single quote; set SMTP_PASSWORD by hand" >&2; exit 1 ;; esac
  setenv SMTP_HOST smtp.tue.nl; setenv SMTP_PORT 587
  setenv SMTP_USER service-account@university.example; setenv SMTP_FROM_EMAIL service-account@university.example
  setenv SMTP_PASSWORD "'$TP'"   # single quotes: compose reads $ and # literally
  unset TP
  setenv TUE_SMTP_PASSWORD ""   # now held only in SMTP_PASSWORD
  echo "  e-mail: TU/e relay smtp.tue.nl:587 as service-account@university.example (Gmail not used)"
fi
[ "$TUEMAIL" = 1 ] || echo "  e-mail: --keep-gmail, old Gmail settings kept"
for kv in "${SETS[@]}"; do setenv "${kv%%=*}" "${kv#*=}"; done
grep -q '^BOT_HOSTNAME=[^ #]' "$TARGET/deploy/.env" || { echo "BOT_HOSTNAME is empty; pass --bot-hostname" >&2; exit 1; }
PROJECT=$("${COMPOSE[@]}" config --format json | python3 -c 'import json,sys;print(json.load(sys.stdin)["name"])')
PFX=$(grep -m1 '^STACK_PREFIX=' "$TARGET/deploy/.env" | cut -d= -f2 | cut -d' ' -f1)
echo "  project=$PROJECT prefix=$PFX rehearsal=$REHEARSAL"

step "4 build images"
"${COMPOSE[@]}" build --pull -q
"${COMPOSE[@]}" pull -q --ignore-buildable

step "5 databases"
"${COMPOSE[@]}" up -d --wait postgres portal-db
dec postgres.tar.gpg | tar -C "$TMPB" -xf -
PG="$PFX-postgres"; PDB="$PFX-portal-db"
PPASS=$(grep -m1 '^PORTAL_DB_SUPERPASS=' "$TARGET/deploy/.env" | cut -d= -f2-)
# Role globals: the superusers already exist (created by the image), so their
# CREATE ROLE lines fail harmlessly; ALTER ROLE then restores the same hashes.
docker exec -i "$PG" psql -U maihome -X -q -d postgres < "$TMPB/globals_main.sql" 2>&1 | grep -v 'already exists' || true
# The image created empty maihome / maihome_portal at init; drop them so every
# database is recreated from its dump with original owner, encoding and ACLs.
docker exec "$PG" dropdb -U maihome maihome
docker exec -i "$PG" pg_restore -U maihome --exit-on-error --create -d postgres < "$TMPB/maihome.dump"
docker exec -i "$PG" pg_restore -U maihome --exit-on-error --create -d postgres < "$TMPB/maihome_data.dump"
docker exec -i -e PGPASSWORD="$PPASS" "$PDB" psql -h 127.0.0.1 -U portal_owner -X -q -d postgres < "$TMPB/globals_portal.sql" 2>&1 | grep -v 'already exists' || true
docker exec -e PGPASSWORD="$PPASS" "$PDB" dropdb -h 127.0.0.1 -U portal_owner maihome_portal
docker exec -i -e PGPASSWORD="$PPASS" "$PDB" pg_restore -h 127.0.0.1 -U portal_owner --exit-on-error --create -d postgres < "$TMPB/maihome_portal.dump"
rm -f "$TMPB"/*.dump "$TMPB"/*.sql

step "6 volumes"
"${COMPOSE[@]}" up --no-start n8n jobs
PYIMG=$("${COMPOSE[@]}" config --images | grep '/python:' | head -1)
into() { docker run --rm -i -v "${PROJECT}_$1:/dst" --entrypoint /bin/sh "$PYIMG" -c "tar -C /dst --numeric-owner -x${2:-}f -"; }
dec n8n.tar.gz.gpg | into n8n_data z
dec files.tar.gz.gpg | tar -C "$TMPB" -xzf -
tar -C "$TMPB/n8n-binary" -cf - . | into n8n_binary
tar -C "$TMPB/logs"       -cf - . | into logs
tar -C "$TMPB/backups-db" -cf - . | into backups
[ -d "$TMPB/archive" ] && tar -C "$TMPB/archive" -cf - . | into archive
rm -rf "$TMPB/n8n-binary" "$TMPB/logs" "$TMPB/backups-db" "$TMPB/archive"
docker run --rm -v "${PROJECT}_n8n_data:/a" -v "${PROJECT}_n8n_binary:/b" --entrypoint /bin/sh "$PYIMG" -c 'chown -R 1000:1000 /a /b'

step "7 workflow: guardrail host"
# Live n8n calls the rails on the SURF docker-bridge gateway (172.18.0.1:8099).
# In this stack the rails are the `rails` service. Both the editable workflow
# and its published version (workflow_history) are rewritten.
for t in workflow_entity workflow_history; do
  docker exec "$PG" psql -U maihome -XAt -d maihome -c \
    "UPDATE $t SET nodes = replace(nodes::text, 'http://172.18.0.1:8099', 'http://rails:8099')::json
      WHERE nodes::text LIKE '%172.18.0.1:8099%' RETURNING '  $t updated';"
done

if [ -n "$TESTBOT" ]; then
  step "7b rehearsal: swap every Telegram credential to the test bot (before n8n first runs)"
  TB=$(cat "$TESTBOT")
  setenv TELEGRAM_BOT_TOKEN "$TB"
  "${COMPOSE[@]}" run --rm --no-deps -T -e TB="$TB" --entrypoint /bin/sh n8n -c '
    set -e; umask 077; f=$(mktemp)
    n8n export:credentials --all --decrypted --output="$f" >/dev/null
    node -e "const fs=require(\"fs\");const f=process.argv[1];const c=JSON.parse(fs.readFileSync(f));let n=0;
             for(const x of c){if(x.type===\"telegramApi\"){x.data.accessToken=process.env.TB;n++}}
             fs.writeFileSync(f,JSON.stringify(c));console.log(\"  telegram credentials swapped: \"+n)" "$f"
    n8n import:credentials --input="$f" >/dev/null; rm -f "$f"'
  # Egress opens only now, with no production token left anywhere in the copy.
  # The egress network was created internal, so it is removed and recreated.
  "${COMPOSE[@]}" down
  COMPOSE=(docker compose --project-directory "$TARGET/deploy" -f "$TARGET/deploy/compose.yaml")
fi

step "8 start"
"${COMPOSE[@]}" up -d --wait
"${COMPOSE[@]}" ps --format 'table {{.Name}}\t{{.Status}}'

step "9 verify against MANIFEST.txt"
fail=0
q() { docker exec "$PG" psql -U maihome -XAt -d "$1" -c "$2"; }
for t in synthetic_advice chat_history answers users questions consent_status; do
  want=$(manifest "count.maihome_data.$t"); got=$(q maihome_data "select count(*) from $t")
  printf '  %-34s want %-6s got %-6s %s\n' "maihome_data.$t" "$want" "$got" "$([ "$want" = "$got" ] && echo OK || { echo MISMATCH; })"
  [ "$want" = "$got" ] || fail=1
done
for k in workflow_entity credentials_entity; do
  want=$(manifest "count.maihome.$k"); got=$(q maihome "select count(*) from $k")
  printf '  %-34s want %-6s got %-6s %s\n' "maihome.$k" "$want" "$got" "$([ "$want" = "$got" ] && echo OK || echo MISMATCH)"
  [ "$want" = "$got" ] || fail=1
done
want=$(manifest sha12.n8n_encryption_key)
got=$(docker exec "$PFX-n8n" sh -c 'printf %s "$N8N_ENCRYPTION_KEY"' | sha256sum | cut -c1-12)
gotcfg=$(docker exec "$PFX-n8n" node -e 'process.stdout.write(JSON.parse(require("fs").readFileSync("/home/node/.n8n/config")).encryptionKey)' | sha256sum | cut -c1-12)
printf '  %-34s %s\n' "n8n encryption key (env, config)" "$([ "$want" = "$got" ] && [ "$got" = "$gotcfg" ] && echo OK || { fail=1; echo MISMATCH; })"
# Proves the key really decrypts: export one credential decrypted, count only.
n=$(docker exec "$PFX-n8n" sh -c 'f=$(mktemp); n8n export:credentials --all --decrypted --output=$f >/dev/null 2>&1 && node -e "console.log(JSON.parse(require(\"fs\").readFileSync(process.argv[1])).filter(c=>c.data&&Object.keys(c.data).length).length)" $f; rm -f $f')
printf '  %-34s %s\n' "credentials decrypted" "$n of $(manifest count.maihome.credentials_entity)"
[ "$n" = "$(manifest count.maihome.credentials_entity)" ] || fail=1
docker exec "$PFX-rails" python -c "import urllib.request;print('  rails /rails/health', urllib.request.urlopen('http://127.0.0.1:8099/rails/health').status)" || fail=1
code=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $(grep -m1 '^PORTAL_HOSTNAMES=' "$TARGET/deploy/.env" | cut -d= -f2 | tr -d '"' | cut -d' ' -f1)" "http://127.0.0.1:$(grep -m1 '^PROXY_ADMIN_PORT=' "$TARGET/deploy/.env" | cut -d= -f2 | cut -d' ' -f1)/api/meta/auth-policy" || true)
printf '  %-34s %s\n' "portal via proxy /api/meta/auth-policy" "$code"; [ "$code" = 200 ] || fail=1
[ "$fail" = 0 ] && echo "RESTORE VERIFIED" || { echo "RESTORE HAS FAILURES (see above)"; exit 1; }
