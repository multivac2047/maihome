-- MAI-Home Portal — portal_auth schema (spec §4.4).
-- Idempotent: safe to re-apply.
\set ON_ERROR_STOP on

-- ---------------------------------------------------------------------------
-- Tenants — a housing association. v1 ships one, but the model is multi-tenant
-- from the start so that adding a second association is configuration rather
-- than a rewrite.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_auth.tenant (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug          text NOT NULL UNIQUE,
  display_name  text NOT NULL,
  status        text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
  -- Set only when a data-processing agreement is on file. The data-release gate
  -- (§6.12) refuses to serve participant-derived panels while this is NULL.
  dpa_signed_at timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Accounts
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_auth.account (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email_norm        text NOT NULL UNIQUE,   -- NFKC + lower(trim(...)); the identity key
  email_display     text NOT NULL,          -- as typed, for greeting the user
  password_hash     text NOT NULL,          -- full Argon2id PHC string
  status            text NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending','active','suspended')),
  email_verified_at timestamptz,
  lang              char(2) NOT NULL DEFAULT 'nl' CHECK (lang IN ('nl','en')),
  theme             text NOT NULL DEFAULT 'system'
                      CHECK (theme IN ('light','dark','system')),
  totp_secret_enc   bytea,                  -- reserved; MFA is post-v1
  failed_logins     integer NOT NULL DEFAULT 0,
  last_failed_at    timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS portal_auth.membership (
  account_id uuid NOT NULL REFERENCES portal_auth.account(id) ON DELETE CASCADE,
  tenant_id  uuid NOT NULL REFERENCES portal_auth.tenant(id)  ON DELETE CASCADE,
  role       text NOT NULL CHECK (role IN ('admin','association_admin','association_user')),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (account_id, tenant_id)
);

-- ---------------------------------------------------------------------------
-- Invite codes (spec §6.1)
--
-- code_hash is HMAC-SHA256(INVITE_PEPPER, normalised_code). Plaintext is never
-- persisted. A keyed hash rather than a KDF is deliberate: lookup must be
-- deterministic (the code IS the lookup key, so per-row salts are impossible),
-- and at 75 bits of entropy there is no dictionary for a work factor to defend
-- against. Argon2 here would buy nothing and force a table scan.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_auth.invite_code (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code_hash    bytea NOT NULL UNIQUE,
  code_prefix  text  NOT NULL,          -- first 4 symbols; admin reconciliation
  label        text,                    -- e.g. 'Woonpunt — J. de Vries'
  granted_role text  NOT NULL
                 CHECK (granted_role IN ('admin','association_admin','association_user')),
  tenant_id    uuid REFERENCES portal_auth.tenant(id),
  status       text NOT NULL
                 CHECK (status IN ('issued','redeemed','revoked','expired')),
  created_by   uuid,
  created_at   timestamptz NOT NULL DEFAULT now(),
  expires_at   timestamptz,
  redeemed_at  timestamptz,
  redeemed_by  uuid REFERENCES portal_auth.account(id) ON DELETE SET NULL,
  revoked_at   timestamptz,
  revoked_by   uuid,
  -- The database, not the application, guarantees that 'redeemed' and a
  -- redemption timestamp travel together.
  CONSTRAINT invite_redeemed_consistent
    CHECK ((status = 'redeemed') = (redeemed_at IS NOT NULL))
);

-- One account may consume at most one code, ever.
CREATE UNIQUE INDEX IF NOT EXISTS invite_one_account
  ON portal_auth.invite_code (redeemed_by) WHERE redeemed_by IS NOT NULL;

CREATE INDEX IF NOT EXISTS invite_status_idx
  ON portal_auth.invite_code (status) WHERE status = 'issued';

-- ---------------------------------------------------------------------------
-- Sessions — opaque server-side tokens (spec §6.4). Not JWT: revocation must be
-- immediate, and a stateless token cannot be withdrawn.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_auth.session (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  account_id          uuid NOT NULL REFERENCES portal_auth.account(id) ON DELETE CASCADE,
  token_hash          bytea NOT NULL UNIQUE,   -- sha256(32 random bytes); plaintext never stored
  csrf_token          text  NOT NULL,
  active_tenant_id    uuid REFERENCES portal_auth.tenant(id),
  created_at          timestamptz NOT NULL DEFAULT now(),
  last_seen_at        timestamptz NOT NULL DEFAULT now(),
  absolute_expires_at timestamptz NOT NULL,
  superseded_at       timestamptz,             -- set on rotation
  ip                  inet,
  user_agent_hash     bytea
);
CREATE INDEX IF NOT EXISTS session_account_idx ON portal_auth.session (account_id);
CREATE INDEX IF NOT EXISTS session_expiry_idx  ON portal_auth.session (absolute_expires_at);

CREATE TABLE IF NOT EXISTS portal_auth.email_token (
  token_hash  bytea PRIMARY KEY,
  account_id  uuid NOT NULL REFERENCES portal_auth.account(id) ON DELETE CASCADE,
  kind        text NOT NULL CHECK (kind IN ('verify','reset')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  expires_at  timestamptz NOT NULL,
  consumed_at timestamptz
);

-- ---------------------------------------------------------------------------
-- Password-reset tokens — self-service "forgot password", emailed via the n8n
-- Portal Mailer webhook (the portal itself holds no mail credentials).
--
-- token_hash is sha256(secrets.token_urlsafe(32)); the raw token is emailed to
-- the account holder and NEVER persisted, so a read-only DB compromise cannot
-- reset anyone's password. Tokens are single-use (used_at) and short-lived
-- (expires_at, 1 hour). A successful reset consumes the token, writes the new
-- Argon2 hash and supersedes EVERY existing session for the account, so a stolen
-- session cannot outlive the reset. Kept as its own table (not email_token) so
-- the reset flow's invariants are legible in one place.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_auth.password_reset (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  account_id  uuid NOT NULL REFERENCES portal_auth.account(id) ON DELETE CASCADE,
  token_hash  bytea NOT NULL UNIQUE,   -- sha256(raw token); plaintext never stored
  created_at  timestamptz NOT NULL DEFAULT now(),
  expires_at  timestamptz NOT NULL,
  used_at     timestamptz
);
CREATE INDEX IF NOT EXISTS password_reset_account_idx ON portal_auth.password_reset (account_id);
CREATE INDEX IF NOT EXISTS password_reset_expiry_idx  ON portal_auth.password_reset (expires_at);

-- ---------------------------------------------------------------------------
-- Disclosure ledger. Every panel request, including refusals. This is the
-- evidence that turns DPIA risk R5 from 'procedural, unenforced' into
-- 'technical, with an audit trail'.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_auth.query_log (
  id               bigserial PRIMARY KEY,
  at               timestamptz NOT NULL DEFAULT now(),
  session_id       uuid,
  account_id       uuid,
  route            text NOT NULL,
  -- A manifest key, never a raw predicate. It may carry an area selection as
  -- 'all;areas=2200,2440' — a sorted, validated list of four-digit postcodes,
  -- capped at MAX_AREAS. Areas are the one filter a caller composes freely
  -- rather than choosing from the manifest, so recording which sets were asked
  -- for is what makes someone walking the lattice visible in this log instead
  -- of invisible between its lines.
  cohort_key       text,
  cohort_n         integer,
  cells_returned   integer,
  cells_suppressed integer,
  min_cell_n       integer,
  outcome          text NOT NULL
                     CHECK (outcome IN ('served','cohort_suppressed','not_in_manifest','error')),
  latency_ms       integer
);
CREATE INDEX IF NOT EXISTS query_log_at_idx      ON portal_auth.query_log (at DESC);
CREATE INDEX IF NOT EXISTS query_log_account_idx ON portal_auth.query_log (account_id, at DESC);

-- ---------------------------------------------------------------------------
-- Hash-chained audit log. hash = sha256(prev_hash || canonical_json(row - hash)),
-- so a deletion or edit anywhere breaks the chain and `make audit-verify` fails.
--
-- NEVER written here: passwords, plaintext invite codes, session tokens, email
-- tokens, or any participant free text. A failed login for an unknown address
-- records sha256(email_norm), not the address.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_auth.audit_event (
  id               bigserial PRIMARY KEY,
  occurred_at      timestamptz NOT NULL DEFAULT now(),
  actor_account_id uuid,
  actor_role       text,
  actor_tenant_id  uuid,
  session_id       uuid,
  event_type       text NOT NULL,
  outcome          text NOT NULL CHECK (outcome IN ('success','failure','denied')),
  target_type      text,
  target_id        text,
  ip               inet,
  user_agent_hash  bytea,
  request_id       uuid,
  detail           jsonb NOT NULL DEFAULT '{}'::jsonb,
  prev_hash        bytea,
  hash             bytea NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_occurred_idx ON portal_auth.audit_event (occurred_at DESC);

-- Rate limiting state (spec §6.6). Per-IP bucket and per-account backoff.
CREATE TABLE IF NOT EXISTS portal_auth.rate_bucket (
  bucket_key  text PRIMARY KEY,       -- 'ip:1.2.3.4:login' | 'acct:<uuid>:login'
  tokens      real NOT NULL,
  updated_at  timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Login brute-force lockout (spec §6.6). A fixed-window failure counter keyed on
-- the client IP — NEVER on email, so a lockout can never reveal that an account
-- exists. Kept OUT of audit_event on purpose: that log is an append-only hash
-- chain the API cannot rewrite, whereas this counter must be reset on a
-- successful login and rolled over as its window expires. login() reads it
-- BEFORE running Argon2, returning 429 with Retry-After, so a locked IP also
-- cannot use the endpoint as a CPU-DoS against the KDF.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_auth.login_throttle (
  ip             inet PRIMARY KEY,
  failures       integer     NOT NULL DEFAULT 0,
  window_start   timestamptz NOT NULL DEFAULT now(),
  last_failed_at timestamptz NOT NULL DEFAULT now()
);
