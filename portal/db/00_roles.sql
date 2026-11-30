-- MAI-Home Portal — roles and schemas.
-- Runs once, on first container init, as the superuser POSTGRES_USER.
--
-- Role model (spec §4.1). Least privilege is the point: portal_api can read
-- aggregates and write auth/audit, and can do NOTHING else. It cannot create,
-- cannot drop, and cannot reach a schema it was not granted.
--
-- Passwords are injected by db/apply.sh via psql -v, never hardcoded here.

\set ON_ERROR_STOP on

-- pgcrypto supplies gen_random_uuid() and digest().
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------------------
-- Schemas
-- ---------------------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS portal_auth;   -- accounts, sessions, invites, audit
CREATE SCHEMA IF NOT EXISTS portal_agg;    -- de-identified aggregates only

COMMENT ON SCHEMA portal_auth IS
  'Authentication, authorisation and audit. Contains NO participant data.';
COMMENT ON SCHEMA portal_agg IS
  'De-identified aggregates written by the ETL. Contains NO row-level participant '
  'data, no free text, no direct identifiers, no postcode below PC1+country.';

-- ---------------------------------------------------------------------------
-- Roles
-- ---------------------------------------------------------------------------

-- The API process. Reads aggregates; writes only auth + audit state.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'portal_api') THEN
    CREATE ROLE portal_api LOGIN;
  END IF;
END $$;
ALTER ROLE portal_api WITH PASSWORD :'portal_api_pass';

-- The ETL loader. The ONLY role permitted to write portal_agg.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'portal_loader') THEN
    CREATE ROLE portal_loader LOGIN;
  END IF;
END $$;
ALTER ROLE portal_loader WITH PASSWORD :'portal_loader_pass';

-- ---------------------------------------------------------------------------
-- Baseline revocations
-- ---------------------------------------------------------------------------
-- PostgreSQL <15 grants CREATE on public to PUBLIC; 16 does not, but assert it
-- anyway so this file is correct if the image is ever pinned back.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON DATABASE :"db_name" FROM PUBLIC;

GRANT CONNECT ON DATABASE :"db_name" TO portal_api, portal_loader;

-- Neither role may create objects anywhere. The schema is owned by the
-- superuser and changed only by a reviewed migration.
REVOKE CREATE ON SCHEMA public, portal_auth, portal_agg FROM portal_api, portal_loader;
