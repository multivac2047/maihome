#!/usr/bin/env bash
# MAI-HOME migration bundle.
#
#   deploy/scripts/backup.sh --passphrase-file FILE [--out DIR] [--legacy] [--allow-dirty]
#
# Produces DIR/maihome-bundle-<UTC timestamp>/ with exactly five encrypted items
# plus two plain-text control files:
#
#   1 project.gitbundle.gpg   the Git repository, all branches (git bundle)
#   2 postgres.tar.gpg        pg_dump -Fc of maihome_data, maihome (n8n), maihome_portal + role globals
#   3 n8n.tar.gz.gpg          the n8n volume, including its config file with the encryption key
#   4 files.tar.gz.gpg        n8n binary media, logs/, backups/db/, archive (data/, other backups/)
#   5 env.gpg                 the single .env of the Compose project
#   SHA256SUMS                checksums of the five encrypted items
#   MANIFEST.txt              row counts and versions, used by restore.sh to verify
#
# Read-only against production. It never stops, restarts or reconfigures a
# service and never copies the live PostgreSQL data folder. Plaintext never
# touches the disk: every item is streamed straight into gpg (AES256).
#
# --legacy reads today's SURF layout (compose/.env, portal/.env.portal,
# /etc/maihome/*, /etc/cloudflared/*.json, host bind paths) and writes the .env
# in the new format. Without it the script reads a running deploy/ stack.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="/data/maihomestorage/migration-bundles"
LEGACY=0
ALLOW_DIRTY=0
PASSFILE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --passphrase-file) PASSFILE="$2"; shift 2 ;;
    --legacy) LEGACY=1; shift ;;
    --allow-dirty) ALLOW_DIRTY=1; shift ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
    *) echo "unknown argument $1" >&2; exit 2 ;;
  esac
done
[ -n "$PASSFILE" ] && [ -s "$PASSFILE" ] || { echo "--passphrase-file is required and must not be empty" >&2; exit 2; }

# Read KEY from a dotenv file without sourcing it (values may hold spaces or comments).
envget() { local v; v=$(grep -m1 "^$2=" "$1" 2>/dev/null | cut -d= -f2-) || true
           v="${v%%[[:space:]]#*}"; v="${v%"${v##*[![:space:]]}"}"; v="${v#\"}"; v="${v%\"}"; printf '%s' "$v"; }
enc() { gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$PASSFILE" \
            --symmetric --cipher-algo AES256 --compress-algo none -o "$1"; }
step() { printf '\n[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }

if [ "$LEGACY" = 1 ]; then
  P=maihome
  MAIN_ENV="$REPO/compose/.env"
  PORTAL_ENV="$REPO/portal/.env.portal"
  PORTAL_PASS=$(envget "$PORTAL_ENV" PORTAL_DB_SUPERPASS)
else
  ENVF="$REPO/deploy/.env"
  P=$(envget "$ENVF" STACK_PREFIX); P=${P:-maihome}
  PORTAL_PASS=$(envget "$ENVF" PORTAL_DB_SUPERPASS)
fi
for c in "$P-postgres" "$P-portal-db"; do
  docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null | grep -q true || { echo "container $c is not running" >&2; exit 1; }
done

docker inspect "$P-n8n" >/dev/null 2>&1 || { echo "container $P-n8n does not exist" >&2; exit 1; }
# n8n may be stopped on purpose (cutover freeze). Its volumes are then read
# through a throw-away container of the same image.
N8N_IMG=$(docker inspect -f '{{.Config.Image}}' "$P-n8n")
n8n_sh() { if docker inspect -f '{{.State.Running}}' "$P-n8n" | grep -q true; then docker exec "$P-n8n" sh -c "$1"
           else docker run --rm --volumes-from "$P-n8n" --entrypoint sh "$N8N_IMG" -c "$1"; fi; }

TS=$(date -u +%Y%m%dT%H%M%SZ)
B="$OUT/maihome-bundle-$TS"
umask 077
mkdir -p "$B"
step "bundle directory $B"

# ---------------------------------------------------------------- 1 project
step "1/5 project (git bundle)"
cd "$REPO"
if [ -n "$(git status --porcelain)" ]; then
  echo "  working tree is not clean:"; git status --porcelain | sed 's/^/    /'
  [ "$ALLOW_DIRTY" = 1 ] || { echo "  commit or stash first, or pass --allow-dirty" >&2; exit 1; }
  echo "  continuing (--allow-dirty): uncommitted files are NOT in the bundle"
fi
BRANCH=$(git rev-parse --abbrev-ref HEAD)
git bundle create - --all 2>/dev/null | enc "$B/project.gitbundle.gpg"

# ---------------------------------------------------------------- 2 postgres
step "2/5 postgres (pg_dump -Fc, globals)"
PGT=$(mktemp -d /dev/shm/maihome-pg.XXXX)   # tmpfs (RAM), never the disk; removed on exit
trap 'rm -rf "$PGT"' EXIT
docker exec "$P-postgres" pg_dumpall -U maihome --globals-only > "$PGT/globals_main.sql"
for db in maihome_data maihome; do
  docker exec "$P-postgres" pg_dump -U maihome -Fc -d "$db" > "$PGT/$db.dump"
done
docker exec -e PGPASSWORD="$PORTAL_PASS" "$P-portal-db" pg_dumpall -h 127.0.0.1 -U portal_owner --globals-only > "$PGT/globals_portal.sql"
docker exec -e PGPASSWORD="$PORTAL_PASS" "$P-portal-db" pg_dump -h 127.0.0.1 -U portal_owner -Fc -d maihome_portal > "$PGT/maihome_portal.dump"
for f in "$PGT"/*.dump; do docker exec -i "$P-postgres" pg_restore --list < "$f" >/dev/null || { echo "  $f is not a valid custom-format dump" >&2; exit 1; }; done
tar -C "$PGT" -cf - . | enc "$B/postgres.tar.gpg"
rm -rf "$PGT"

# ---------------------------------------------------------------- 3 n8n volume
step "3/5 n8n volume (config + encryption key, event logs, nodes)"
n8n_sh 'tar -C /home/node/.n8n --exclude=./binaryData -czf - .' | enc "$B/n8n.tar.gz.gpg"

# ---------------------------------------------------------------- 4 file volumes
step "4/5 file volumes (n8n binary media, logs, backups/db, archive)"
FT=$(mktemp -d /dev/shm/maihome-files.XXXX)
trap 'rm -rf "$FT" "${PGT:-}"' EXIT
mkdir -p "$FT/n8n-binary" "$FT/logs" "$FT/backups-db" "$FT/archive/data" "$FT/archive/backups"
n8n_sh 'tar -C /home/node/.n8n/binaryData -cf - .' | tar -C "$FT/n8n-binary" -xf -
if [ "$LEGACY" = 1 ]; then
  sudo tar -C "$REPO/logs" -cf - . | tar -C "$FT/logs" -xf -
  sudo tar -C "$REPO/backups/db" -cf - . | tar -C "$FT/backups-db" -xf -
  sudo tar -C "$REPO/data" -cf - . | tar -C "$FT/archive/data" -xf -
  sudo tar -C "$REPO/backups" --exclude=./db -cf - . | tar -C "$FT/archive/backups" -xf -
else
  docker exec "$P-jobs" tar -C /data/maihomestorage/maihome/logs -cf - . | tar -C "$FT/logs" -xf -
  docker exec "$P-jobs" tar -C /data/maihomestorage/maihome/backups/db -cf - . | tar -C "$FT/backups-db" -xf -
  docker exec "$P-jobs" tar -C /data/maihomestorage/maihome/archive -cf - . | tar -C "$FT/archive" -xf -
fi
tar -C "$FT" --numeric-owner -czf - . | enc "$B/files.tar.gz.gpg"
rm -rf "$FT"

# ---------------------------------------------------------------- 5 env
step "5/5 .env"
if [ "$LEGACY" = 1 ]; then
  # Assemble the new single .env from the four places secrets live today.
  SMTP=$(sudo cat /etc/maihome/smtp.env)
  sget() { printf '%s\n' "$SMTP" | grep -m1 "^$1=" | cut -d= -f2-; }
  TUN_JSON=$(sudo sh -c 'cat /etc/cloudflared/*.json')
  CF_TOKEN=$(printf '%s' "$TUN_JSON" | python3 -c 'import json,sys,base64;d=json.load(sys.stdin);print(base64.b64encode(json.dumps({"a":d["AccountTag"],"t":d["TunnelID"],"s":d["TunnelSecret"]}).encode()).decode())')
  {
    sed -n '/^# ---- stack/,$p' "$REPO/deploy/.env.example" | while IFS= read -r line; do
      k="${line%%=*}"
      case "$line" in \#*|"") printf '%s\n' "$line"; continue ;; esac
      case "$k" in
        POSTGRES_PASSWORD|API_USER_PASS|N8N_APP_PASS|N8N_ENCRYPTION_KEY|TELEGRAM_BOT_TOKEN|PORTKEY_API_KEY|TUE_SMTP_PASSWORD) v=$(envget "$MAIN_ENV" "$k") ;;
        PORTAL_DB_SUPERPASS|PORTAL_API_PASS|PORTAL_LOADER_PASS|INVITE_PEPPER|PORTAL_DATA_MODE|PORTAL_DISCLOSURE_PROFILE|PORTAL_PASSWORD_MIN_LENGTH|COOKIE_SECURE|TRUST_PROXY_HEADERS|PORTAL_PUBLIC_URL|MAIL_SUPPRESS_PREFIXES) v=$(envget "$PORTAL_ENV" "$k") ;;
        SMTP_*) v=$(sget "$k") ;;
        BACKUP_PASSPHRASE) v=$(sudo cat /etc/maihome/backup-passphrase) ;;
        CF_TUNNEL_TOKEN) v="$CF_TOKEN" ;;
        PORTAL_HOSTNAMES) v='"maihometools.com www.maihometools.com"' ;;
        *) printf '%s\n' "$line"; continue ;;
      esac
      printf '%s=%s\n' "$k" "$v"
    done
  } | enc "$B/env.gpg"
else
  enc "$B/env.gpg" < "$REPO/deploy/.env"
fi

# ---------------------------------------------------------------- control files
step "manifest + checksums"
q() { docker exec "$P-postgres" psql -U maihome -XAt -d "$1" -c "$2"; }
{
  echo "created_utc=$TS"
  echo "source_host=$(hostname -f 2>/dev/null || hostname)"
  echo "layout=$([ "$LEGACY" = 1 ] && echo legacy || echo deploy)"
  echo "git_branch=$BRANCH"
  echo "git_head=$(git -C "$REPO" rev-parse HEAD)"
  echo "postgres_version=$(q maihome_data 'show server_version' | cut -d' ' -f1)"
  echo "n8n_version=${N8N_IMG#*:}"
  q maihome_data "select 'rows.maihome_data.'||relname||'='||n_live_tup from pg_stat_user_tables order by 1"
  for t in synthetic_advice chat_history answers users questions consent_status; do
    echo "count.maihome_data.$t=$(q maihome_data "select count(*) from $t")"
  done
  echo "count.maihome.workflow_entity=$(q maihome 'select count(*) from workflow_entity')"
  echo "count.maihome.workflow_active=$(q maihome 'select count(*) from workflow_entity where active')"
  echo "count.maihome.credentials_entity=$(q maihome 'select count(*) from credentials_entity')"
  echo "sha12.n8n_encryption_key=$(n8n_sh 'node -e "process.stdout.write(JSON.parse(require(\"fs\").readFileSync(\"/home/node/.n8n/config\")).encryptionKey)"' | sha256sum | cut -c1-12)"
} > "$B/MANIFEST.txt"
( cd "$B" && sha256sum project.gitbundle.gpg postgres.tar.gpg n8n.tar.gz.gpg files.tar.gz.gpg env.gpg > SHA256SUMS )
chmod 600 "$B"/*

step "done"
ls -l "$B"
du -sh "$B"
echo "Verify after any copy with:  (cd $(basename "$B") && sha256sum -c SHA256SUMS)"
