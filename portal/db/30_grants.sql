-- MAI-Home Portal — grants (spec §4.1).
-- Re-appliable. Run after every migration that adds objects.
\set ON_ERROR_STOP on

-- ---------------------------------------------------------------------------
-- portal_api — the web tier.
--
-- It owns nothing, creates nothing, and reaches exactly two schemas. Note what
-- is absent: no credential in this database reaches maihome_data, so the API
-- cannot read chat_history, answers or users even if it is fully compromised.
-- That is the point of running the portal on its own container (spec C8).
-- ---------------------------------------------------------------------------
GRANT USAGE ON SCHEMA portal_auth TO portal_api;
GRANT USAGE ON SCHEMA portal_agg  TO portal_api;

-- Auth state: full CRUD, because the API is what manages accounts and sessions.
GRANT SELECT, INSERT, UPDATE, DELETE
  ON ALL TABLES IN SCHEMA portal_auth TO portal_api;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA portal_auth TO portal_api;

-- Aggregates: READ ONLY. The API must never be able to alter published figures.
GRANT SELECT ON ALL TABLES IN SCHEMA portal_agg TO portal_api;

-- The audit log is append-only to the API. Without UPDATE/DELETE the hash chain
-- cannot be quietly rewritten by the process that writes it.
REVOKE UPDATE, DELETE ON portal_auth.audit_event FROM portal_api;
REVOKE UPDATE, DELETE ON portal_auth.query_log   FROM portal_api;

-- ---------------------------------------------------------------------------
-- portal_loader — the ETL.
-- Writes aggregates. Has no business reading accounts, sessions or audit.
-- ---------------------------------------------------------------------------
GRANT USAGE ON SCHEMA portal_agg TO portal_loader;
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE
  ON ALL TABLES IN SCHEMA portal_agg TO portal_loader;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA portal_agg TO portal_loader;

REVOKE ALL ON SCHEMA portal_auth FROM portal_loader;

-- ---------------------------------------------------------------------------
-- Default privileges.
--
-- The parent project was bitten by exactly this: a pg_default_acl entry silently
-- re-granted arwd to the PostgREST anon role on every newly created table, so
-- revoking current grants alone would have decayed the moment a table was added
-- (see migrations/2026-08-06_revoke_api_user.sql). Set defaults explicitly here
-- so future tables inherit the intended posture rather than an accident.
-- ---------------------------------------------------------------------------
ALTER DEFAULT PRIVILEGES IN SCHEMA portal_auth
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO portal_api;
ALTER DEFAULT PRIVILEGES IN SCHEMA portal_auth
  GRANT USAGE, SELECT ON SEQUENCES TO portal_api;

ALTER DEFAULT PRIVILEGES IN SCHEMA portal_agg
  GRANT SELECT ON TABLES TO portal_api;
ALTER DEFAULT PRIVILEGES IN SCHEMA portal_agg
  GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLES TO portal_loader;
ALTER DEFAULT PRIVILEGES IN SCHEMA portal_agg
  GRANT USAGE, SELECT ON SEQUENCES TO portal_loader;

-- And explicitly deny the loader any future portal_auth object.
ALTER DEFAULT PRIVILEGES IN SCHEMA portal_auth
  REVOKE ALL ON TABLES FROM portal_loader;
