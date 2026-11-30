-- MAI-Home Portal — portal_agg schema.
-- M1 placeholder: the aggregate tables (respondent_dim, cohort_manifest,
-- figure cells) land in M3 with the ETL. The schema and its grant posture are
-- established now so 30_grants.sql is correct from the first apply.
\set ON_ERROR_STOP on

-- Build provenance. Every published cube carries a named human approver —
-- the control that makes DPIA R5 accountable rather than merely procedural.
CREATE TABLE IF NOT EXISTS portal_agg.build (
  id            bigserial PRIMARY KEY,
  built_at      timestamptz NOT NULL DEFAULT now(),
  source_mode   text NOT NULL CHECK (source_mode IN ('synthetic','real')),
  cohort_n      integer NOT NULL,
  etl_version   text NOT NULL,
  taxonomy_hash text NOT NULL,
  approved_by   text,          -- NULL until a named human approves a real build
  approved_at   timestamptz,

  -- The disclosure profile the cube was BUILT under.
  --
  -- Load-bearing, not provenance decoration. cohort_manifest.publishable is
  -- precomputed with the build-time cohort floor, so a cube built under
  -- `research` (floor 1) and then served by an `association` API would present
  -- thin cohorts as publishable and leak. The API compares this against its own
  -- runtime profile at startup and refuses the unsafe combination.
  disclosure_profile text NOT NULL DEFAULT 'association'
    CHECK (disclosure_profile IN ('association','research')),

  is_live       boolean NOT NULL DEFAULT false,
  notes         text
);

-- Exactly one live build at a time. Cube versioning is a differencing channel:
-- v1 at n=41 and v2 at n=45 together isolate the four new respondents.
CREATE UNIQUE INDEX IF NOT EXISTS build_one_live
  ON portal_agg.build ((is_live)) WHERE is_live;
