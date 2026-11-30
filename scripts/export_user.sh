#!/usr/bin/env bash
# ============================================================================
# MAI-Home — Participant data export (GDPR Art. 15 / Art. 20)
# ----------------------------------------------------------------------------
# Produces a JSON bundle of every row tied to a single Telegram user, across
# every table that references them. Read-only — no DELETE, no UPDATE.
#
# Usage:
#   ./scripts/export_user.sh <telegram_id> [output_dir]
#
# Example:
#   ./scripts/export_user.sh <telegram_id>
#   ./scripts/export_user.sh <telegram_id> /tmp/exports
#
# Output:
#   <output_dir>/maihome_export_<telegram_id>_<UTC_timestamp>.json
# ============================================================================
set -euo pipefail

TG_ID="${1:-}"
OUT_DIR="${2:-/data/maihomestorage/maihome/exports}"

if [[ -z "$TG_ID" ]]; then
  echo "Usage: $0 <telegram_id> [output_dir]" >&2
  exit 1
fi

if [[ ! "$TG_ID" =~ ^[0-9]+$ ]]; then
  echo "Error: telegram_id must be numeric. Got: $TG_ID" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
TS="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
OUT_FILE="$OUT_DIR/maihome_export_${TG_ID}_${TS}.json"

# Verify user exists before exporting
USER_ROW=$(docker exec maihome-postgres psql -U maihome -d maihome_data -t -A -c \
  "SELECT id FROM users WHERE telegram_id = '${TG_ID}'")

if [[ -z "$USER_ROW" ]]; then
  echo "No user found with telegram_id = ${TG_ID}" >&2
  exit 2
fi

USER_ID="$USER_ROW"
echo "Exporting data for telegram_id=${TG_ID} (internal id=${USER_ID})…"

# Single big JSON aggregation query
docker exec maihome-postgres psql -U maihome -d maihome_data -t -A -c "
SELECT jsonb_pretty(jsonb_build_object(
  'export_metadata', jsonb_build_object(
    'telegram_id', '${TG_ID}',
    'internal_user_id', ${USER_ID},
    'exported_at', now(),
    'database', 'maihome_data',
    'gdpr_articles', jsonb_build_array('Art. 15 (access)', 'Art. 20 (portability)')
  ),
  'user', (SELECT to_jsonb(u) FROM users u WHERE u.id = ${USER_ID}),
  'consent_status_history', COALESCE(
    (SELECT jsonb_agg(to_jsonb(c) ORDER BY c.changed_at) FROM consent_status c WHERE c.user_id = ${USER_ID}),
    '[]'::jsonb
  ),
  'answers', COALESCE(
    (SELECT jsonb_agg(jsonb_build_object(
       'q_num', q.q_num,
       'question_en', q.text,
       'question_nl', q.text_nl,
       'answer', a.answer_text,
       'answered_at', a.created_at
     ) ORDER BY q.q_num)
     FROM answers a JOIN questions q ON q.id = a.question_id
     WHERE a.user_id = ${USER_ID}),
    '[]'::jsonb
  ),
  'workflow_state', (SELECT to_jsonb(s) FROM user_workflow_state s WHERE s.user_id = ${USER_ID}),
  'chat_history', COALESCE(
    (SELECT jsonb_agg(to_jsonb(ch) ORDER BY ch.created_at) FROM chat_history ch WHERE ch.user_id = ${USER_ID}),
    '[]'::jsonb
  ),
  'feedback', COALESCE(
    (SELECT jsonb_agg(to_jsonb(f) ORDER BY f.created_at) FROM feedback f WHERE f.user_id = ${USER_ID}),
    '[]'::jsonb
  ),
  'guardrail_events', COALESCE(
    (SELECT jsonb_agg(to_jsonb(g) ORDER BY g.created_at) FROM guardrail_events g WHERE g.user_id = ${USER_ID}),
    '[]'::jsonb
  ),
  'telegram_poll_state', COALESCE(
    (SELECT jsonb_agg(to_jsonb(p)) FROM telegram_poll_state p WHERE p.user_id = ${USER_ID}),
    '[]'::jsonb
  )
));
" > "$OUT_FILE"

# Strip trailing blank line if any
sed -i '/^$/d' "$OUT_FILE"

SIZE=$(wc -c < "$OUT_FILE")
echo ""
echo "✓ Export complete."
echo "  File:  $OUT_FILE"
echo "  Size:  ${SIZE} bytes"
echo ""
echo "Row counts in this export:"
docker exec maihome-postgres psql -U maihome -d maihome_data -c "
SELECT 'answers' AS tbl, COUNT(*) FROM answers WHERE user_id = ${USER_ID}
UNION ALL SELECT 'consent_status', COUNT(*) FROM consent_status WHERE user_id = ${USER_ID}
UNION ALL SELECT 'chat_history', COUNT(*) FROM chat_history WHERE user_id = ${USER_ID}
UNION ALL SELECT 'feedback', COUNT(*) FROM feedback WHERE user_id = ${USER_ID}
UNION ALL SELECT 'guardrail_events', COUNT(*) FROM guardrail_events WHERE user_id = ${USER_ID}
UNION ALL SELECT 'user_workflow_state', COUNT(*) FROM user_workflow_state WHERE user_id = ${USER_ID}
UNION ALL SELECT 'telegram_poll_state', COUNT(*) FROM telegram_poll_state WHERE user_id = ${USER_ID};
"
echo ""
echo "Send this file to the participant via their preferred channel."
echo "Under GDPR Art. 12(3), respond within one calendar month of request."
