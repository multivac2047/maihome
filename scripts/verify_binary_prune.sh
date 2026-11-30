#!/usr/bin/env bash
# ============================================================================
# MAI-Home — standing check that media really is deleted at the retention limit
# ----------------------------------------------------------------------------
# The DPIA's 14-day retention guarantee for residents' photographs and voice
# recordings depends on n8n's hard-deletion step calling BinaryDataService
# before it deletes the execution rows. That was demonstrated on 2026-08-08,
# but it is n8n's code, not ours, and an image upgrade could change it.
#
# Run this after every n8n image upgrade, and quarterly:
#     sudo ./scripts/verify_binary_prune.sh
#
# Exit codes: 0 = all checks pass, 1 = a check failed. Prints what it found.
# Read-only: this script never deletes anything.
# ============================================================================
set -uo pipefail

N8N_CONTAINER=maihome-n8n
PG_CONTAINER=maihome-postgres
N8N_DB=maihome
DB_USER=maihome
MEDIA_ROOT=/data/maihomestorage/maihome/volumes/n8n-binary
FAIL=0

psql_n8n() { docker exec "$PG_CONTAINER" psql -U "$DB_USER" -d "$N8N_DB" -tAc "$1"; }

echo "=============================================================="
echo "  MAI-Home — binary retention verification   $(date -Is)"
echo "=============================================================="

# --- 1. Effective configuration, read out of the RUNNING container ----------
echo ""
echo "[1] Effective pruning configuration in ${N8N_CONTAINER}:"
CFG=$(docker inspect "$N8N_CONTAINER" --format '{{range .Config.Env}}{{println .}}{{end}}' \
      | grep -E '^(EXECUTIONS_(MODE|DATA_)|N8N_DEFAULT_BINARY_DATA_MODE)' | sort)
echo "$CFG" | sed 's/^/    /'

require() {  # require VAR VALUE
  local got
  got=$(grep -E "^$1=" <<<"$CFG" | cut -d= -f2-)
  if [[ "$got" != "$2" ]]; then
    echo "    ✗ $1 is '${got:-<unset>}', expected '$2'"
    FAIL=1
  fi
}
require EXECUTIONS_DATA_PRUNE true
require EXECUTIONS_DATA_MAX_AGE 336
require N8N_DEFAULT_BINARY_DATA_MODE filesystem
[[ $FAIL -eq 0 ]] && echo "    ✓ retention is explicitly configured, not inherited"

# --- 2. The media volume is actually the encrypted one ---------------------
echo ""
echo "[2] Media store is the LUKS volume:"
SRC=$(findmnt -no SOURCE "$MEDIA_ROOT" 2>/dev/null)
if [[ "$SRC" == "/dev/mapper/maihome-n8n-binary" ]]; then
  echo "    ✓ ${MEDIA_ROOT} ← ${SRC}"
  cryptsetup status maihome-n8n-binary 2>/dev/null | grep -E 'type|cipher|keysize' | sed 's/^/      /'
else
  echo "    ✗ ${MEDIA_ROOT} is backed by '${SRC:-nothing}', expected /dev/mapper/maihome-n8n-binary"
  echo "      Media may be landing in plaintext. Run: sudo systemctl start maihome-n8n-binary.service"
  FAIL=1
fi
INSIDE=$(docker exec "$N8N_CONTAINER" sh -c 'df -P /home/node/.n8n/binaryData | tail -1 | cut -d" " -f1' 2>/dev/null)
if [[ "$INSIDE" == "/dev/mapper/maihome-n8n-binary" ]]; then
  echo "    ✓ container sees the encrypted volume at /home/node/.n8n/binaryData"
else
  echo "    ✗ container's binaryData is on '${INSIDE:-unknown}', not the encrypted volume"
  FAIL=1
fi

# --- 3. Orphaned media: a directory whose execution no longer exists --------
echo ""
echo "[3] Orphaned media directories (execution row gone, files left behind):"
ORPHANS=0
while IFS= read -r D; do
  [[ -n "$D" ]] || continue
  EXEC_ID=$(basename "$D")
  [[ "$EXEC_ID" =~ ^[0-9]+$ ]] || continue
  N=$(psql_n8n "SELECT count(*) FROM execution_entity WHERE id = ${EXEC_ID};")
  if [[ "$N" == "0" ]]; then
    echo "    ✗ ${D} — no execution ${EXEC_ID} in the ${N8N_DB} database"
    ORPHANS=$((ORPHANS + 1))
  fi
done < <(find "${MEDIA_ROOT}/workflows" -mindepth 3 -maxdepth 3 -type d 2>/dev/null)
if [[ $ORPHANS -eq 0 ]]; then
  echo "    ✓ none"
else
  echo "    ${ORPHANS} orphan(s) — n8n's hard-deletion is NOT removing media files."
  echo "    This breaks the DPIA retention guarantee. Investigate before proceeding."
  FAIL=1
fi

# --- 4. Overdue executions: past max age and still not hard-deleted ---------
echo ""
echo "[4] Executions past the retention limit that have not been pruned:"
MAX_AGE=$(grep -E '^EXECUTIONS_DATA_MAX_AGE=' <<<"$CFG" | cut -d= -f2-)
MAX_AGE=${MAX_AGE:-336}
# Slack must cover: soft sweep 60min + hard buffer 60min + hard sweep 15min, PLUS the
# timezone skew documented in DPIA §2.3.5 (typeorm emits a naive UTC string that Postgres
# reads in the session TZ, pushing thresholds one UTC offset further back — 2h in CEST).
# 8 hours is comfortably beyond the worst case and still catches a real pruning failure.
OVERDUE=$(psql_n8n "SELECT count(*) FROM execution_entity
                    WHERE \"stoppedAt\" < now() - interval '${MAX_AGE} hours' - interval '8 hours';")
if [[ "$OVERDUE" == "0" ]]; then
  echo "    ✓ none"
else
  echo "    ✗ ${OVERDUE} execution(s) older than ${MAX_AGE}h + slack are still present"
  psql_n8n "SELECT id||'  stoppedAt='||\"stoppedAt\"||'  deletedAt='||COALESCE(\"deletedAt\"::text,'NULL')
            FROM execution_entity
            WHERE \"stoppedAt\" < now() - interval '${MAX_AGE} hours' - interval '135 minutes'
            ORDER BY id LIMIT 20;" | sed 's/^/      /'
  FAIL=1
fi

# --- 5. Media not covered by execution pruning ------------------------------
echo ""
echo "[5] Media outside the executions tree (NOT covered by execution pruning):"
# lost+found is an artefact of mkfs.ext4, not a data store.
OTHER=$(find "$MEDIA_ROOT" -mindepth 1 -maxdepth 1 -type d ! -name workflows ! -name 'lost+found' 2>/dev/null)
if [[ -z "$OTHER" ]]; then
  echo "    ✓ none"
else
  for O in $OTHER; do
    N=$(find "$O" -type f ! -name '*.metadata' | wc -l)
    echo "    ⚠ $(basename "$O"): ${N} file(s) — execution pruning does not reach these."
  done
  echo "    Review by hand; these persist indefinitely."
fi

echo ""
echo "=============================================================="
if [[ $FAIL -eq 0 ]]; then
  echo "  RESULT: PASS"
else
  echo "  RESULT: FAIL — see the ✗ lines above"
fi
echo "=============================================================="
exit $FAIL
