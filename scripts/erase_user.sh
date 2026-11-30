#!/usr/bin/env bash
# ============================================================================
# MAI-Home — Participant data erasure (GDPR Art. 17 "Right to be forgotten")
# ----------------------------------------------------------------------------
# Performs a transactional DELETE of every row tied to a single Telegram user,
# across every table that references them, INCLUDING chat_history and
# guardrail_events (which the in-chat `/reset` command currently leaves behind).
#
# Since 2026-08-08 it ALSO reaches n8n's own stores, which the `maihome_data`
# DELETEs cannot see and which hold the resident's raw media:
#   - the `maihome` Postgres database (execution rows + per-node data)
#   - /data/maihomestorage/maihome/volumes/n8n-binary (photographs from the
#     image path, voice recordings from the voice path — ext4 inside LUKS2)
# The link is chat_history.meta->>'execution_id'. It is captured BEFORE the
# DELETE, because afterwards there is nothing left to join on.
#
# Requires sudo for the media-file removal (the files are owned by uid 1000,
# the n8n container's `node` user).
#
# Safety:
#   - Single telegram_id scoping; no batch / wildcard mode.
#   - Prints a row-by-table pre-count and requires typed confirmation.
#   - Wraps all DELETEs in a single transaction — all or nothing.
#   - Media directories are removed BEFORE their execution rows, so a crash
#     mid-way leaves a recoverable pointer rather than an orphaned file.
#   - Never deletes an execution that is still new/running/waiting.
#   - Does NOT touch database backups; the participant must be informed that
#     prior backups will retain their data until the retention window expires.
#
# Usage:
#   ./scripts/erase_user.sh <telegram_id>
#
# Example:
#   ./scripts/erase_user.sh <telegram_id>
# ============================================================================
set -euo pipefail

TG_ID="${1:-}"

if [[ -z "$TG_ID" ]]; then
  echo "Usage: $0 <telegram_id>" >&2
  exit 1
fi

if [[ ! "$TG_ID" =~ ^[0-9]+$ ]]; then
  echo "Error: telegram_id must be numeric. Got: $TG_ID" >&2
  exit 1
fi

# Two psql forms: one for queries (no stdin), one for the final transactional
# DELETE which is fed via heredoc. Using -i on the query form would consume the
# script's own stdin and break the `read` prompt below.
PSQL_Q=(docker exec maihome-postgres psql -U maihome -d maihome_data)
PSQL_TX=(docker exec -i maihome-postgres psql -U maihome -d maihome_data)
# n8n keeps its executions in a DIFFERENT database in the same cluster.
PSQL_N8N=(docker exec maihome-postgres psql -U maihome -d maihome)
MEDIA_ROOT=/data/maihomestorage/maihome/volumes/n8n-binary

# Resolve internal user id
USER_ROW=$("${PSQL_Q[@]}" -t -A -c \
  "SELECT id, username FROM users WHERE telegram_id = '${TG_ID}'")

if [[ -z "$USER_ROW" ]]; then
  echo "No user found with telegram_id = ${TG_ID}" >&2
  exit 2
fi

USER_ID="${USER_ROW%|*}"
USERNAME="${USER_ROW#*|}"

echo "=============================================================="
echo "  MAI-Home participant erasure (GDPR Art. 17)"
echo "=============================================================="
echo ""
echo "Target:"
echo "  telegram_id      = ${TG_ID}"
echo "  internal user_id = ${USER_ID}"
echo "  username         = ${USERNAME:-<none>}"
echo ""
echo "Rows that will be deleted:"
"${PSQL_Q[@]}" -c "
SELECT 'answers' AS tbl, COUNT(*) FROM answers WHERE user_id = ${USER_ID}
UNION ALL SELECT 'user_workflow_state', COUNT(*) FROM user_workflow_state WHERE user_id = ${USER_ID}
UNION ALL SELECT 'consent_status', COUNT(*) FROM consent_status WHERE user_id = ${USER_ID}
UNION ALL SELECT 'chat_history', COUNT(*) FROM chat_history WHERE user_id = ${USER_ID}
UNION ALL SELECT 'feedback', COUNT(*) FROM feedback WHERE user_id = ${USER_ID}
UNION ALL SELECT 'guardrail_events', COUNT(*) FROM guardrail_events WHERE user_id = ${USER_ID}
UNION ALL SELECT 'telegram_poll_state', COUNT(*) FROM telegram_poll_state WHERE user_id = ${USER_ID}
UNION ALL SELECT 'users', COUNT(*) FROM users WHERE id = ${USER_ID}
ORDER BY tbl;
"

# ---------------------------------------------------------------------------
# Capture the n8n execution ids BEFORE the DELETE. chat_history.meta carries
# execution_id for every message the bot has logged since the meta column was
# introduced; once those rows are gone the linkage is unrecoverable.
# ---------------------------------------------------------------------------
EXEC_IDS=$("${PSQL_Q[@]}" -t -A -c \
  "SELECT DISTINCT meta->>'execution_id'
     FROM chat_history
    WHERE user_id = ${USER_ID}
      AND meta ? 'execution_id'
      AND meta->>'execution_id' ~ '^[0-9]+\$'
    ORDER BY 1;")

MEDIA_FILES=0
EXEC_ROWS=0
if [[ -n "$EXEC_IDS" ]]; then
  for E in $EXEC_IDS; do
    WF=$("${PSQL_N8N[@]}" -t -A -c "SELECT \"workflowId\" FROM execution_entity WHERE id = ${E};")
    [[ -n "$WF" ]] && EXEC_ROWS=$((EXEC_ROWS + 1))
    D="${MEDIA_ROOT}/workflows/${WF}/executions/${E}"
    if [[ -n "$WF" ]] && sudo test -d "$D"; then
      N=$(sudo find "$D" -type f | wc -l)
      MEDIA_FILES=$((MEDIA_FILES + N))
    fi
  done
fi

echo ""
echo "n8n stores that will ALSO be erased (these are outside maihome_data):"
echo "  n8n execution ids referenced by this user : $(wc -w <<<"$EXEC_IDS")"
echo "  execution rows still present in \`maihome\` : ${EXEC_ROWS}"
echo "  media files on the encrypted volume       : ${MEDIA_FILES}"
echo "    (photographs from the image path, voice recordings from the voice path)"

echo ""
echo "⚠ This action is IRREVERSIBLE on the live database."
echo "⚠ Prior database backups still contain this user's data until the"
echo "  backup retention window expires (~25 days). Inform the participant."
echo ""
read -r -p "Type the telegram_id (${TG_ID}) to confirm, or anything else to abort: " CONFIRM
if [[ "$CONFIRM" != "$TG_ID" ]]; then
  echo "Aborted. No data was deleted."
  exit 3
fi

echo ""
echo "Erasing…"
"${PSQL_TX[@]}" -v ON_ERROR_STOP=1 <<SQL
BEGIN;
DELETE FROM answers              WHERE user_id = ${USER_ID};
DELETE FROM user_workflow_state  WHERE user_id = ${USER_ID};
DELETE FROM consent_status       WHERE user_id = ${USER_ID};
DELETE FROM chat_history         WHERE user_id = ${USER_ID};
DELETE FROM feedback             WHERE user_id = ${USER_ID};
DELETE FROM guardrail_events     WHERE user_id = ${USER_ID};
DELETE FROM telegram_poll_state  WHERE user_id = ${USER_ID};
DELETE FROM users                WHERE id      = ${USER_ID};
COMMIT;
SQL

echo ""
echo "✓ Erasure complete in maihome_data."

# ---------------------------------------------------------------------------
# Now n8n's stores. Media directory first, then the execution row: a crash in
# between leaves a queued pointer the drain timer will retry, whereas the
# reverse order would orphan a media file with nothing left referencing it.
# ---------------------------------------------------------------------------
echo ""
echo "Erasing n8n execution store and encrypted media volume…"
REMOVED_FILES=0
REMOVED_ROWS=0
for E in $EXEC_IDS; do
  STATUS=$("${PSQL_N8N[@]}" -t -A -c "SELECT status FROM execution_entity WHERE id = ${E};")
  if [[ "$STATUS" =~ ^(new|running|waiting)$ ]]; then
    echo "  exec ${E}: still ${STATUS} — left for the drain timer, will retry"
    continue
  fi
  WF=$("${PSQL_N8N[@]}" -t -A -c "SELECT \"workflowId\" FROM execution_entity WHERE id = ${E};")
  if [[ -n "$WF" ]]; then
    D="${MEDIA_ROOT}/workflows/${WF}/executions/${E}"
    if sudo test -d "$D"; then
      N=$(sudo find "$D" -type f | wc -l)
      sudo rm -rf "$D"
      REMOVED_FILES=$((REMOVED_FILES + N))
      echo "  exec ${E}: removed ${N} media file(s)"
    fi
    "${PSQL_N8N[@]}" -q -c "DELETE FROM execution_entity WHERE id = ${E};" >/dev/null
    REMOVED_ROWS=$((REMOVED_ROWS + 1))
  fi
  # Clear anything the chat_history AFTER DELETE trigger queued for this id.
  "${PSQL_Q[@]}" -q -c "DELETE FROM erasure_pending_executions WHERE execution_id = '${E}';" >/dev/null 2>&1 || true
done
echo "  → ${REMOVED_ROWS} execution row(s) and ${REMOVED_FILES} media file(s) removed."

echo ""
echo "Post-erasure verification (all counts should be 0):"
"${PSQL_Q[@]}" -c "
SELECT 'answers' AS tbl, COUNT(*) FROM answers WHERE user_id = ${USER_ID}
UNION ALL SELECT 'user_workflow_state', COUNT(*) FROM user_workflow_state WHERE user_id = ${USER_ID}
UNION ALL SELECT 'consent_status', COUNT(*) FROM consent_status WHERE user_id = ${USER_ID}
UNION ALL SELECT 'chat_history', COUNT(*) FROM chat_history WHERE user_id = ${USER_ID}
UNION ALL SELECT 'feedback', COUNT(*) FROM feedback WHERE user_id = ${USER_ID}
UNION ALL SELECT 'guardrail_events', COUNT(*) FROM guardrail_events WHERE user_id = ${USER_ID}
UNION ALL SELECT 'telegram_poll_state', COUNT(*) FROM telegram_poll_state WHERE user_id = ${USER_ID}
UNION ALL SELECT 'users', COUNT(*) FROM users WHERE telegram_id = '${TG_ID}'
ORDER BY tbl;
"
echo ""
echo "n8n execution rows still referencing this user (should be 0):"
for E in $EXEC_IDS; do
  C=$("${PSQL_N8N[@]}" -t -A -c "SELECT count(*) FROM execution_entity WHERE id = ${E};")
  [[ "$C" != "0" ]] && echo "  ⚠ exec ${E} still present"
done
echo "  (no lines above = clean)"

echo ""
echo "Log this erasure in the project records and notify the participant"
echo "that backups still hold their data for the retention window."
echo ""
echo "NOTE: database dumps under backups/db/ cover BOTH maihome_data and the"
echo "      n8n \`maihome\` database, so they retain this participant's execution"
echo "      data — but not the media files, which live only on the encrypted"
echo "      volume and are never dumped."
