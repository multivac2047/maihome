-- MAI-Home Portal — portal_agg tables.
--
-- Holds de-identified respondent rows plus the enumerated cohort manifest.
-- Suppression is applied at REQUEST time from these rows (spec C2), which is
-- why per-respondent granularity survives here: pre-baking every filter
-- combination explodes combinatorially, while bounding the filter VOCABULARY
-- achieves the same audit guarantee.
--
-- What is absent is the point. No telegram_id, username, chat_id, name, house
-- number, street, free text, or timestamp precise enough to align with the
-- bot's logs. A respondent here is a surrogate integer, a handful of coarse
-- bands, and the four-digit postcode area they told the study they live in.
--
-- PC4 WAS ABSENT AND NOW IS NOT, and that is a deliberate, recorded change
-- rather than drift. A housing association owns specific streets, so a portal
-- that can only answer "the Antwerp region" cannot answer the only question it
-- is asked. PC4 is the granularity the study collected and consented to; it is
-- an area of a few thousand households, not an address. What protects people is
-- not that the cube forgets the postcode but that the API never publishes a
-- count derived from it without the same k-anonymity, complementary suppression
-- and rounding every other cell passes through — and, under the association
-- profile, most of these areas hold one person and therefore publish
-- nothing at all. The research profile publishes them exactly, which is the
-- controller reading their own respondents on their own machine.
\set ON_ERROR_STOP on

-- ---------------------------------------------------------------------------
-- respondent_dim — one row per consented respondent, de-identified.
--
-- `rid` is a per-BUILD surrogate. It is deliberately NOT stable across builds:
-- a stable pseudonym would let someone correlate two published cubes at the
-- individual level, which is the differencing attack wearing a different hat.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_agg.respondent_dim (
  build_id     bigint  NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  rid          integer NOT NULL,

  -- The closed filter whitelist (spec §4.3). Exactly five dimensions, and
  -- adding a sixth is a spec change, not a configuration change.
  country      text,          -- 'BE' | 'NL'  (normalised from free text)
  region       text,          -- country + PC1, e.g. 'BE-2'. NULL when quarantined.
  hh_size_band text,          -- '1' | '2' | '3-4' | '5+'
  home_type    text,          -- coarse dwelling category
  tenure       text,          -- utilities-in-rent derived, proxy for tenancy

  -- AREA placement. `pc4` is the only one of these that filters; the other
  -- three are presentation, derived from the PC4 CENTROID and so never finer
  -- than pc4 itself. All four are NULL for a respondent whose postcode did not
  -- resolve — they keep their region, their answers and their place in every
  -- denominator, because dropping a person over one malformed field biases
  -- every other figure.
  --
  -- pc4 is NOT a member of the closed filter whitelist above, deliberately.
  -- The whitelist bounds the cohort MANIFEST, which enumerates every reachable
  -- combination in advance, so admitting pc4 at depth 2 would multiply that
  -- lattice by one factor per postcode area — a couple of dozen here — and fill
  -- it with cohorts of one. Area selection is instead applied as
  -- an orthogonal restriction whose cohort size is computed at request time and
  -- checked against COHORT_FLOOR before anything is published.
  pc4          text CONSTRAINT respondent_dim_pc4_shape CHECK (pc4 ~ '^[1-9][0-9]{3}$'),
  place_name   text,          -- GeoNames name of the PC4 centroid, e.g. 'Herentals'
  map_x        numeric(7,2),  -- position in the map's 400x611 viewBox, jittered
  map_y        numeric(7,2),  --   per rid so co-located dots stay countable

  -- Non-filterable attributes, available as measures only.
  lang         char(2),
  has_health   boolean,       -- q5; MEASURE ONLY, prohibited as a filter (PRIV-11)

  -- Recruitment date. Both columns were previously added to the live database
  -- by hand and never written back here, so a deploy from this file produced a
  -- table that load.py could not insert into.
  --
  -- joined_date is stored at DAY resolution but is NEVER published at day
  -- resolution as a count. Sign-ups land on 5 days across a 42-day window
  -- (13, 1, 18, 6, 2 people), so a per-day count publishes two cells below the
  -- k-anonymity floor, and the 37 empty days publish an exact-zero pattern that
  -- brackets every respondent's join window. The API emits a CUMULATIVE series
  -- rounded to ROUNDING_BASE instead, which carries the shape without ever
  -- exposing a single day's increment.
  joined_month text,          -- 'YYYY-MM'
  joined_date  date,          -- exact day; published only via a rounded cumulative curve

  PRIMARY KEY (build_id, rid)
);

-- CREATE TABLE IF NOT EXISTS does nothing to a table that already exists, so a
-- column added here alone never reaches a deployed database — which is exactly
-- how joined_month and joined_date came to exist in production and not in this
-- file. Every column added after the first deploy is therefore repeated as an
-- idempotent ALTER, and `make db-apply` converges an old database instead of
-- silently agreeing with it.
ALTER TABLE portal_agg.respondent_dim ADD COLUMN IF NOT EXISTS pc4        text;
ALTER TABLE portal_agg.respondent_dim ADD COLUMN IF NOT EXISTS place_name text;
ALTER TABLE portal_agg.respondent_dim ADD COLUMN IF NOT EXISTS map_x      numeric(7,2);
ALTER TABLE portal_agg.respondent_dim ADD COLUMN IF NOT EXISTS map_y      numeric(7,2);
DO $$ BEGIN
  ALTER TABLE portal_agg.respondent_dim
    ADD CONSTRAINT respondent_dim_pc4_shape CHECK (pc4 ~ '^[1-9][0-9]{3}$');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS respondent_dim_filters_idx
  ON portal_agg.respondent_dim (build_id, country, region, hh_size_band, home_type, tenure);

-- Area selection filters on (build_id, pc4) and nothing else.
CREATE INDEX IF NOT EXISTS respondent_dim_pc4_idx
  ON portal_agg.respondent_dim (build_id, pc4);

-- ---------------------------------------------------------------------------
-- dim_place — the FROZEN vocabulary of the map's area layer: every postcode in
-- which any respondent of this build lives, and where to draw it.
--
-- It is a dimension for the same reason dim_topic and dim_option are. Building
-- the map's key set from the postcodes a SELECTION happens to touch makes the
-- emitted set equal the support set, and a reader who watches Kerkrade
-- disappear when they filter has learned something about the one person in
-- Kerkrade that suppressing the count does not conceal. The vocabulary is fixed
-- by the build; only the counts move.
--
-- x/y are the PC4 CENTROID projected into the map's 400x611 viewBox — the
-- centre of a postcode area of a few thousand households, not an address. The
-- per-respondent map_x/map_y above are this point plus a deterministic offset,
-- so that five people in 2200 render as five countable dots.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_agg.dim_place (
  build_id bigint NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  cc       text   NOT NULL,     -- 'be' | 'nl'; the schemes overlap numerically
  pc4      text   NOT NULL,
  place    text   NOT NULL,     -- GeoNames name of the centroid
  x        numeric(7,2) NOT NULL,
  y        numeric(7,2) NOT NULL,
  PRIMARY KEY (build_id, cc, pc4)
);

-- ---------------------------------------------------------------------------
-- fact_answer — long-format answers, option INDICES not labels.
--
-- Indices come from the button telemetry, which is immutable against the label
-- drift that corrupts answers.answer on q6/q8/q13/q14/q17 (40-92% mismatch).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_agg.fact_answer (
  build_id bigint  NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  rid      integer NOT NULL,
  q_num    smallint NOT NULL CHECK (q_num BETWEEN 2 AND 17),
  opt_idx  smallint NOT NULL,
  PRIMARY KEY (build_id, rid, q_num, opt_idx)
);
CREATE INDEX IF NOT EXISTS fact_answer_q_idx ON portal_agg.fact_answer (build_id, q_num, opt_idx);

-- Option labels, EN + NL, resolved at build time from questions.options /
-- options_nl by position. Frozen into the build so a later label edit in the
-- source cannot retroactively change what a published figure meant.
CREATE TABLE IF NOT EXISTS portal_agg.dim_option (
  build_id bigint   NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  q_num    smallint NOT NULL,
  opt_idx  smallint NOT NULL,
  label_en text     NOT NULL,
  label_nl text     NOT NULL,
  PRIMARY KEY (build_id, q_num, opt_idx)
);

CREATE TABLE IF NOT EXISTS portal_agg.dim_question (
  build_id      bigint   NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  q_num         smallint NOT NULL,
  question_type text     NOT NULL,
  text_en       text     NOT NULL,
  text_nl       text     NOT NULL,
  panel         text,        -- which dashboard panel consumes it
  touches_health boolean NOT NULL DEFAULT false,
  PRIMARY KEY (build_id, q_num)
);

-- ---------------------------------------------------------------------------
-- Concerns — derived from free text by a FROZEN taxonomy. Respondent-level
-- counts only; no message counts (one voluble respondent must not look like a
-- trend), and no text of any kind.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_agg.fact_concern (
  build_id   bigint  NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  rid        integer NOT NULL,
  topic_code text    NOT NULL,        -- must be a member of topics.yaml (PRIV-08)
  stance     text    NOT NULL CHECK (stance IN ('asserted_defect','info_request','neutral')),
  PRIMARY KEY (build_id, rid, topic_code, stance)
);

CREATE TABLE IF NOT EXISTS portal_agg.dim_topic (
  build_id   bigint NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  topic_code text   NOT NULL,
  label_en   text   NOT NULL,
  label_nl   text   NOT NULL,
  sort_order integer NOT NULL DEFAULT 0,
  PRIMARY KEY (build_id, topic_code)
);

-- Sentiment valence, alongside stance rather than instead of it. Both this and
-- fact_safety below existed in the live database and in NEITHER ddl file, so a
-- deploy from db/ produced a schema the loader could not write to. Same drift
-- as joined_month; declared here now.
CREATE TABLE IF NOT EXISTS portal_agg.fact_valence (
  build_id   bigint  NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  rid        integer NOT NULL,
  topic_code text    NOT NULL,
  valence    text    NOT NULL CHECK (valence IN ('positive','neutral','negative')),
  PRIMARY KEY (build_id, rid, topic_code, valence)
);

-- Guardrail activity, as COUNTS with no rid and no content: an association sees
-- that a guardrail fired, never who tripped it or what they wrote. Deliberately
-- unfilterable — giving it a rid so it could follow a selection would, under the
-- research profile, attribute a content flag to an identifiable household.
CREATE TABLE IF NOT EXISTS portal_agg.fact_safety (
  build_id   bigint  NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  event_type text    NOT NULL,
  severity   text    NOT NULL,
  n          integer NOT NULL CHECK (n > 0),

  -- Whether anything actually STOPPED the message at the time.
  --
  -- true  a control fired and the message was blocked; "blocked" and "refused"
  --       are true statements about it
  -- false detected retrospectively by scanning text that already went through.
  --       Nothing refused it and the assistant may have answered it.
  --
  -- The panel summed both into "5 blocked attempts / all refused", which
  -- overstated what the guardrails caught. An association reading that
  -- concludes the channel is covered when part of it is not monitored at all.
  enforced   boolean NOT NULL DEFAULT true,

  PRIMARY KEY (build_id, event_type, severity)
);

-- Post-deploy column, repeated as an idempotent ALTER for databases created
-- before it existed.
ALTER TABLE portal_agg.fact_safety
  ADD COLUMN IF NOT EXISTS enforced boolean NOT NULL DEFAULT true;

-- Device / system challenge, fusing structured answers (q9/q10/q12/q13/q16)
-- with free-text mentions. Respondent-level.
CREATE TABLE IF NOT EXISTS portal_agg.fact_device_challenge (
  build_id    bigint  NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  rid         integer NOT NULL,
  device_code text    NOT NULL,
  source      text    NOT NULL CHECK (source IN ('asserted','asked','structured','freetext','both')),
  PRIMARY KEY (build_id, rid, device_code)
);

CREATE TABLE IF NOT EXISTS portal_agg.dim_device (
  build_id    bigint NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  device_code text   NOT NULL,
  label_en    text   NOT NULL,
  label_nl    text   NOT NULL,
  PRIMARY KEY (build_id, device_code)
);

-- ---------------------------------------------------------------------------
-- cohort_manifest — the complete, enumerable set of views an association can
-- ever request. A cohort_key absent from here returns 404 with NO query run
-- (PRIV-13). This table IS the auditable artefact: hand it to a reviewer and
-- they have the permanent list of everything the portal can disclose.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_agg.cohort_manifest (
  build_id   bigint NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  cohort_key text   NOT NULL,
  filters    jsonb  NOT NULL,
  depth      smallint NOT NULL CHECK (depth <= 2),   -- PRIV-12, enforced by the DB
  cohort_n   integer  NOT NULL,
  publishable boolean NOT NULL,          -- false when below COHORT_FLOOR
  PRIMARY KEY (build_id, cohort_key)
);

-- ---------------------------------------------------------------------------
-- Curated advice. The source corpus is contaminated with civil-defence content
-- carrying the HIGHEST feasibility scores in the table (Bomb Attacks 9.70 vs
-- ~8.5 for housing measures), so an unfiltered ranking would advise a housing
-- association to invest in attack preparedness. Only whitelisted scenarios are
-- loaded, and `expert_rated` records whether a human has actually scored it —
-- the bundled annotation tool rated 3 rows of 5,770.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_agg.advice (
  build_id     bigint NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  advice_id    integer NOT NULL,
  situation    text NOT NULL,
  scenario     text NOT NULL,
  sub_scenario text,
  text_en      text NOT NULL,
  text_nl      text,
  feasibility  numeric(4,2),
  usefulness   numeric(4,2),
  expert_rated boolean NOT NULL DEFAULT false,
  PRIMARY KEY (build_id, advice_id)
);

-- ---------------------------------------------------------------------------
-- Which measure illustrates which stated need, and how well it fits.
--
-- The example measure on a need card used to be picked by
-- `WHERE scenario = <hand-mapped bucket> ORDER BY advice_id LIMIT 1 OFFSET n`,
-- which is how "Inefficient heating/cooling or insulation" came to be
-- illustrated with advice about leaving a bathroom tap running. The choice is
-- now made at BUILD time by cosine similarity between the need label and the
-- advice document (etl/maihome_etl/nlp/embed.py) and frozen here, so the API
-- reads a row rather than ranking anything, and so the decision can be audited
-- long after the model that made it was last run.
--
-- Ranks beyond 1 are stored on purpose: seeing the runners-up is the only cheap
-- way to tell a genuine fit from the least-bad of a poor field. `score` is the
-- cosine, kept for the same reason. It is NOT feasibility or usefulness, which
-- are model output with 88% of the corpus at 9-10 and are never ranked on.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_agg.advice_match (
  build_id   bigint   NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  q_num      smallint NOT NULL,
  opt_idx    smallint NOT NULL,
  match_rank smallint NOT NULL CHECK (match_rank >= 1),
  advice_id  integer  NOT NULL,
  score      numeric(6,4) NOT NULL,
  PRIMARY KEY (build_id, q_num, opt_idx, match_rank),
  -- The measure must exist in the SAME build. A match pointing at a row the
  -- whitelist dropped would render an empty card with a working "all measures"
  -- link beside it.
  FOREIGN KEY (build_id, advice_id)
    REFERENCES portal_agg.advice (build_id, advice_id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- Where a need card's "all N measures for X" link leads.
--
-- A separate decision from advice_match, and it has its own table because it is
-- one row per NEED rather than one per rank. It used to have no table at all:
-- the link went to whichever scenario the rank-1 measure happened to be filed
-- under, which made a browsable set of a few hundred rows a side effect of one
-- row's metadata. Measured on build 30, that sent "I want to use less water" to
-- `Appliances and Light` (360 rows, 14 mentioning water) while `Water Use` (200
-- rows, 183 mentioning water) was unreachable from the card, and sent
-- "Too noisy" to `Air Quality Concerns` rather than to `Comfort and Noise`.
--
-- `scenario` is now a plurality vote of the need's 20 closest rows, and
-- `support` / `ranked` record the margin — a link carried by 6 of 20 is a
-- weaker claim than one carried by 16, and a reader of this table should be
-- able to see which they are looking at. No foreign key can express "a scenario
-- present in this build", so etl/maihome_etl/load.py checks it instead.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_agg.advice_need_link (
  build_id bigint   NOT NULL REFERENCES portal_agg.build(id) ON DELETE CASCADE,
  q_num    smallint NOT NULL,
  opt_idx  smallint NOT NULL,
  scenario text     NOT NULL CHECK (scenario <> ''),
  support  smallint NOT NULL CHECK (support >= 1),
  ranked   smallint NOT NULL CHECK (ranked >= support),
  PRIMARY KEY (build_id, q_num, opt_idx)
);

-- ---------------------------------------------------------------------------
-- refresh_state — the incremental pipeline's cursor and circuit breaker.
-- Exactly one row.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_agg.refresh_state (
  id                  boolean PRIMARY KEY DEFAULT true CHECK (id),
  -- Watermarks into the SOURCE database. No work is done when these have not
  -- moved, which is what makes "refresh after every interaction" cheap.
  last_chat_id        bigint  NOT NULL DEFAULT 0,
  last_answer_at      timestamptz,
  last_user_count     integer NOT NULL DEFAULT 0,

  -- Staging advances freely; publication is gated on MIN_NET_COHORT_DELTA.
  staged_build_id     bigint REFERENCES portal_agg.build(id) ON DELETE SET NULL,
  published_build_id  bigint REFERENCES portal_agg.build(id) ON DELETE SET NULL,
  published_cohort_n  integer NOT NULL DEFAULT 0,

  last_attempt_at     timestamptz,
  last_success_at     timestamptz,
  consecutive_failures integer NOT NULL DEFAULT 0,
  breaker_open_until  timestamptz,      -- fallback: serve last-good until this passes
  last_error          text
);
INSERT INTO portal_agg.refresh_state (id) VALUES (true) ON CONFLICT DO NOTHING;

-- Every refresh attempt, for operability and for the DPIA trail.
CREATE TABLE IF NOT EXISTS portal_agg.refresh_log (
  id            bigserial PRIMARY KEY,
  at            timestamptz NOT NULL DEFAULT now(),
  trigger       text NOT NULL,        -- 'watermark' | 'schedule' | 'manual' | 'retry'
  outcome       text NOT NULL CHECK (outcome IN
                  ('no_change','staged','published','gate_held','failed','breaker_open')),
  source_rows   integer,
  cohort_n      integer,
  cohort_delta  integer,
  duration_ms   integer,
  detail        text
);
CREATE INDEX IF NOT EXISTS refresh_log_at_idx ON portal_agg.refresh_log (at DESC);

-- The ETL classifies a free-text device mention as 'asserted' (the resident
-- reports a defect) or 'asked' (the resident asks about it). Existing
-- databases created before these two values existed get the wider check here.
ALTER TABLE portal_agg.fact_device_challenge DROP CONSTRAINT IF EXISTS fact_device_challenge_source_check;
ALTER TABLE portal_agg.fact_device_challenge ADD CONSTRAINT fact_device_challenge_source_check
  CHECK (source IN ('asserted','asked','structured','freetext','both'));
