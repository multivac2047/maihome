-- ============================================================================
-- MAI-Home — close the Art. 17 erasure gap on the n8n execution store
-- 2026-08-08
-- ----------------------------------------------------------------------------
-- PROBLEM (DPIA R16 / §2.3.6)
-- `/delete` in chat (workflow node `Full Erase User Data`) and
-- `scripts/erase_user.sh` both act only on the `maihome_data` database.
-- The resident's raw media — photographs from the image path and voice
-- recordings from the voice path — live in n8n's own stores:
--   * execution rows + per-node data in the SEPARATE `maihome` database
--   * the media files themselves in the LUKS volume mounted at
--     /data/maihomestorage/maihome/volumes/n8n-binary
-- Neither is reachable from `maihome_data`, so erasure left a resident's
-- photograph and voice recording in place for up to 14 days.
--
-- WHY A TRIGGER AND NOT A WORKFLOW CHANGE
-- The linkage exists only *before* the erasure runs: `chat_history.meta`
-- carries `execution_id` for 1438 of 1517 rows. Once those rows are deleted
-- there is nothing left to join on. The capture therefore has to happen at the
-- moment of deletion. Doing that inside the n8n workflow would mean mutating a
-- live, actively-edited workflow; doing it in the database is equivalent,
-- cheaper and does not touch the bot.
--
-- `/reset` (node `Reset User Data`) does NOT delete from chat_history — only
-- `/delete` (`Full Erase User Data`) and `erase_user.sh` do. So a delete of a
-- chat_history row is an unambiguous erasure signal, not ordinary churn.
--
-- SAFETY
-- `/delete` is a GDPR Art. 17 self-service function. It must never fail
-- because of this queue. The trigger function therefore swallows every
-- exception and returns NULL: in the worst case the queue simply misses an
-- entry, and the media still expires on the 14-day prune. It can never abort
-- the participant's erasure.
--
-- The queue is drained by scripts/drain_erasure_queue.sh (systemd timer
-- maihome-erasure-drain.timer), which is the only component that can reach
-- both the `maihome` database and the media volume.
-- ============================================================================

BEGIN;

-- 1. The queue. Deliberately holds NO personal data: only an n8n execution id.
CREATE TABLE IF NOT EXISTS erasure_pending_executions (
  execution_id  text        PRIMARY KEY,
  queued_at     timestamptz NOT NULL DEFAULT now(),
  source        text        NOT NULL DEFAULT 'chat_history_delete'
);

COMMENT ON TABLE erasure_pending_executions IS
  'n8n execution ids whose data must be purged from the `maihome` database and '
  'the encrypted media volume because the owning participant exercised erasure. '
  'Drained by scripts/drain_erasure_queue.sh. Contains no personal data.';

-- 2. Capture on delete. SECURITY DEFINER so n8n_app does not need INSERT here.
CREATE OR REPLACE FUNCTION queue_execution_for_erasure()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  BEGIN
    IF OLD.meta IS NOT NULL AND OLD.meta ? 'execution_id' THEN
      INSERT INTO erasure_pending_executions (execution_id, source)
      VALUES (OLD.meta ->> 'execution_id', 'chat_history_delete')
      ON CONFLICT (execution_id) DO NOTHING;
    END IF;
  EXCEPTION WHEN OTHERS THEN
    -- Never let bookkeeping block a participant's Art. 17 erasure.
    NULL;
  END;
  RETURN NULL;  -- AFTER trigger: return value is ignored
END;
$$;

DROP TRIGGER IF EXISTS trg_chat_history_queue_erasure ON chat_history;
CREATE TRIGGER trg_chat_history_queue_erasure
  AFTER DELETE ON chat_history
  FOR EACH ROW
  EXECUTE FUNCTION queue_execution_for_erasure();

-- 3. Belt and braces on top of SECURITY DEFINER.
GRANT INSERT, SELECT ON erasure_pending_executions TO n8n_app;

COMMIT;
