#!/usr/bin/env bash
# ============================================================================
# MAI-Home — drain the Art. 17 erasure queue into n8n's own stores
# ----------------------------------------------------------------------------
# `/delete` in chat and scripts/erase_user.sh erase the participant from
# `maihome_data`. They cannot reach n8n's stores, which hold the resident's
# raw media:
#   * the `maihome` Postgres database  — execution rows + per-node data
#   * /data/maihomestorage/maihome/volumes/n8n-binary — the media files
#     (photographs from the image path, voice recordings from the voice path),
#     on an ext4 filesystem inside a LUKS2 container
#
# migrations/2026-08-08_erasure_reaches_n8n_media.sql installs an AFTER DELETE
# trigger on chat_history that queues the affected n8n execution ids into
# maihome_data.erasure_pending_executions. This script drains that queue.
#
# Order of operations matters: the media directory is removed FIRST, then the
# execution row. If the script dies in between, the row is still queued and the
# next run retries. The reverse order could orphan a media file with nothing
# left pointing at it.
#
# Run by systemd timer maihome-erasure-drain.timer (every 5 minutes).
# Safe to run by hand:  sudo ./scripts/drain_erasure_queue.sh [--dry-run]
# ============================================================================
set -euo pipefail

PG_CONTAINER=maihome-postgres
DB_USER=maihome
APP_DB=maihome_data
N8N_DB=maihome
MEDIA_ROOT=/data/maihomestorage/maihome/volumes/n8n-binary
LOG_DIR=/data/maihomestorage/maihome/logs/erasure
# Grace period: the /delete execution itself writes a chat_history row carrying
# its OWN execution id, which the trigger then queues while that execution is
# still running. Never delete an execution out from under the bot.
GRACE_MINUTES=10

DRY_RUN=0
[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=1

mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/drain.log"
log() { echo "$(date -Is) $*" | tee -a "$LOG"; }

psql_app() { docker exec "$PG_CONTAINER" psql -U "$DB_USER" -d "$APP_DB" -tAc "$1"; }
psql_n8n() { docker exec "$PG_CONTAINER" psql -U "$DB_USER" -d "$N8N_DB"  -tAc "$1"; }

# Nothing queued is the normal case — stay quiet so the timer does not spam.
PENDING=$(psql_app "SELECT execution_id FROM erasure_pending_executions
                    WHERE queued_at < now() - interval '${GRACE_MINUTES} minutes'
                    ORDER BY execution_id;")
if [[ -z "$PENDING" ]]; then
  exit 0
fi

log "drain start — $(wc -w <<<"$PENDING") execution(s) queued"

for EXEC_ID in $PENDING; do
  [[ "$EXEC_ID" =~ ^[0-9]+$ ]] || { log "  skip non-numeric execution id '$EXEC_ID'"; continue; }

  STATUS=$(psql_n8n "SELECT status FROM execution_entity WHERE id = ${EXEC_ID};")
  if [[ "$STATUS" =~ ^(new|running|waiting)$ ]]; then
    log "  exec ${EXEC_ID}: still ${STATUS} — leaving queued, will retry"
    continue
  fi

  WF=$(psql_n8n "SELECT \"workflowId\" FROM execution_entity WHERE id = ${EXEC_ID};")

  # 1. Media files first.
  if [[ -n "$WF" ]]; then
    DIRS=("${MEDIA_ROOT}/workflows/${WF}/executions/${EXEC_ID}")
  else
    # Execution row already pruned; sweep any orphaned media dir for that id.
    mapfile -t DIRS < <(find "${MEDIA_ROOT}/workflows" -mindepth 3 -maxdepth 3 \
                          -type d -name "${EXEC_ID}" 2>/dev/null || true)
  fi
  for D in "${DIRS[@]:-}"; do
    [[ -n "$D" && -d "$D" ]] || continue
    N=$(find "$D" -type f | wc -l)
    if [[ $DRY_RUN -eq 1 ]]; then
      log "  DRY-RUN would remove ${D} (${N} file(s))"
    else
      rm -rf "$D"
      log "  exec ${EXEC_ID}: removed media dir ${D} (${N} file(s))"
    fi
  done

  # 2. Then the execution row. execution_data / execution_metadata /
  #    execution_annotations cascade (ON DELETE CASCADE, verified 2026-08-08).
  if [[ $DRY_RUN -eq 1 ]]; then
    log "  DRY-RUN would delete execution_entity row ${EXEC_ID} (status=${STATUS:-<absent>})"
  else
    DEL=$(psql_n8n "DELETE FROM execution_entity WHERE id = ${EXEC_ID};" || echo "DELETE 0")
    log "  exec ${EXEC_ID}: ${DEL}"
    psql_app "DELETE FROM erasure_pending_executions WHERE execution_id = '${EXEC_ID}';" >/dev/null
  fi
done

log "drain done"
