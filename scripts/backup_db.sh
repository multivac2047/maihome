#!/usr/bin/env bash
# ------------------------------------------------------------------
# MAI-Home — automated DB backup (ENCRYPTED AT REST)
# Dumps both Postgres DBs, gzip-compresses, then encrypts each dump
# with gpg AES256 (symmetric, passphrase-file), prunes retention,
# maintains `latest_*` symlinks, and emails an alert on any failure.
#
# Failure alerts go out via a DIRECT Gmail SMTP send (scripts/send_mail.py),
# NOT through n8n — the alert must still fire when n8n itself is down. The old
# n8n "Backup Failure Alert" workflow used a dead SendGrid account (401
# "Maximum credits exceeded") and never delivered; it has been retired.
#
# The final artifact for every DB is `<db>_<ts>.dump.gz.gpg` — encrypted.
# No plaintext `.dump` or `.dump.gz` is ever written to disk: the dump is
# streamed pg_dump | gzip | gpg so cleartext never touches the filesystem.
#
# Scheduled via cron every 12h (02:00 + 14:00 Europe/Amsterdam).
# See docs/DEPLOYMENT.md for the crontab line, and scripts/RESTORE_DRILL.md
# for the decrypt-then-restore procedure.
# ------------------------------------------------------------------
set -uo pipefail

# ---- Config ----
BACKUP_DIR="/data/maihomestorage/maihome/backups/db"
LOG_DIR="/data/maihomestorage/maihome/logs/backup"
RETENTION=50                               # keep N most-recent per DB
PG_CONTAINER="maihome-postgres"
DB_USER="maihome"
DATABASES=("maihome_data" "maihome")        # app DB first, n8n backend DB second

# Failure-alert recipients (Gmail SMTP via send_mail.py). Edit this list to
# change who is paged. Kept here as the single source of truth.
ALERT_TO=("safaee.pa@gmail.com" "study-pi@university.example")
SEND_MAIL="/data/maihomestorage/maihome/scripts/send_mail.py"
PYTHON_BIN="/usr/bin/python3"

# Root-only file holding the symmetric passphrase (mode 0600, owner root).
# Read via gpg --passphrase-file so it never appears in argv/ps or the env.
# MUST be backed up OFF the VM — if it is lost, every .gpg backup is unrecoverable.
PASSPHRASE_FILE="/etc/maihome/backup-passphrase"

# ---- Setup ----
export TZ=Europe/Amsterdam
TIMESTAMP=$(date -u +%Y-%m-%dT%H-%M-%SZ)
HOST=$(hostname -f 2>/dev/null || hostname)
mkdir -p "$BACKUP_DIR" "$LOG_DIR"
LOG="$LOG_DIR/backup_${TIMESTAMP}.log"
exec > >(tee -a "$LOG") 2>&1

echo "=============================================================="
echo "  MAI-Home backup run @ $TIMESTAMP (host: $HOST)"
echo "=============================================================="

# ---- Failure notifier ----
# Emails the alert directly via Gmail SMTP (scripts/send_mail.py). This is a
# DIRECT send on purpose: a backup can fail precisely because the box or n8n is
# unhealthy, so routing the alert through n8n would silently swallow it. The
# body is piped over stdin (--body-file -) so an error message containing quotes
# or newlines can't break argv quoting. send_mail.py exits non-zero on SMTP
# failure; we only warn (we're already exiting 1 for the backup failure itself).
notify_failure() {
  local step="$1" detail="$2"
  echo "[FAIL] ${step}: ${detail}"

  local subject="[MAI-Home] Backup FAILED: ${step}"
  local body
  body=$(cat <<EOF
MAI-Home automated backup failure.

Host:      ${HOST}
Timestamp: ${TIMESTAMP}
Step:      ${step}
Error:     ${detail}
Log file:  ${LOG}

Action: SSH into the host, inspect the log file above, fix the cause, then run:
   sudo /data/maihomestorage/maihome/scripts/backup_db.sh
to verify.

— MAI-Home Backup Bot
EOF
)

  local to_args=()
  local r
  for r in "${ALERT_TO[@]}"; do to_args+=(--to "$r"); done

  if ! printf '%s' "$body" | "$PYTHON_BIN" "$SEND_MAIL" \
        "${to_args[@]}" --subject "$subject" --body-file - >/dev/null 2>&1; then
    echo "[WARN] failure-alert email could not be sent (SMTP error)"
  fi

  exit 1
}

# ---- 0. Preflight: passphrase must be present & readable ----
# Fail loudly rather than ever writing an unencrypted backup.
if [ ! -r "$PASSPHRASE_FILE" ] || [ ! -s "$PASSPHRASE_FILE" ]; then
  notify_failure "passphrase" "Passphrase file $PASSPHRASE_FILE is missing, empty, or unreadable — refusing to write an unencrypted backup"
fi
if ! command -v gpg >/dev/null 2>&1; then
  notify_failure "gpg" "gpg binary not found — cannot encrypt backups; refusing to write plaintext"
fi

# ---- 1. Dump → gzip → encrypt each DB (streamed; no plaintext on disk) ----
for DB in "${DATABASES[@]}"; do
  ENC="$BACKUP_DIR/${DB}_${TIMESTAMP}.dump.gz.gpg"
  ERR="$LOG_DIR/.${DB}_${TIMESTAMP}.pgdump.err"

  echo ""
  echo "[1] pg_dump $DB | gzip | gpg(AES256) → $ENC"

  # Stream the whole chain so the cleartext dump never lands on disk.
  docker exec "$PG_CONTAINER" pg_dump -U "$DB_USER" -Fc -d "$DB" 2>"$ERR" \
    | gzip -9 \
    | gpg --batch --yes --symmetric --cipher-algo AES256 --pinentry-mode loopback \
          --passphrase-file "$PASSPHRASE_FILE" -o "$ENC"
  PIPE=("${PIPESTATUS[@]}")   # [0]=pg_dump [1]=gzip [2]=gpg

  if [ "${PIPE[0]}" -ne 0 ]; then
    rm -f "$ENC"
    notify_failure "pg_dump:${DB}" "$(tail -c 500 "$ERR" 2>/dev/null || echo 'dump command failed')"
  fi
  if [ "${PIPE[1]}" -ne 0 ]; then
    rm -f "$ENC"
    notify_failure "gzip:${DB}" "Compression failed for ${DB}"
  fi
  if [ "${PIPE[2]}" -ne 0 ]; then
    rm -f "$ENC"
    notify_failure "gpg:${DB}" "Encryption failed for ${DB} (check ${PASSPHRASE_FILE})"
  fi
  rm -f "$ERR"

  # Never leave a missing/empty artifact behind.
  if [ ! -s "$ENC" ]; then
    rm -f "$ENC"
    notify_failure "verify:${DB}" "Encrypted artifact missing or empty: $ENC"
  fi

  # This script runs from ROOT's crontab (it must read the root-only passphrase),
  # but email_backup.py runs as the psafaee user and has to read these files to
  # attach them. The artifact is gpg-AES256 encrypted, so 0644 on-box is safe.
  # Force it regardless of root's umask.
  chmod 0644 "$ENC"

  SIZE=$(du -h "$ENC" | cut -f1)
  echo "    → $ENC ($SIZE, encrypted AES256)"

  # Refresh the "latest" symlink → the encrypted artifact.
  LINK="$BACKUP_DIR/latest_${DB}.dump.gz.gpg"
  ln -sfn "$(basename "$ENC")" "$LINK"
  echo "    ↪ symlink $LINK"
done

# ---- 2. Retention prune ----
echo ""
echo "[2] Retention prune (keep $RETENTION newest per DB)"
for DB in "${DATABASES[@]}"; do
  # NB: the trailing [0-9] anchors on the timestamp so DB "maihome" does NOT
  # also match "maihome_data_*" (they share the maihome_ prefix). Without it,
  # each DB's retention would be polluted by the other's dumps.
  COUNT=$(ls -1 "$BACKUP_DIR/${DB}_"[0-9]*.dump.gz.gpg 2>/dev/null | wc -l)
  if [ "$COUNT" -gt "$RETENTION" ]; then
    TO_DELETE=$((COUNT - RETENTION))
    echo "    $DB: $COUNT total → deleting $TO_DELETE oldest"
    if ! ls -1t "$BACKUP_DIR/${DB}_"[0-9]*.dump.gz.gpg | tail -n "$TO_DELETE" | xargs -r rm -f; then
      notify_failure "retention:${DB}" "Failed to delete old backups for $DB"
    fi
  else
    echo "    $DB: $COUNT total (under limit)"
  fi
done

# ---- 3. Summary ----
echo ""
echo "[3] Summary"
du -sh "$BACKUP_DIR"
df -h "$BACKUP_DIR" | tail -1

echo ""
echo "=============================================================="
echo "  ✓ Backup complete @ $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "=============================================================="
exit 0
