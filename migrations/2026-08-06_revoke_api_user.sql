-- MAI-Home security fix 2026-08-06
-- Audit finding #1: PostgREST anon role `api_user` held SELECT/INSERT/UPDATE/DELETE
-- on all 10 tables with no JWT secret and no RLS. PostgREST is not called by any
-- workflow, nginx route, or script — it is unused infrastructure.
--
-- Fix: strip every data privilege from api_user, including the default ACL that
-- would silently re-grant on future tables. USAGE on schema public is retained so
-- PostgREST can still introspect and start; it will simply serve an empty API.
--
-- To re-enable later for a read-only dashboard, do it deliberately and narrowly:
--   GRANT SELECT ON <purpose_built_aggregate_view> TO api_user;
-- Never re-grant on base tables.

BEGIN;

-- 1. Stop the default ACL from re-granting on newly created objects.
ALTER DEFAULT PRIVILEGES FOR ROLE maihome IN SCHEMA public
  REVOKE ALL ON TABLES FROM api_user;
ALTER DEFAULT PRIVILEGES FOR ROLE maihome IN SCHEMA public
  REVOKE ALL ON SEQUENCES FROM api_user;

-- 2. Revoke all existing privileges.
REVOKE ALL PRIVILEGES ON ALL TABLES    IN SCHEMA public FROM api_user;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM api_user;
REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM api_user;

-- 3. Retain USAGE only, so PostgREST starts cleanly with an empty schema.
GRANT USAGE ON SCHEMA public TO api_user;

-- 4. Belt and braces: api_user must never create objects or connect as anything else.
REVOKE CREATE ON SCHEMA public FROM api_user;

COMMIT;
