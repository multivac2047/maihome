All designer claims verified against the live database. Several were wrong; the spec below uses my own measurements.

---

# MAI-Home Housing Association Portal — Engineering Specification v1.0

**Status:** Decided. Hand to implementer.
**Author:** Lead architect (synthesis of six specialist designs + independent verification against live `maihome_data`, 2026-08-06)
**Project root:** `/data/maihomestorage/maihome/`
**New code lives at:** `/data/maihomestorage/maihome/portal/`

---

## 0. VERIFIED GROUND TRUTH

Every number below was measured by me directly against the live database today. Where designers disagreed, this section is authoritative. **Do not trust any figure not in this table.**

### 0.1 Cohort

| Fact | Value | Notes |
|---|---|---|
| `users` rows | 41 | |
| `users.consent = true` | **40** | 1 user has `consent = false` |
| `consent_status` rows | 48 | all `accepted`, covering **40 distinct users** |
| Users with `consent=true` but no `consent_status` row | **0** | |
| Users with `consent=false` but a `consent_status` row | **0** | |
| **Authoritative cohort N** | **40** | The two sources *agree exactly on membership*. One designer claimed they conflict — they do not; `consent_status` merely has 8 duplicate rows. |
| Language | 39 nl / 2 en | EN stratum is n=2 and is **never** publishable as a group |

### 0.2 Questions

17 questions, `q_num` 1–17. `options` and `options_nl` are **equal-length and index-aligned for all 16 closed questions** (verified). q1 is free text.

| q | type | opts | q | type | opts |
|---|---|---|---|---|---|
| 1 | text | — | 10 | multi_select | 6 |
| 2 | choice | 4 | 11 | multi_select | 4 |
| 3 | choice | 6 | 12 | multi_select | 7 |
| 4 | choice | 6 | 13 | multi_select | 4 |
| 5 | multi_select | 7 | 14 | choice | 5 |
| 6 | multi_select | 13 | 15 | multi_select | 6 |
| 7 | choice | 7 | 16 | multi_select | 6 |
| 8 | multi_select | 7 | 17 | choice | 5 |
| 9 | multi_select | 8 | | | |

### 0.3 CRITICAL DEFECT — answer label drift

`answers.answer` stores localized **label text** (multi-selects as a JSON array of label strings). Those labels have drifted from `questions.options`/`options_nl`. Measured exact-match rate of stored values against `options ∪ options_nl`:

| q | matched / total | q | matched / total |
|---|---|---|---|
| q2 | 40/40 | q11 | 32/35 |
| q3 | 40/40 | q12 | 51/56 |
| q4 | 29/40 | **q13** | **13/38** |
| q5 | 49/56 | **q14** | **10/36** |
| **q6** | **25/65** | q15 | 22/37 |
| q7 | 37/38 | q16 | 44/44 |
| **q8** | **21/36** | **q17** | **3/36** |
| q9 | 32/37 | q10 | 39/41 |

**A naive `JOIN ON answer = option` silently discards 40–92% of responses on the four most decision-relevant questions** (barriers, electricity, priority, decision-maker) and then reports percentages of the rump as if they were the whole.

### 0.4 THE FIX — button indices (verified, load-bearing)

`chat_history` contains the bot's own button telemetry, which encodes **positional option indices**:

```
[button] msopt_<qidx>_<optidx>   — 539 rows, multi_select selections
[button] answer_<qidx>_<optidx>  — 253 rows, choice selections
[button] msdone_<qidx>           — 385 rows, multi_select completion
[button] consent_yes             —  48 rows
[button] lang_nl | lang_en       —  43 rows
```

**`q_num = qidx + 1`** — verified: observed `msdone_` qidx values are exactly `{4,5,7,8,9,10,11,12,14,15}`, which is precisely the set of multi_select `q_num`s `{5,6,8,9,10,11,12,13,15,16}` minus one.

Button-derived option cardinality matches `questions.options` length **exactly for every question**, and respondent counts match or exceed the `answers` path:

| q | btn users | `answers` users | btn distinct opts | `options` len |
|---|---|---|---|---|
| 3 | 40 | 40 | 6 | 6 |
| 4 | 40 | 40 | 6 | 6 |
| 5 | 39 | 38 | 7 | 7 |
| 6 | 34 | 34 | 13 (max_idx 12) | 13 |
| 7 | 38 | 38 | 7 | 7 |
| 8 | 32 | 30 | 7 | 7 |
| 9 | 35 | 35 | 8 (max_idx 7) | 8 |
| 10 | 34 | 34 | 6 | 6 |
| 11 | 34 | 34 | 4 | 4 |
| 12 | 35 | 35 | 7 | 7 |
| 13 | 35 | 35 | 4 | 4 |
| 14 | 36 | 36 | 5 | 5 |
| 15 | 30 | 28 | 6 | 6 |
| 16 | 33 | 33 | 5 (max_idx 4) | ≤6 |
| 17 | 36 | 36 | 5 (max_idx 4) | 5 |

**`qidx = 32` also appears** in `answer_` payloads (40 users, 2 options) — this is the consent prompt, **not** a question. It must be excluded by an explicit `q_num BETWEEN 2 AND 17` filter.

**Decision: button indices are the primary and authoritative source for all 16 closed questions. `answers.answer` label text is used only for reconciliation reporting and is never counted.**

### 0.5 Geography

q1 raw values: 29 distinct. **24 have n=1.** Two at n=5, three at n=2 (the specific postcodes are withheld here: naming a place alongside its respondent count is the disclosure this whole document exists to prevent). Three junk values:

- `/start`
- `1234AB` — a **full 6-character Dutch postcode**, which identifies ~20 addresses and is *more* identifying than PC4
- `Mijn woning koelt 's nachts heel erg af. Wat kan ik doen?`

Country (q2) raw: `België` (27), `Nederland` (11), `Netherlands` (2). Note the diacritic.

**country + PC1 rollup, 37 valid postcodes:**

| region | n | ≥ k=5? |
|---|---|---|
| BE-2 (Antwerpen) | **11** | ✅ |
| BE-3 (Limburg BE / Leuven-Hasselt) | **13** | ✅ |
| NL-6 (Limburg NL) | **8** | ✅ |
| BE-1 | 1 | ❌ |
| NL-1 | 2 | ❌ |
| NL-5 | 2 | ❌ |
| **pooled remainder** | **5** | ✅ (exactly k) |

PC1 alone is invalid: BE and NL postcode ranges both span 1000–9999, and `3200`/`3500`/`3720` are valid in both schemes. **Country must be resolved before PC4 is interpreted.**

### 0.6 Free text

| | |
|---|---|
| `chat_history` total | 1517 |
| `direction='assistant'` | **79** — assistant turns are largely **not persisted** |
| `direction='user'` | 1438 |
| ↳ `[button] …` telemetry | **1268** |
| ↳ `/command` | 41 |
| ↳ **genuine free text** | **129** (123 distinct after `(user_id, lower(trim(text)))` dedupe) |
| distinct free-text authors | **40** |
| messages ≥25 chars | 75, from 25 users |
| messages ≥40 chars | **61, from 21 users** |
| messages containing `?` | **48 (39%)** |

The brief's "1517 verbatim messages" is off by ~12×. **This is a ~120-message corpus, 95% Dutch, largely interrogative (advice requests to a chatbot, not affective statements).** Inductive topic modelling (BERTopic / LDA / NMF) is not viable and is banned (§8.4).

### 0.7 `synthetic_advice`

5770 rows, **123 distinct scenarios**. Contaminated with civil-defence content that carries the **highest feasibility scores in the table**:

| scenario | avg feasibility | avg usefulness |
|---|---|---|
| Bomb Attacks | 9.70 | 8.03 |
| Earthquakes | 9.65 | 9.05 |
| Terrorism-related Disruptions | 9.57 | 8.73 |
| Landslides & Avalanches | 9.55 | 8.55 |
| Chemical Attacks | 9.48 | 8.08 |
| *(housing measures)* | ~8.5–8.8 | — |

An unfiltered "top interventions" ranking would tell a housing association its best investment is nuclear-attack preparedness. **A curated whitelist is a correctness requirement, not polish.**

### 0.8 Environment

node v20.20.0 · npm 10.8.2 · python 3.10.12 · uv 0.10.6 · docker 29.2.1 · PostgreSQL 16 (container `maihome-postgres`, `127.0.0.1:5432`).
Ports **8088, 5173, 55432 verified free**. 8080 is Guacamole/tomcat, 8081 adminer, 3000 postgrest, 5678 n8n — all off-limits.
`migrations/2026-08-06_revoke_api_user.sql` already stripped `api_user`; its own comment prescribes the pattern this spec follows.

---

## 1. CONFLICT RESOLUTIONS

Each conflict is stated, decided, and justified. These are final.

### C1 — Map as hero, or map demoted?

- **Disclosure-control:** country-level coverage map only (2 shapes); all-or-nothing roll-up.
- **Product-definition & architecture:** demote the map; landing is a needs scorecard.
- **Dataviz:** 3 regions is a bar chart, not a map.

**DECIDED: The map is demoted from the hero slot but IS built, at country+PC1, showing exactly four buckets.** Landing view is the Needs & Barriers Scorecard.

**I reject disclosure-control's all-or-nothing roll-up.** Its motivation is correct — publishing only the surviving regions is back-solvable against the country margin — but the fix is not to destroy the map. The fix is to **pool the failing regions into a single bucket that itself clears k, and never publish a country margin alongside region counts.** Measured: pooled remainder = 5 = k. So the geography panel emits `BE-2:11, BE-3:13, NL-6:8, other:5` — a complete, non-differenceable partition of the 37 geocoded respondents.

This generalises to a testable rule (PRIV-GEO, §5) that also correctly refuses the dangerous cases. With `country=BE` active: regions 11 and 13 both clear k, but the remainder is 1 → **the entire geography panel suppresses**. With `country=NL`: remainder is 4 → **suppresses**. The rule is general, not a special case, and it survives cohort growth without code change.

**Why demote despite building it:** the map is the object that most strongly invites the question the data cannot answer ("who lives there?") and most weakly answers the one the association has ("what do we fix first?"). Three regions, two of which are Limburg on either side of a border, is context — not a headline.

### C2 — Static signed cube, or live query API?

- **Disclosure-control:** delete the query engine; ship a precomputed Ed25519-signed `cube.json`; an uncleared combination must have no code path.
- **Architecture:** live FastAPI over a de-identified `respondent_dim`; pre-baking a filter lattice explodes combinatorially.

**DECIDED: Live FastAPI over `portal_agg.respondent_dim`, PLUS a build-time enumerated, committed cohort manifest.**

Disclosure-control's real requirement is *"the set of reachable cells is finite, enumerable, and auditable before deployment."* That does not require deleting the query engine — it requires **bounding the filter vocabulary**. So:

- Filter dimensions are a **closed whitelist of 5** (§4.3).
- **Maximum 2 active filter dimensions.** This directly implements disclosure-control's own measured finding that 34 of 40 respondents are unique on three ordinary attributes. Depth ≤2 is not conservatism; it is the maximum the data bears.
- The ETL enumerates the **entire reachable lattice** (a few hundred cohorts) into `portal_agg.cohort_manifest` and writes a diffable `disclosure_report.json`. A reviewer can be handed the complete, permanent list of what an association can ever see — which was the actual goal.
- Requests carry a `cohort_key`; a key absent from the manifest returns **404 with no computation performed**.

We get auditability *and* the interactive filter tool the user asked for.

### C3 — Sentiment: cut, or build?

- **Product-definition:** cut entirely; 48 prose messages cannot support it.
- **NLP:** replace valence with a three-signal "Concern Profile"; the corpus is interrogative, not affective.
- **Dataviz:** diverging stacked bars in absolute counts.

**DECIDED: Build the Concern Profile. Do not ship valence as a primary metric. Do not title any panel "Sentiment".**

Cutting entirely is under-delivery — the user asked for this explicitly and there *is* real signal (61 messages ≥40 chars from 21 users). Shipping mean-valence-per-topic is fabrication: 39% of the corpus is questions, and a neutral question about bathroom mould scoring "neutral" tells an asset owner nothing.

The panel is **"Concerns raised in conversations" / "Zorgen uit gesprekken"** and reports per topic: (a) distinct users asserting a defect, (b) distinct users asking an unresolved question, (c) distinct users mentioning it neutrally. Rendered as diverging stacked bars **in absolute counts**, centred on the neutral band — dataviz's encoding, NLP's semantics. A single valence tile may appear, visually demoted, explicitly labelled low-confidence.

### C4 — k threshold and health handling

**DECIDED:**
- **k = 5** baseline for any published cell.
- **k = 10** for any cell whose measure touches q5 (health) — Art. 9 special-category data.
- **Cohort floor = 10** respondents. Below this the *entire response* suppresses, not individual panels.
- **q5 is a MEASURE ONLY. It is prohibited as a filter dimension.**

The last point overrides product-definition's `FILT-1`, which listed health-condition presence as a filterable dimension. Disclosure-control is right: removing health from the filter vocabulary makes `PC4 ∧ health ∧ lives-alone` *unexpressible* rather than merely suppressed, and suppression itself leaks through the pattern of its refusals. There is no legitimate association use case requiring it.

### C5 — Python or Node backend?

- **Auth designer:** Node 20 + Fastify.
- **Architecture:** single Python FastAPI.

**DECIDED: Python 3.10 + FastAPI.**

The suppression logic is the most safety-critical code in the product. The ETL must be Python (NLP). A Node API forces a **second implementation of suppression**, and two implementations of a privacy rule always drift. One Python process imports `packages/privacy` for both the batch and the request path, and one property-test suite covers both. Two runtimes also double the maintenance surface for a research team of one.

The auth design translates without loss: `argon2-cffi` for Argon2id, `secrets` for token generation, server-side sessions in Postgres.

### C6 — Cohort denominator: 40 or 41?

**DECIDED: 40.** Measured — the two consent sources agree exactly on membership. One user has `consent=false` and has no `consent_status` row. Cohort root is `users.consent = true`. `41` never appears in the product.

### C7 — `1234AB` handling

- **Disclosure-control / dataviz:** truncate to `6412`.
- **Architecture:** discard the geography entirely.

**DECIDED: Quarantine the respondent from geography. Do not truncate.**

Truncating silently adds a respondent to NL-6 on the basis of letters that were never lawfully collected for that purpose; the difference between n=37 and n=38 is immaterial. The respondent's answers to q2–q17 are retained in full. Separately, §11 records a **governance recommendation** (not a code requirement) that the researcher scrub the source value — that is an Art. 5(1)(c) minimisation obligation independent of this portal, and it is not engineering's call to modify research data.

### C8 — Where do `portal_agg` / `portal_auth` live?

- **Architecture:** new schemas inside `maihome_data`, separated by GRANT.
- **Disclosure-control:** the web tier must hold *no credential* to the source at all.

**DECIDED: a separate database in a separate container — `maihome-portal-db` on `127.0.0.1:55432`, database `maihome_portal`.** This is my own call and it strictly dominates both proposals.

- "The API cannot reach `chat_history`" becomes a **physical fact**, not a grants fact. There is no credential on the API host that reaches `maihome_data`.
- The API can never take a lock on a table the live Telegram bot is writing to.
- Only the ETL holds both DSNs, and in `real` mode it reads a **restored backup**, not the live database.
- Cost: one container. Worth it.

### C9 — Verbatim quotes

Unanimous. **Never — not verbatim, not redacted, not paraphrased, not LLM-summarised.** The cube schema contains no field capable of carrying respondent-authored text. Topic labels come from a **frozen, hand-translated taxonomy checked into the repo**; an open-vocabulary label is a paraphrased quote wearing a hat.

### C10 — Runtime differencing detection

- **Auth / disclosure-control:** refuse queries whose cohort differs from a prior one by 1..k−1; session disclosure ledger with throttling.
- **Architecture:** flags this as producing confusing refusals in normal use.

**DECIDED: log, do not refuse, in v1.** The structural controls (5 whitelisted dimensions, depth ≤2, cohort floor 10, finite pre-audited lattice) bound the reachable set to a few hundred pre-cleared cohorts. Runtime delta-refusal on top of that produces false refusals during ordinary exploration for negligible marginal safety. `portal_auth.query_log` is **mandatory** and records every request including refusals; a `make audit-differencing` report is provided. Revisit if the cohort grows past ~200.

---

## 2. TECH STACK (decided)

| Layer | Choice | Version | Notes |
|---|---|---|---|
| API | **FastAPI + uvicorn** | fastapi ≥0.115, uvicorn[standard] | single process, binds `127.0.0.1:8088` |
| API runtime | **Python 3.10.12** | system | deps via **uv** |
| Validation | **pydantic v2** | ≥2.9 | `extra='forbid'` on every response model |
| DB driver | **psycopg[binary]** | v3 | two DSNs, two pools |
| Password KDF | **argon2-cffi** | ≥23.1 | Argon2id, params §6.3 |
| ETL | Python CLI (`maihome-portal`) | — | same monorepo, imports `packages/privacy` |
| NLP | **deterministic lexicon + rules**, `regex`, `unicodedata` | — | no transformers, no model download, no network |
| Frontend | **React 18 + TypeScript 5 + Vite 5** | — | binds `127.0.0.1:5173` |
| Charts | **visx** (`@visx/*`) + `d3-scale`, `d3-array` | — | SVG marks are real DOM nodes → focusable, ARIA-labelled |
| Map | **hand-rolled inline SVG, pre-projected paths at build time** | — | **no MapLibre, no Leaflet, no tiles** |
| i18n | **i18next + react-i18next + i18next-icu** | — | NL plural rules; 2 locales don't justify FormatJS |
| Routing | **react-router** v6 | — | filter state in URL |
| State | **TanStack Query** v5 | — | server-state only; no Redux |
| Styling | **plain CSS + CSS custom properties** | — | no CSS-in-JS (charts need resolved values at draw time) |
| Portal DB | **postgres:16** container `maihome-portal-db` | — | `127.0.0.1:55432`, db `maihome_portal` |
| Tests | pytest + hypothesis + pytest-asyncio; vitest; playwright; axe-core | — | |
| Contracts | pydantic → OpenAPI → `openapi-typescript` | — | generated file committed; CI fails on diff |

**Banned dependencies:** any CDN or external origin in the built bundle; map tile servers; HIBP API or any outbound call; BERTopic/gensim/scikit-learn topic models; transformers; PostgREST (not extended, not re-granted).

---

## 3. REPOSITORY LAYOUT

Everything new lives under `portal/`. **Nothing outside `portal/` is modified except one `.gitignore` stanza.**

```
/data/maihomestorage/maihome/portal/
├── README.md
├── Makefile                          # the only entry point the researcher uses
├── docker-compose.portal.yml         # name: maihome-portal
├── .env.portal.example               # committed
├── .env.portal                       # GITIGNORED
│
├── packages/
│   ├── privacy/                      # THE single suppression implementation
│   │   ├── __init__.py
│   │   ├── thresholds.py             # K_CELL, K_HEALTH, COHORT_FLOOR, MAX_FILTER_DEPTH
│   │   ├── suppress.py               # suppress_cells(), complementary_suppress()
│   │   ├── geography.py              # region_partition() — PRIV-GEO rule
│   │   ├── wilson.py                 # wilson_interval(k, n, z=1.96)
│   │   └── lattice.py                # enumerate_cohorts() -> manifest
│   └── contracts/                    # pydantic response models (shared)
│       ├── cells.py                  # Cell, Figure, PanelResponse
│       ├── dashboard.py
│       └── meta.py
│
├── apps/
│   ├── api/
│   │   ├── pyproject.toml
│   │   └── maihome_api/
│   │       ├── main.py               # app factory, startup assertions
│   │       ├── config.py             # pydantic-settings, fail-fast validators
│   │       ├── db.py                 # psycopg pool (portal_api DSN only)
│   │       ├── deps.py               # session, csrf, capability guards
│   │       ├── auth/
│   │       │   ├── passwords.py      # argon2id + semaphore(4)
│   │       │   ├── invites.py        # crockford32, HMAC, conditional UPDATE
│   │       │   ├── sessions.py       # opaque tokens, rotation, revocation
│   │       │   ├── csrf.py
│   │       │   ├── ratelimit.py      # per-IP bucket + per-account backoff
│   │       │   └── mail.py           # EmailTransport / SmtpTransport / FileTransport
│   │       ├── routers/
│   │       │   ├── auth.py
│   │       │   ├── admin.py
│   │       │   ├── needs.py          # /api/panels/needs
│   │       │   ├── homes.py
│   │       │   ├── health.py
│   │       │   ├── concerns.py
│   │       │   ├── geography.py
│   │       │   ├── measures.py
│   │       │   └── meta.py           # /api/meta/{data-quality,methodology,manifest}
│   │       └── responses.py          # ONLY place that builds a Cell for the wire
│   │
│   └── web/
│       ├── package.json
│       ├── vite.config.ts
│       ├── index.html                # contains the inline no-FOUC theme script
│       └── src/
│           ├── main.tsx
│           ├── app/{router.tsx,shell.tsx,header.tsx}
│           ├── api/generated.ts      # COMMITTED, CI-checked
│           ├── theme/{tokens.css,useChartTheme.ts,ThemeToggle.tsx}
│           ├── i18n/{index.ts,detect.ts}
│           ├── locales/{en,nl}/{common,auth,dashboard,homes,health,
│           │                    concerns,geography,measures,privacy,errors}.json
│           ├── charts/               # shared primitives — BUILD THESE FIRST
│           │   ├── HBar.tsx          # horizontal bar + ghost track + Wilson whisker
│           │   ├── Dumbbell.tsx
│           │   ├── DivergingStack.tsx
│           │   ├── CoocMatrix.tsx
│           │   ├── SuppressedMark.tsx
│           │   ├── Whisker.tsx
│           │   ├── GhostTrack.tsx
│           │   ├── Legend.tsx
│           │   ├── TableTwin.tsx
│           │   └── assertPublishable.ts
│           ├── components/{Card,Chip,Banner,StateBlock,MethodNote,NBadge}
│           ├── features/
│           │   ├── auth/  filters/  needs/  homes/  health/
│           │   ├── concerns/  geography/  measures/  about/
│           └── map/regions.svg.ts    # pre-projected paths, build-time generated
│
├── etl/
│   ├── pyproject.toml
│   ├── maihome_etl/
│   │   ├── cli.py                    # build | synth | verify | report
│   │   ├── extract.py                # portal_etl DSN, read-only
│   │   ├── buttons.py                # msopt_/answer_ parsing  ← THE canonical path
│   │   ├── reconcile.py              # buttons vs answers.answer drift report
│   │   ├── geo.py                    # country normalise, PC4 validate, PC1 rollup
│   │   ├── nlp/
│   │   │   ├── classify.py           # button|command|freetext
│   │   │   ├── codebook.py           # loads topics.yaml
│   │   │   ├── stance.py             # ASSERTED_DEFECT|INFO_REQUEST|BEHAVIOUR_REPORT
│   │   │   └── devices.py            # device/system lexicon
│   │   ├── advice.py                 # synthetic_advice whitelist filter
│   │   ├── aggregate.py              # builds respondent_dim + cohort_manifest
│   │   ├── load.py                   # writes portal_agg
│   │   └── synth.py                  # synthetic generator
│   ├── taxonomy/
│   │   ├── topics.yaml               # FROZEN, versioned, hand-translated
│   │   ├── devices.yaml
│   │   ├── stance_patterns.yaml
│   │   └── advice_whitelist.yaml
│   ├── crosswalks/                   # ONLY for reconciliation reporting
│   │   └── q{2..17}.yaml
│   └── geo/{be_pc1_region.csv,nl_pc1_region.csv}
│
├── db/
│   ├── 00_roles.sql
│   ├── 10_portal_auth.sql
│   ├── 20_portal_agg.sql
│   ├── 30_grants.sql
│   └── migrations/
│
├── tests/
│   ├── privacy/     # hypothesis property tests — REQUIRED CI GATE
│   ├── etl/
│   ├── api/
│   └── e2e/
│
└── docs/
    ├── DECISIONS.md
    ├── METHOD_NOTE.md
    └── disclosure_report.json        # regenerated each build, diffable
```

Add to `/data/maihomestorage/maihome/.gitignore`:
```
portal/.env.portal
portal/var/
portal/apps/web/node_modules/
portal/**/.venv/
```

---

## 4. DATA MODEL

Two schemas in database **`maihome_portal`** (container `maihome-portal-db`, `127.0.0.1:55432`).

### 4.1 Roles

```sql
-- db/00_roles.sql   (run against maihome_portal)
CREATE ROLE portal_api  LOGIN PASSWORD :'api_pw';
CREATE ROLE portal_load LOGIN PASSWORD :'load_pw';   -- ETL write side

ALTER ROLE portal_api  SET statement_timeout = '15s';
ALTER ROLE portal_api  SET application_name  = 'maihome_portal_api';
ALTER ROLE portal_load SET application_name  = 'maihome_portal_etl';

CREATE SCHEMA portal_agg  AUTHORIZATION portal_load;
CREATE SCHEMA portal_auth AUTHORIZATION portal_load;
```

```sql
-- db/30_grants.sql
GRANT USAGE ON SCHEMA portal_agg, portal_auth TO portal_api;

GRANT SELECT ON ALL TABLES IN SCHEMA portal_agg TO portal_api;
ALTER DEFAULT PRIVILEGES FOR ROLE portal_load IN SCHEMA portal_agg
  GRANT SELECT ON TABLES TO portal_api;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA portal_auth TO portal_api;
ALTER DEFAULT PRIVILEGES FOR ROLE portal_load IN SCHEMA portal_auth
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO portal_api;

-- Audit is append-only for the API.
REVOKE UPDATE, DELETE ON portal_auth.audit_event FROM portal_api;
GRANT  INSERT, SELECT  ON portal_auth.audit_event TO portal_api;
```

**In database `maihome_data` (the source), one new role only:**

```sql
-- run against maihome_data by the researcher
CREATE ROLE portal_etl LOGIN PASSWORD :'etl_pw';
ALTER ROLE portal_etl SET default_transaction_read_only = on;
ALTER ROLE portal_etl SET statement_timeout = '120s';
GRANT USAGE ON SCHEMA public TO portal_etl;

-- COLUMN-SCOPED: identifiers are unreachable, not merely unused.
GRANT SELECT (id, language, consent, consent_date, created_at) ON public.users        TO portal_etl;
GRANT SELECT (user_id, direction, text, created_at)            ON public.chat_history TO portal_etl;
GRANT SELECT ON public.answers, public.questions,
                public.consent_status, public.synthetic_advice TO portal_etl;
```

`SELECT telegram_id FROM users` → `permission denied for column telegram_id`. `SELECT * FROM users` also fails — column grants make `*` fail, which is the desired forcing function. `chat_history.meta` is never granted.

### 4.2 `portal_agg` (written by ETL, read-only to API)

```sql
-- One de-identified, generalised row per CONSENTING respondent. Never crosses the wire.
CREATE TABLE portal_agg.respondent_dim (
  rid              uuid PRIMARY KEY,          -- random, regenerated every build
  country_iso      char(2),                   -- 'BE' | 'NL' | NULL
  region_code      text,                      -- 'BE-2' | 'BE-3' | 'NL-6' | 'OTHER' | NULL
  region_publishable boolean NOT NULL DEFAULT false,
  cohort_month     date NOT NULL,             -- day-of-month always 1
  language         char(2),
  hh_size_band     text,                      -- '1' | '2' | '3-4' | '5+'
  home_type        text,                      -- coarsened q4 option_code
  decision_agency  text,                      -- coarsened q17 option_code
  q3_codes  text[], q4_codes  text[], q5_codes  text[], q6_codes  text[],
  q7_codes  text[], q8_codes  text[], q9_codes text[], q10_codes text[],
  q11_codes text[], q12_codes text[], q13_codes text[], q14_codes text[],
  q15_codes text[], q16_codes text[], q17_codes text[]
);

-- Bilingual labels resolved SERVER-SIDE. Client never sees text_nl.
CREATE TABLE portal_agg.dim_label (
  entity      text NOT NULL,   -- 'question'|'option'|'topic'|'device'|'region'|'scenario'
  key         text NOT NULL,   -- e.g. 'q8' | 'q8.rental_restriction' | 'topic.mould'
  lang        char(2) NOT NULL,
  label       text NOT NULL,
  label_short text,            -- REQUIRED where label > 24 chars (axis use)
  PRIMARY KEY (entity, key, lang)
);

-- NLP output. Respondent-level only. No message counts, no text.
CREATE TABLE portal_agg.respondent_topic (
  rid        uuid NOT NULL REFERENCES portal_agg.respondent_dim(rid) ON DELETE CASCADE,
  topic_code text NOT NULL,     -- MUST be a member of taxonomy/topics.yaml
  stance     text NOT NULL CHECK (stance IN ('asserted_defect','info_request','behaviour_report')),
  PRIMARY KEY (rid, topic_code, stance)
);

CREATE TABLE portal_agg.respondent_device (
  rid          uuid NOT NULL REFERENCES portal_agg.respondent_dim(rid) ON DELETE CASCADE,
  device_code  text NOT NULL,
  source       text NOT NULL CHECK (source IN ('structured','freetext')),
  problem      boolean NOT NULL,
  PRIMARY KEY (rid, device_code, source)
);

-- The complete, finite, pre-audited set of reachable cohorts.
CREATE TABLE portal_agg.cohort_manifest (
  cohort_key   text PRIMARY KEY,          -- canonical sorted encoding of the filter set
  filter_json  jsonb NOT NULL,
  depth        smallint NOT NULL CHECK (depth <= 2),
  n            integer NOT NULL,
  servable     boolean NOT NULL           -- n >= COHORT_FLOOR
);

CREATE TABLE portal_agg.advice (
  id            bigint PRIMARY KEY,
  scenario      text NOT NULL,
  sub_scenario  text,
  suggestion    text NOT NULL,            -- synthetic, NOT respondent data
  feasibility   numeric(3,1) NOT NULL,
  usefulness    numeric(3,1) NOT NULL,
  topic_codes   text[] NOT NULL
);

CREATE TABLE portal_agg.etl_run (
  run_id            uuid PRIMARY KEY,
  started_at        timestamptz NOT NULL,
  finished_at       timestamptz,
  source_mode       text NOT NULL CHECK (source_mode IN ('synthetic','real')),
  taxonomy_version  text NOT NULL,
  cohort_n          integer NOT NULL,
  k_cell            integer NOT NULL,
  k_health          integer NOT NULL,
  cohort_floor      integer NOT NULL,
  row_counts        jsonb NOT NULL,
  data_quality      jsonb NOT NULL,
  reconciliation    jsonb NOT NULL,   -- button vs label drift, per question
  suppression       jsonb NOT NULL,
  approved_by       text,             -- REQUIRED for source_mode='real'
  approved_at       timestamptz
);
```

**Hard constraints on `portal_agg` (asserted by test, §5 PRIV-06/07):**
- No column may hold participant free text.
- No column may hold a PC4, a telegram identifier, or a `users.id`.
- Every `date`/`timestamp` column has day-of-month = 1.

### 4.3 Filter dimension whitelist (closed)

| key | source | values | notes |
|---|---|---|---|
| `country` | q2 | `BE`, `NL` | |
| `region` | q1+q2 | `BE-2`, `BE-3`, `NL-6`, `OTHER` | publishable regions only |
| `hh_size` | q3 | `1`, `2`, `3-4`, `5+` | coarsened |
| `home_type` | q4 | coarsened option codes | |
| `agency` | q17 | coarsened option codes | |

**Max 2 active dimensions.** OR within a dimension, AND across dimensions. **q5 (health) is not in this list and must never be added.**

### 4.4 `portal_auth`

```sql
CREATE TABLE portal_auth.tenant (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug text NOT NULL UNIQUE,
  display_name text NOT NULL,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
  dpa_signed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE portal_auth.account (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email_norm text NOT NULL UNIQUE,          -- lower(trim(email)), NFKC
  email_display text NOT NULL,
  password_hash text NOT NULL,              -- PHC string
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','active','suspended')),
  email_verified_at timestamptz,
  lang char(2) NOT NULL DEFAULT 'nl',
  theme text NOT NULL DEFAULT 'system' CHECK (theme IN ('light','dark','system')),
  totp_secret_enc bytea,
  failed_logins integer NOT NULL DEFAULT 0,
  last_failed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE portal_auth.membership (
  account_id uuid NOT NULL REFERENCES portal_auth.account(id) ON DELETE CASCADE,
  tenant_id  uuid NOT NULL REFERENCES portal_auth.tenant(id)  ON DELETE CASCADE,
  role text NOT NULL CHECK (role IN ('admin','association_admin','association_user')),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (account_id, tenant_id)
);

CREATE TABLE portal_auth.invite_code (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code_hash   bytea NOT NULL UNIQUE,        -- HMAC-SHA256(INVITE_PEPPER, normalised)
  code_prefix text  NOT NULL,               -- first 4 symbols, for admin reconciliation
  label       text,                         -- "Woonpunt — J. de Vries"
  granted_role text NOT NULL,
  tenant_id   uuid REFERENCES portal_auth.tenant(id),
  status text NOT NULL CHECK (status IN ('issued','redeemed','revoked','expired')),
  created_by uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz,                   -- default now() + 90 days
  redeemed_at timestamptz,
  redeemed_by uuid REFERENCES portal_auth.account(id) ON DELETE SET NULL,
  revoked_at timestamptz,
  revoked_by uuid,
  CHECK ((status = 'redeemed') = (redeemed_at IS NOT NULL))
);
CREATE UNIQUE INDEX invite_one_account
  ON portal_auth.invite_code (redeemed_by) WHERE redeemed_by IS NOT NULL;

CREATE TABLE portal_auth.session (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  account_id uuid NOT NULL REFERENCES portal_auth.account(id) ON DELETE CASCADE,
  token_hash bytea NOT NULL UNIQUE,         -- sha256(32 random bytes)
  csrf_token text NOT NULL,
  active_tenant_id uuid REFERENCES portal_auth.tenant(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now(),
  absolute_expires_at timestamptz NOT NULL,
  superseded_at timestamptz,
  ip inet,
  user_agent_hash bytea
);

CREATE TABLE portal_auth.email_token (
  token_hash bytea PRIMARY KEY,             -- sha256(32 random bytes)
  account_id uuid NOT NULL REFERENCES portal_auth.account(id) ON DELETE CASCADE,
  kind text NOT NULL CHECK (kind IN ('verify','reset')),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz
);

CREATE TABLE portal_auth.query_log (
  id bigserial PRIMARY KEY,
  at timestamptz NOT NULL DEFAULT now(),
  session_id uuid,
  account_id uuid,
  route text NOT NULL,
  cohort_key text,
  cohort_n integer,
  cells_returned integer,
  cells_suppressed integer,
  min_cell_n integer,
  outcome text NOT NULL,      -- 'served'|'cohort_suppressed'|'not_in_manifest'|'error'
  latency_ms integer
);

CREATE TABLE portal_auth.audit_event (
  id bigserial PRIMARY KEY,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  actor_account_id uuid,
  actor_role text,
  actor_tenant_id uuid,
  session_id uuid,
  event_type text NOT NULL,
  outcome text NOT NULL CHECK (outcome IN ('success','failure','denied')),
  target_type text,
  target_id text,
  ip inet,
  user_agent_hash bytea,
  request_id uuid,
  detail jsonb NOT NULL DEFAULT '{}'::jsonb,
  prev_hash bytea,
  hash bytea NOT NULL
);
```

`hash = sha256(prev_hash || canonical_json(row minus hash))`. Verified by `make audit-verify`.

**Never logged:** passwords, plaintext invite codes, session tokens, email/reset tokens, participant free text. Failed login on an unknown address stores `sha256(email_norm)`, not the address.

**Retention** (scheduled job, documented in `docs/RoPA.md`): auth events 12 months · `query_log` 24 months · rate-limit events 90 days · `session.ip` / `user_agent_hash` 90 days.

---

## 5. PRIVACY RULES — TESTABLE INVARIANTS

Each is phrased so a unit or property test asserts it directly. **`tests/privacy/` is a required CI gate.** All run against (a) the synthetic dataset and (b) a **structure-only** dump of the live schema (zero participant rows).

### Thresholds (`packages/privacy/thresholds.py`)

```python
K_CELL           = 5    # API refuses to start if < 5
K_HEALTH         = 10   # any cell whose measure touches q5
COHORT_FLOOR     = 10
MAX_FILTER_DEPTH = 2
PCT_MIN_DENOM    = 10   # no percentage rendered below this
WILSON_Z         = 1.96
```

| ID | Invariant | Test assertion |
|---|---|---|
| **PRIV-01** | No emitted cell has `1 ≤ numerator < K_CELL`. | For every route × every `cohort_key` in the manifest: `all(c.numerator is None or c.numerator >= 5)`. A genuine zero is emitted as `numerator=0, suppressed=False`. |
| **PRIV-02** | Any cell whose measure derives from q5 uses `K_HEALTH`. | Same sweep restricted to `/api/panels/health`: `all(c.numerator is None or c.numerator >= 10)`. |
| **PRIV-03** | A cohort below `COHORT_FLOOR` suppresses the **entire response**, atomically. | `GET /api/panels/*?f=region:BE-2,hh_size:5%2B` (n<10) returns `{cohort_suppressed:true, reason_code:'cohort_below_floor', figures:[]}` and **zero numerics anywhere in the body**. Per-panel degradation is a leak (which attribute survived tells you which is rare). |
| **PRIV-04** | Complementary suppression: no group ever emits exactly one suppressed cell alongside its total. | For every emitted `Figure` with a `total`: `count(suppressed) != 1`. Property test with a back-solver: attempt recovery from published cells + total; recovered interval width must be ≥ `K_CELL`. |
| **PRIV-05** | Complement rule: if `n ≥ k` but `(N − n) < k`, both are suppressed. | Fixture: a 38-of-40 split emits neither figure. |
| **PRIV-06** | No response contains row-level or identifying data. | Walk every response tree across the full route × cohort sweep. Fail if any key ∈ `{telegram_id, username, chat_id, user_id, rid, respondent_id, name, text, message, answer, raw, meta}`. All response models declare `model_config = ConfigDict(extra='forbid')`. |
| **PRIV-07** | No participant free text reaches the browser, ever. | Tokenise every `chat_history.text` in the source into 5-word shingles; assert **zero** appear in any response body across the sweep. |
| **PRIV-08** | Every topic label emitted is a member of the frozen taxonomy. | `assert emitted_topic_codes ⊆ set(topics.yaml.keys())`. Taxonomy version recorded in `etl_run`. |
| **PRIV-09** | No PC4 anywhere. | Regex sweep `\b[0-9]{4}([A-Za-z]{2})?\b` over every response body: zero matches outside declared numeric fields. `1234AB` appears in no response, no `portal_agg` column, and no client bundle. |
| **PRIV-10** | **PRIV-GEO.** The geography panel emits its partition only if **all four** hold: (a) `cohort_n ≥ COHORT_FLOOR`; (b) every emitted region `n ≥ K_CELL`; (c) the pooled remainder is `0` **or** `≥ K_CELL`; (d) at least **2** regions are emitted. Otherwise the whole panel suppresses. **No country margin is ever emitted alongside region counts.** | Unfiltered → emits `BE-2:11, BE-3:13, NL-6:8, OTHER:5`. `country=BE` → suppressed (remainder 1). `country=NL` → suppressed (remainder 4). No response from `/api/panels/geography` contains a `country` breakdown. |
| **PRIV-11** | q5 is never a filter dimension. | `assert 'q5' not in FILTER_DIMENSIONS and 'health' not in FILTER_DIMENSIONS`. Any request naming it → 400. |
| **PRIV-12** | No cohort exceeds depth 2. | Every row in `cohort_manifest` has `depth <= 2`. A request with 3 filter dimensions → 400 `filter_depth_exceeded`, no computation. |
| **PRIV-13** | An unlisted `cohort_key` returns 404 with **no DB query performed**. | Instrument the pool; assert zero `portal_agg` queries in the request trace. |
| **PRIV-14** | Every proportion carries its own denominator; `pct` is derived, never supplied. | Constructing `Cell(numerator=3, denominator=10, pct=0.9)` raises `ValidationError`. DOM test: every rendered figure contains a visible `n` label. |
| **PRIV-15** | No percentage is rendered where `denominator < PCT_MIN_DENOM`. | DOM test across all panels: no `%` glyph in a figure whose `n` chip reads < 10. |
| **PRIV-16** | Suppressed, no-data, and thin-but-published are three visually distinct, never-conflated states. | Component-gallery snapshots in light+dark × EN+NL. Suppressed = 45° hatch + lock glyph occupying the mark's slot + literal text `n < 5` / `n < 5`. **A suppressed tooltip contains no numeral other than the threshold itself and never states a bound like "≤4".** |
| **PRIV-17** | Fail-closed client gate. | `assertPublishable(cell)` throws on missing or sub-threshold `n`; the chart catches and renders the suppressed state. Injecting `numerator=2` into a payload in test → suppressed state renders, and **`2` never appears in the DOM**. No transition interpolates from an unpublished source value. |
| **PRIV-18** | The API process cannot reach `maihome_data`. | Enumerate every env var and config value on the API host; assert none yields a connection to `maihome_data`. Assert `portal_api` has zero grants outside `portal_agg`/`portal_auth` (dynamic sweep of `information_schema.tables`). |
| **PRIV-19** | `portal_etl` cannot read identifier columns. | `SET ROLE portal_etl; SELECT telegram_id FROM users` → `InsufficientPrivilege`. Same for `username`, `chat_id`, `name`, `chat_history.meta`. `SELECT * FROM users` also fails. |
| **PRIV-20** | Audit is append-only and chain-verifiable. | `UPDATE portal_auth.audit_event …` as `portal_api` → permission denied. Deleting or editing any row → `make audit-verify` reports a break at that id. |
| **PRIV-21** | Invite codes are single-use under concurrency. | 50 simultaneous redemptions of one valid code with 50 distinct emails → exactly 1× `201`, 49× invalid-code error, `account` count +1. Repeat 20×; never 2 accounts. |
| **PRIV-22** | No data export exists in v1. | No export route in the router table. The cube/agg data is not reachable via any static-asset path. |
| **PRIV-23** | Demonstration gate. | With `PORTAL_DATA_RELEASE_APPROVED=false` (default), a network capture of a full dashboard session contains **no value traceable to `public.answers` or `public.chat_history`**; a non-dismissible EN/NL "Demonstration data" banner is present on every route. |
| **PRIV-24** | Consent withdrawal propagates. | Marking a respondent withdrawn and re-running the ETL removes them from every aggregate; denominators drop by exactly 1. Until the rebuild completes the portal serves a refresh notice, not stale data. |
| **PRIV-25** | Quarantined junk never leaks. | `/start`, `1234AB`, and the Dutch sentence appear in no response body. `/api/meta/data-quality` reports **counts and reason codes only**, never values. |

### Complementary suppression algorithm (`packages/privacy/suppress.py`)

```
1. Primary: suppress every cell with n < k_eff.
2. Complement: for each cell, if n >= k_eff but (N - n) < k_eff, suppress it too.
3. Complementary: while any line (row/column/margin) has exactly one suppressed cell,
   suppress the next-smallest unsuppressed cell in that line.
4. Cascade cap: if step 3 would suppress more than 60% of a line's cells,
   suppress the ENTIRE line and emit state='line_unpublishable'
   (a row of hatching looks broken and teaches nothing).
5. Default policy: never emit interior cells and their margins in the same payload.
   Emit margins OR interior, not both. Step 3 is reserved for the rare figure needing both.
```

Termination is proven by the monotone suppression count.

---

## 6. AUTHENTICATION & AUTHORISATION

### 6.1 Invite codes

Format `MAIH-XXXXX-XXXXX-XXXXX` — **15 Crockford base32 symbols** (`0123456789ABCDEFGHJKMNPQRSTVWXYZ`, no I/L/O/U) = **75 bits**. Generated from `secrets.token_bytes(10)` sliced into 15 five-bit groups (unbiased, no rejection sampling).

Normalisation before hashing: strip whitespace and dashes, uppercase, `I|l→1`, `O→0`, `U→V`, drop an optional leading `MAIH`.

Brute force with 10 live codes: p(hit)/guess = 10/2⁷⁵ ≈ 2.6×10⁻²². At 10 000 guesses/s, expected time to first hit ≈ 10¹⁰ years. **The entropy defeats brute force; the rate limit is defence in depth.**

**Storage:** `code_hash = HMAC-SHA256(INVITE_PEPPER, normalised_code)` as `bytea UNIQUE`. Plaintext is never persisted, including in logs.

- *Hash, not plaintext*: the realistic threat is a read-only DB compromise (leaked `pg_dump`, adminer on :8081, SELECT-only injection). A plaintext code lets that attacker register a legitimate account and walk in the front door.
- *Fast keyed hash, not a KDF*: lookup must be deterministic (you find the row **by** the code), so per-row salts are impossible; and at 75 bits there is no dictionary for a work factor to protect against. **Argon2 here would be a mistake** — it buys nothing and forces a table scan.
- Admin reconciliation without the plaintext: `label` + `code_prefix` (4 symbols = 20 bits, leaving 55 — still infeasible).

**Redemption — exactly this statement, inside the registration transaction, at READ COMMITTED:**

```sql
UPDATE portal_auth.invite_code
   SET status = 'redeemed', redeemed_at = now(), redeemed_by = $2
 WHERE code_hash = $1
   AND status    = 'issued'
   AND (expires_at IS NULL OR expires_at > now())
RETURNING id, granted_role, tenant_id, label;
```

Zero rows → invalid / already redeemed / revoked / expired. Under READ COMMITTED a second concurrent transaction blocks on the row lock, then **re-evaluates its WHERE clause against the newly committed row version** (EvalPlanQual); `status='issued'` now fails, so it updates zero rows. Exactly one winner, no explicit locking, no retry loop.

**Never** `SELECT … WHERE used = false` then `UPDATE` — the textbook TOCTOU race. **Never** `SELECT … FOR UPDATE` + `UPDATE` — correct but two round trips and one character away from the broken version during a later refactor. SQLSTATE `40001` maps to the same invalid-code outcome.

**CLI:** `make invite-bootstrap` generates **exactly 10** codes, prints them once, one per line with labels. Also `invite-generate --count --expires --label --role --tenant`, `invite-list`, `invite-revoke`, `invite-reissue`. Default expiry **90 days**.

### 6.2 Registration order (deliberate)

1. Rate-limit gate.
2. **Advisory, non-authoritative** `SELECT 1 FROM invite_code WHERE code_hash=$1 AND status='issued'` — purely to avoid running Argon2 for an attacker with no code. Harmless as an oracle against a 75-bit secret.
3. Password policy + local breach-corpus check.
4. Argon2id hash (~300 ms).
5. `BEGIN` → `INSERT account RETURNING id` (`23505` → rollback) → the conditional UPDATE above with `redeemed_by` (zero rows → rollback) → insert audit rows → `COMMIT`.
6. Issue verification token.

**Error shape, reasoned:** invalid/expired invite code → **specific 400** (code validity is not a fact about a person, and a generic error on a typo is a support nightmare). "Email already registered" → the **same 202** as success. The enumeration oracle therefore sits behind a 75-bit gate; and because Argon2 runs before the branch, timing already matches.

Verification link **does not log the user in** — it sets `email_verified_at`, flips `status` to `active`, and redirects to login. A URL in an email leaks via Referer, history and corporate mail scanners; it must not be a session.

### 6.3 Passwords

**Argon2id, m = 65536 KiB (64 MiB), t = 3, p = 1, 16-byte salt, 32-byte tag**, via `argon2-cffi`. Full PHC string stored (`$argon2id$v=19$m=65536,t=3,p=1$…`). **Rehash on successful login** when stored params differ from target.

All hashing passes through an `asyncio.Semaphore(4)` → peak Argon2 memory bounded at **256 MiB**. Memory-hardness is also a DoS lever on a shared KVM guest. Boot-time calibration probe logs the measured duration and warns outside 100–750 ms.

**No pepper on passwords**, deliberately — and this is the *opposite* call from invite codes, intentionally. A pepper defends only against a DB compromise that doesn't reach the app; here the app and DB share one VM. It buys near-nothing and costs a key-rotation story. The invite pepper is one line with no rotation story because codes are disposable.

**Policy (NIST SP 800-63B-4, not folklore):** min **12** chars (UI recommends 15+), max 256 bytes, all Unicode incl. spaces and emoji, NFKC-normalised before hashing. **No composition rules. No forced rotation. No hints. No security questions. Never truncate or modify a submitted password.** Reject against a **locally shipped** top-1M breach corpus (sorted SHA-1 file — *not* the HIBP API, which is an outbound third-party call this project's Privacy Notice makes awkward and which is unavailable offline) and `zxcvbn` score < 3 with `["maihome","woningcorporatie", site name, email local-part]` as user_inputs.

### 6.4 Sessions — opaque server-side tokens, **not JWT**

32 bytes from `secrets.token_bytes(32)` → base64url. **Only `sha256(token)` is stored.**

Cookie: `__Host-mh_sess`, `HttpOnly; Secure; SameSite=Lax; Path=/`.

- *Revocation is a hard requirement*: the researcher must cut off an account instantly and **prove in the DPIA** that access ended at a timestamp. A stateless JWT cannot do this without a denylist — at which point you've taken the DB round trip you were avoiding *and* kept every JWT footgun.
- *The performance argument is void*: one process, local Postgres, ~10 users, a PK hit on a tiny table.
- *`__Host-` prefix* forces Secure + Path=/ + no Domain → immune to cookie injection from a sibling host under the shared `*.src.surf-hosted.nl` parent domain. Browsers treat `http://localhost` as a secure context, so it works locally too.
- *`SameSite=Lax`, not Strict*: Strict presents a logged-out page on every first click from a verification or reset email.

**Lifetimes:** absolute **12 h** (never extended) · idle **30 min** (association) / **15 min** (admin). `last_seen_at` written only when >5 min stale. **No "remember me."**

**Rotate** on: login (never adopt a pre-auth session id — fixation defence), email verification, password change, MFA enrolment, any role/membership/tenant change. Rotation sets `superseded_at`; the old token is accepted for a **10-second grace window** (survives concurrent in-flight XHRs) then hard-deleted.

### 6.5 CSRF — synchroniser token, **not** double-submit

**`SameSite` does not isolate by port.** Adminer (`127.0.0.1:8081`) and n8n (`127.0.0.1:5678`) are *same-site* as the portal to the browser. An XSS in adminer — which has a long history of them — or a hostile n8n workflow page can issue same-site POSTs that `SameSite=Lax` permits. **CSRF tokens are load-bearing here, not ceremonial.**

Per-session `csrf_token` in the session row; require `X-CSRF-Token` to match, compared with `hmac.compare_digest`. Plus: `Origin` allowlist, and reject state-changing requests whose `Sec-Fetch-Site` is present and ≠ `same-origin`. **No route mutates state on GET or HEAD** (asserted by a route-inventory test).

### 6.6 Rate limiting & enumeration

- **Per-account exponential backoff:** 0, 0, 0, 1s, 2s, 4s, 8s … capped at 15 min; counter decays after 15 min clean. Admin unlock required only at **100** consecutive failures. **No hard lockout at 5** — that hands anyone who knows the researcher's email a free targeted DoS. NIST permits up to 100 attempts when throttled.
- **Per-IP token bucket** on `/api/auth/*`: 10 req / 5 min sustained, burst 5. Client IP = socket address **unless `TRUST_PROXY` explicitly names nginx**. Fail closed — trusting `X-Forwarded-For` by default lets an attacker present a fresh IP per request and erase the limiter entirely.
- **Spray detector:** failures spanning >3 distinct accounts from one IP or /24 in 10 min → 1-hour block + HIGH audit event.
- **No CAPTCHA** — every usable one is a commercial third party, which the Privacy Notice rules out.
- **Uniform login failure:** all modes return `401` "Incorrect email or password." / "Onjuist e-mailadres of wachtwoord." One exception: when the **correct password** verifies against an unverified or suspended account, return a specific message — reaching that branch already required the secret. On unknown email, verify against a **boot-time dummy Argon2 hash**; never return early.

### 6.7 Authorisation

Roles: `admin` (researcher, platform-scoped), `association_admin` (modelled, unused in v1), `association_user`.

Checks go through `can(session, capability)` against a declared role→capability table. **No inline `role == 'admin'` comparisons in route handlers** (asserted by grep test). Every route declares a required capability (asserted by a route-enumeration test).

**Multi-tenancy is modelled day one** (`tenant` + `membership` — a membership *table*, not a `tenant_id` column, because that is what survives a consultant serving two associations), **but v1 ships exactly one tenant seeing the whole cohort.** There is no landlord linkage in the data: `public.users` has no `landlord_id` and none of q1–q17 asks who the landlord is. "Their own stock" is not computable. **No UI control may imply one exists.** Faking a stock filter would be worse than shipping none.

### 6.8 MFA

TOTP (RFC 6238, 6 digits, 30 s, ±1 window, each counter single-use). **Mandatory for `admin`**; optional for association roles. Secrets AES-256-GCM encrypted under a key from a root-owned `0600` file outside the database. Ten single-use recovery codes, stored hashed, redeemed with the same conditional-UPDATE pattern. **No SMS.**

### 6.9 Headers & transport

Bind **`127.0.0.1:8088` explicitly**, never `0.0.0.0` — this VM is internet-reachable at <vm-public-ip> and ufw already permits 80/443/5432.

```
Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self';
  style-src-attr 'unsafe-inline'; img-src 'self' data:; font-src 'self';
  connect-src 'self'; frame-ancestors 'none'; base-uri 'none';
  form-action 'self'; object-src 'none'
X-Content-Type-Options: nosniff
Referrer-Policy: no-referrer
X-Frame-Options: DENY
Permissions-Policy: geolocation=(), camera=(), microphone=(), payment=(), usb=()
Cross-Origin-Opener-Policy: same-origin
Cross-Origin-Resource-Policy: same-origin
Cache-Control: no-store          (all /api/* and every authenticated HTML response)
```

`style-src-attr 'unsafe-inline'` is the precise concession for inline `style=` positioning attributes **without** allowing injected `<style>` blocks (the actual exfiltration vector — CSS attribute selectors leaking token values). `script-src` never gets `'unsafe-inline'` or `'unsafe-eval'`; a chart library that needs them is replaced, not accommodated.

`Referrer-Policy: no-referrer` rather than the usual default, because dashboard URLs carry filter state describing which cohort is being inspected.

Production adds `Strict-Transport-Security: max-age=63072000; includeSubDomains` (never over http, no `preload`), a new `/etc/nginx/app-location-conf.d/portal.conf`, real SMTP, and secrets in a root-owned `0600` env file. **v1 adds no nginx location, no ufw rule, and no SURFResearchCloud port.**

`grep -rE 'https?://(?!127\.0\.0\.1|localhost)' dist/` must return no external host.

### 6.10 Email without SMTP

One `EmailTransport` interface. `SmtpTransport` when `SMTP_URL` is set; otherwise `FileTransport` writes a real RFC 5322 `.eml` to `portal/var/mail/` and prints the verification URL to the console. `GET /__dev/mail` mounts only when `PORTAL_ENV != 'production'` **and** `PORTAL_DEV_MAIL=1`.

**There is no `SKIP_EMAIL_VERIFICATION` flag.** Such a path only has to be reachable in production once to matter.

### 6.11 Fail-closed startup assertions

Exit non-zero at boot if:
- `PORTAL_ENV` is unset (no default),
- `PORTAL_ENV=production` and the resolved mail transport is not SMTP,
- `PORTAL_ENV=production` and `PORTAL_DEV_MAIL` or `PORTAL_INSECURE_COOKIES` is set,
- `INVITE_PEPPER`, `PORTAL_SESSION_SECRET`, or the TOTP key file is missing or < 32 bytes,
- `PORTAL_K_CELL < 5` or `PORTAL_COHORT_FLOOR < 10`,
- the API DSN names `maihome`, `n8n_app`, `api_user`, or database `maihome_data`,
- `PORTAL_DATA_SOURCE=real` without `PORTAL_ALLOW_REAL_DATA=true`.

Each condition has a test asserting exit code 1 and an error naming the offending variable. **A comment saying "remember to disable this" is not a control; exiting non-zero is.**

### 6.12 Data-release gate

`PORTAL_DATA_RELEASE_APPROVED` defaults to **false**. With it off: analytics endpoints serve only `synthetic_advice`-derived and synthetic-cohort data; every screen carries a **non-dismissible** EN/NL "Demonstration data — not real participant data" banner; export endpoints return 403.

Toggling is an admin action recorded in `audit_event` with a free-text reference to the authorising document. **This is what "compliant once the basis exists" looks like as code**: demoable tomorrow, real the day the paperwork lands, with an audit record of exactly when and on whose authority.

---

## 7. ETL PIPELINE

`uv run maihome-portal build [--source synthetic|real]`

### S0 — Extract (role `portal_etl`, read-only)
Reads `users`, `answers`, `questions`, `consent_status`, `chat_history`, `synthetic_advice`. In `real` mode the default source is a **restored copy of the latest dump from `backups/db/`** into a scratch database — not the live `maihome-postgres`. Touching the live DB additionally requires `PORTAL_SOURCE_LIVE=true`.

### S1 — Cohort root
`users.consent = true` → **40 respondents**. Assign a fresh random `rid` per respondent per build. Withdrawn respondents (any future `consent_status.status='withdrawn'`) are excluded from every aggregate.

### S2 — Canonicalise closed answers (**button-index path**)

```python
MSOPT  = re.compile(r'^\[button\] msopt_(\d+)_(\d+)$')
ANSWER = re.compile(r'^\[button\] answer_(\d+)_(\d+)$')
# q_num = qidx + 1 ; option_code = questions.options[optidx] index position
# HARD FILTER: 2 <= q_num <= 17  — qidx 32 is the consent prompt, NOT a question.
```

Resolve `optidx` positionally against `questions.options` (EN) / `options_nl` (NL) to produce a **language-independent `option_code`** of the form `q8.opt3`. Assert `len(options) == len(options_nl)` for all 17 questions **before** the join runs — nothing in the schema enforces alignment, and a future single-language edit would silently mis-attribute answers.

`answers.answer` labels are parsed **only** for reconciliation. `reconcile.py` emits per-question `{button_users, label_users, label_match_rate, unmatched_labels[]}` into `etl_run.reconciliation`. **Build warns (does not fail) on drift; build FAILS if button-derived cardinality exceeds `len(options)` for any question** — that means the index mapping has broken.

**Positional indices break if options are reordered or inserted mid-list.** `taxonomy/` carries a `question_set_version`; the build fails if `questions` content-hashes differ from the recorded version without an explicit `--accept-question-change`.

### S3 — Geography
- Country: `België|Belgie|Belgium|Belgique → BE`; `Nederland|Netherlands|Holland → NL`; else `UNKNOWN`. Case- and diacritic-insensitive (NFKD strip).
- PC4: accept `^[0-9]{4}$` after trim. Everything else → quarantine with a reason code into `etl_run.data_quality`:
  - `/start` → `not_a_postcode`
  - `1234AB` → `full_postcode_supplied` — **letters and digits both discarded; the respondent is excluded from geography only**, retained in every other aggregate
  - the Dutch sentence → `free_text_in_postcode_field`
- Region = `country || '-' || left(pc4,1)`. Regions with `n < K_CELL` collapse into `OTHER`. Human region names come from `etl/geo/*.csv` via `dim_label`.

### S4 — NLP (offline, deterministic, **zero network egress**)

1. **Classify** every `chat_history` user row: `[button]` prefix → telemetry, `/` prefix → command, else freetext. Persist the classification. Must reproduce: **1268 / 41 / 129**.
2. **Dedupe** on `(user_id, lower(trim(text)))` → **123** distinct units.
3. **Exclude** non-participant content (prompt-injection probes, out-of-domain tests) via a `guardrail_events` join plus a reviewed exclusion list. **Never silently drop** — store the reason, report the count in the UI.
4. **Code** against `taxonomy/topics.yaml` — a frozen, versioned, hand-translated closed set of ~12–20 codes: `mould_damp`, `condensation`, `cold_draught`, `overheating`, `ventilation`, `heating_cost`, `tariff_contract`, `appliance_consumption`, `insulation_glazing`, `hot_water`, `controls_thermostat`, `solar_pv`, `landlord_permission`. Multi-label, Dutch+English term lists with negation handling and **Dutch compound substring matching** (`gascondensatieketel`, `spouwmuur`, `zoldervloer`). Every match records which term fired. Uncoded messages are reported as an explicit `unclassified` count, never hidden.
5. **Stance** per message: `ASSERTED_DEFECT` (first-person state patterns: `ik heb`, `er staat`, `mijn … is/heeft`, `last van`) | `INFO_REQUEST` (interrogative) | `BEHAVIOUR_REPORT`. **Issue counts are strictly a subset of topic counts**, and the UI states this.
6. **Aggregate to distinct respondents**, never message counts. User 46 alone contributes ~13% of the corpus; message-weighted shares are a readout of five people presented as a population finding.
7. **Devices**: structured-led from canonicalised q9/q10/q12/q13/q16, with free-text mentions as a **separate adjacent column** with distinct-user counts. **Never fused into one composite score** — the weights would be unjustifiable at this n and the composite hides which signal drove the rank.

**No transformers, no model download, no external API.** Verified by running the build with egress blocked. Rule-based coding is both necessary (mean genuine-message length is ~53 chars, median 18) and preferable — a reviewable rule file is auditable in a way a model is not.

Ship a **human-validation harness**: the researcher codes all 123 messages independently; `make kappa` computes per-code Cohen's κ. Any code with κ < 0.6 is marked low-confidence and excluded from headline figures.

### S5 — Advice curation
Filter `synthetic_advice` to `taxonomy/advice_whitelist.yaml`. **Exclude every hazard/civil-defence scenario** (Bomb, Atomic/Nuclear, Chemical Attacks, Chemical Plant Explosions, Civil War/Unrest, Drone Attacks, Earthquakes, Landslides & Avalanches, Storms, Terrorism, Pandemics, War/Conflict, Riots, Nuclear Power Plant Accidents, Cold Spells, Extreme Heatwaves, Blackouts). A regression test asserts **zero** hazard rows in any ranked output under any filter. Feasibility and usefulness are surfaced as **two separate axes**, never multiplied.

### S6 — Aggregate & enumerate
Build `respondent_dim`, `respondent_topic`, `respondent_device`, `advice`, `dim_label`. Enumerate the full depth-≤2 cohort lattice into `cohort_manifest`. Write `docs/disclosure_report.json`: every candidate cell, its n, the rule that suppressed it, and the resolved geographic level.

### S7 — Load & approve
Write `portal_agg` transactionally. In `real` mode, publication requires `--approved-by "<name>"`; the publish step **exits non-zero** without it. This is the specific mechanism that moves DPIA risk **R5 from "procedural, unenforced" to technical-with-accountability** — algorithmic SDC cannot catch context-dependent disclosure, and accountability requires a person, not an exit code.

### Synthetic generator (`synth.py`)

Deterministic (seed 42), writes the **real schema**, and **reproduces the pathologies by construction** — a clean synthetic dataset makes the privacy tests pass vacuously:

- 40 consenting respondents (+1 non-consenting)
- 24 singleton PC4s, two at n=5, three at n=2
- the three q1 junk values verbatim
- three country spellings including the diacritic
- **drifted option labels** sampled from a `drifted_labels` pool so a naive equality join loses >50% on ≥4 questions
- button telemetry in the real `msopt_/answer_/msdone_` shapes at the correct volumes
- 48 `consent_status` rows for 40 users
- per-question missingness giving n = 28–40
- ~123 free-text messages, NL:EN ≈ 39:2, median 18 chars, ~39% interrogative
- `synthetic_truth.json` sidecar with ground-truth topic and stance labels → makes NLP quality measurable at all

`--scale N` (default 40) for demos: `--scale 5000` shows what the dashboard looks like when the study is not sample-starved. `--with-withdrawal` emits withdrawal rows that real data has never produced, exercising a path that will otherwise fail silently.

---

## 8. SCREEN & PANEL INVENTORY

### 8.1 Routes

| Route | Auth | Purpose |
|---|---|---|
| `/login` | public | email + password (+ TOTP for admin) |
| `/register` | public | email + password + invite code |
| `/verify` | public | consumes email token, redirects to `/login` |
| `/reset`, `/reset/:token` | public | password reset |
| `/` → `/overview` | required | **Needs & Barriers Scorecard** (landing) |
| `/homes` | required | Homes & Systems |
| `/health` | required | Health & Comfort |
| `/concerns` | required | Concerns raised in conversations |
| `/geography` | required | Regional coverage map |
| `/measures` | required | Candidate measures (synthetic catalogue) |
| `/about` | required | About the data / method note |
| `/admin/invites` | admin | invite management |

### 8.2 Global chrome (every authenticated route)

- **Header strip:** cohort size (`Cohort: 22 of 40`), `k = 5`, dataset build id, EN|NL segmented selector (**endonyms "English" / "Nederlands", never flags** — Dutch is also spoken in Belgium), theme toggle (light/dark/system).
- **Demonstration-data banner** when the release gate is off. Non-dismissible.
- **Single filter row above all panels**, scoping every panel. **No filters inside chart cards.** Active filters render as removable chips + persistent Reset. Filter state is encoded in the URL so a view is shareable and reproducible.
- **Live cohort readout computed and rendered BEFORE panels.** When a combination drops below 10, **all panels lock atomically** into one explanatory state naming the offending filter with a one-click widen. Per-panel degradation is a leak.
- Filter options that would drop the cohort below the floor are **greyed with an explanation before the click**, not after.
- **"What's hidden" panel** per view: *"7 of 12 breakdowns withheld for privacy"* / *"7 van de 12 uitsplitsingen verborgen om privacyredenen."* Updates per cohort. Silence about suppression makes thin data look complete.

### 8.3 Panels

**`/overview` — Needs & Barriers Scorecard (landing)**

| Panel | Chart | Source | n |
|---|---|---|---|
| P1 Desired improvements | horizontal bars + ghost track + Wilson whisker, sorted by **count** | q6 | 34 |
| P2 Barriers to action | same | q8 | 32 |
| P3 Decision agency | part-to-whole stacked proportion bar | q17 | 36 |
| P4 Top 3 gaps | dumbbell (want vs have), sorted by gap | q6 × q9/q10/q12/q13/q16 | pairwise |

Each row: `share% (k/n)`, its own denominator, a confidence grade from its denominator. Charts sort by **count, not proportion**, by default — a category at 2/3 (67%) must not outrank 18/38 (47%). A "sort by proportion" option exists and warns.

**`/homes` — Homes & Systems**

| Panel | Chart | Source | n |
|---|---|---|---|
| P5 Heating systems | h-bars, multi_select ghost track | q9 | 35 |
| P6 Window types | h-bars | q10 | 34 |
| P7 Mechanical ventilation | h-bars | q12 | 35 |
| P8 Electricity situation | h-bars | q13 | 35 |
| P9 Portable heating/cooling | h-bars | q16 | 33 |
| P10 **Device/system challenge ranking** | **dumbbell**: households *with* the system vs households *reporting a problem*, sorted by gap; adjacent free-text-mention column | q9/10/12/13/16 + NLP | per-bar |
| P11 Utilities included in rent | h-bars | q11 | 34 |

P10 is the panel that answers *"which devices or systems caused the most challenge."* A raw complaint count confounds prevalence with problem rate — the most-complained-about system may simply be the most common. Separating installed base from problem rate is what makes it actionable.

**`/health` — Health & Comfort** *(k = 10 throughout)*

| Panel | Chart | Source | n |
|---|---|---|---|
| P12 Health conditions in household | h-bars, **k=10** | q5 | 38 |
| P13 Thermostat setting | part-to-whole bar | q7 | 38 |
| P14 Improvement priority | part-to-whole bar | q14 | 36 |
| P15 Indoor activities | h-bars | q15 | 30 |
| P16 q5 × q7 cross-tab | **gated** | — | — |

P16 renders only if the server-side coverage check passes; at current n it **refuses** and shows the two marginals side by side with the actual reason: *"Only 4 of 42 cells have n ≥ 10."* A mostly-hatched grid both fails to inform and advertises exactly where the small cells are.

**`/concerns` — Concerns raised in conversations** *(visually subordinated)*

| Panel | Chart | Source |
|---|---|---|
| P17 Corpus header | text | **"123 messages from 40 residents · 61 substantive (≥40 chars) from 21 residents"** + `indicative — not representative` badge, and a note that assistant turns are largely unrecorded so this reflects **participant utterances only** |
| P18 Topic prevalence | sorted h-bars, single hue, distinct-**user** counts + whiskers | NLP |
| P19 **Concern profile per topic** | **diverging stacked bar, ABSOLUTE COUNTS**, centred on neutral: asserted-defect ← neutral → unresolved-question | NLP |
| P20 Topic co-occurrence | **seriated co-occurrence matrix**, sequential blue, per-cell n and suppression | NLP |
| P21 Contributor concentration | text | *"top contributor 13% of messages; top 5 = 37%"* |
| P22 Coding quality | table | per-code Cohen's κ; codes < 0.6 flagged |

P19 uses absolute counts, never a 100% stack: at n=3–10 per topic a 100% stack renders one person as 33% and gives a three-person topic the same visual weight as a thirty-person one. **In counts, each respondent is one unit of width, so a thin bar *is* a small sample.**

**No word clouds. No force-directed topic networks. No chord diagrams. No Sankeys.** A force layout of ~13 nodes at these counts is non-deterministic — two runs produce two different "insights."

**`/geography` — Regional coverage**

| Panel | Chart |
|---|---|
| P23 Opening statement | *"24 of 29 postcode areas contain a single respondent. Postcode-level detail is withheld by design."* Visible without scrolling on first visit. |
| P24 Region map | inline SVG choropleth, **build-time pre-projected paths**, four buckets: BE-2 (11), BE-3 (13), NL-6 (8), Other regions pooled (5) |
| P25 Region bar chart | same four values, because four polygons is a bar chart |
| P26 Resolution badge | *"Showing postcode-region level. Postcode-area detail requires ≥5 respondents in every area; 24 of 29 areas fall short."* EN + NL, always visible. |
| P27 Data-quality note | 3 postcodes quarantined, with reason codes and **no values** |

Map fill encodes **respondent count only** — no attribute overlay at any level. No zoom below region. No point markers. Ever. Suppresses wholly per **PRIV-10**.

**`/measures` — Candidate measures**

| Panel | Chart |
|---|---|
| P28 Ranked measures | table/scatter: feasibility and usefulness as **two separate visible axes**, never multiplied |
| P29 Provenance | **non-dismissible** "Synthetic advice catalogue — generated advice, not measured tenant outcomes" badge on every card |

Each suggestion states how many respondents in the current cohort it derives from.

**`/about` — About the data**

Generated from `etl_run`, not hand-written, so it stays true. Publishes: cohort N=40 and why (one non-consenting user); per-question denominators (30–40); the three q1 junk values by reason code; three country spellings; **the label-drift table with per-question unmatched counts and the fact that button indices are authoritative**; corpus size 123/40; taxonomy version; per-code κ; k values and the cohort floor; the deliberate exclusions list (§8.4) with the small-n reasoning, so their absence reads as rigour rather than an unfinished feature.

**First-login interstitial** (once per account, re-openable): what the dataset is (40 consenting respondents, BE and NL, one collection wave), what it supports, and what it explicitly cannot — **no individual identification, no stock-level extrapolation, no trend over time**.

**Framing rule, enforced in copy review:** every title, label and export says **"MAI-Home respondent cohort"**. Never "your tenants", never "your stock", never "your portfolio". No respondent is linked to any association's stock; portfolio language would be an unfalsifiable claim.

### 8.4 Explicitly NOT built (named in the method note as deliberate)

Inductive topic models (BERTopic / LDA / NMF) · k-means or latent-class household archetypes · chi-square, Cramér's V, lift, residuals · regression · any p-value or significance display · PC4-level attribute mapping · per-user profile views · emotion classification beyond the Concern Profile · mean-valence-per-topic as a primary metric · dual-axis charts · pie/donut · 3D · glow/neon/glassmorphism · gradient fills on data marks · drop shadows on marks · radar charts · gauges · word clouds · animated counters · rainbow ramps · value-ramp colouring of nominal categories.

Enforced by a code-review checklist and a lint rule.

---

## 9. VISUAL SYSTEM

### 9.1 Colour (validated, do not eyeball substitutes)

**Categorical, 8 slots, assigned in fixed order — never cycled, never reassigned by rank.** Filtering a series out must not recolour any survivor.

```
light: #2a78d6 #eb6834 #1baf7a #eda100 #e87ba4 #008300 #4a3aa7 #e34948
dark:  #3987e5 #d95926 #199e70 #c98500 #d55181 #008300 #9085e9 #e66767
```

**All-pairs forms (choropleth, scatter, small multiples) are hard-capped at 3 series, slots 1–3 only.** A 4th folds into "Other" or the view facets. (Convenient: the map has exactly 3 publishable regions + a neutral pooled bucket.)

**Diverging (concern profile), 5 classes, grey midpoint always — never a hue at the midpoint:**
```
light: #a83231  #e88b8a  #f0efec  #86b6ef  #2a78d6
dark:  #eb9a99  #b34443  #383835  #2a6fc4  #86b6ef
```

**Sequential (co-occurrence matrix, map fill):** single-hue blue, steps 100–700. Discrete bins start no lighter than `#86b6ef` on light, no darker than `#184f95` on dark. **No multi-hue or rainbow ramp anywhere.**

**Surfaces & ink** — light and dark are two *composed* modes sharing perceptual **roles**, not inverted hex. The card is lighter than the page in **both** modes, so the elevation model survives the switch:

| role | light | dark |
|---|---|---|
| page | `#f9f9f7` | `#0d0d0d` |
| card | `#fcfcfb` | `#1a1a19` |
| gridline | `#e1e0d9` | `#2c2c2a` (both ≈1.25:1 vs own surface) |
| **muted ink** | **`#74726c`** (4.69:1) | `#898781` (4.85:1) |

**Light-mode muted ink is `#74726c`, not `#898781`.** Measured: `#898781` on the light surface is **3.50:1** and **fails WCAG AA** for the 11.5px axis-tick and n-badge text it is used for. It passes only AA-Large, and those labels are neither large nor bold.

**Never** `filter: invert()` or a programmatic lightness flip — it destroys hue relationships and silently breaks every contrast guarantee.

### 9.2 Type & spacing

System sans throughout; no display or serif face. Hero 48/1.0 semibold · stat value 30/1.1 semibold · panel title 15/1.4 semibold · body 14/1.5 · label 13/1.4 · axis tick & meta 11.5/1.3 · micro badge 11/1.3.

`font-variant-numeric: tabular-nums` on **axis ticks and table columns only** — hero and stat values use proportional figures. Exactly one hero figure per view.

4px grid: 4/8/12/16/24/32/48/64. Card padding 20px, inter-card gap 16px. Chart container height = plot height + 28px axis band. **No chart card may produce a nested vertical scrollbar at any width from 360px to 2560px.** Wide content scrolls inside its own `overflow-x: auto`; the page body never scrolls horizontally.

### 9.3 Marks

Bars ≤24px thick, 4px rounded data-end, square baseline end · lines 2px round cap/join · markers ≥8px · area fills ~10% opacity · gridlines and axes **1px solid hairline, never dashed**. A **2px surface-colour gap** separates every pair of touching marks; a 2px surface ring rides overlapping dots. No strokes around marks for separation.

### 9.4 Uncertainty — the signature element

**Every proportion carries a Wilson 95% score interval as a visible whisker at the bar tip**, in the secondary ink token. Not a tooltip. Not an afterthought error bar.

At n=38, p=0.5 the whisker spans ≈±16pp and the bar reads solid. At n=6, p=0.5 it spans ≈±35pp and is **visibly longer than half the bar**. That is real statistics doing the visual work — it answers "how is an n=3 bar distinct from an n=38 bar" without spending a colour channel, and it makes honesty a property of the *encoding* rather than of a caption users skip.

**Wilson specifically**: at n=5–10 the Wald interval breaks down and produces bounds outside [0,1]. Wald is banned.

**Label the interval as sampling error only.** These 40 participants are a self-selected Telegram cohort; the CI understates total uncertainty and must not lend false precision to a convenience sample.

### 9.5 Cell states (three, never conflated)

| state | rendering |
|---|---|
| **suppressed** (`n < k`) | 45° hatched placeholder **occupying the mark's slot** + lock glyph + literal text `n < 5`. Tooltip says "withheld" / "verborgen". **Never a bound like "<5" or "≤4"** — that is itself an upper bound that combines with margins to back-solve. Never a zero-length bar, never an empty gap. |
| **no data** | dashed outline, "not asked / not answered" |
| **thin but published** (`k ≤ n < 10`) | solid fill + whisker + reduced opacity + stipple + inline `provisional, n=X` badge; **percentage withheld** |
| genuine zero | `0 (0/n)`, normal styling |

Suppressed and zero **must be visually and textually distinguishable at a glance and in screen-reader output**. Conflating them actively misleads an investment decision.

### 9.6 Bilingual layout

**Every distribution chart is a horizontal bar.** Dutch option labels here are full sentences (*"De verwarming of koeling is niet efficiënt genoeg"*), 20–30% longer than English; vertical columns would force rotated axis labels.

**Plot geometry reserves `max(EN, NL)` measured label width.** Switching language changes text only — bar origins, plot width and axis positions are **pixel-identical**. Labels wrap to 2 lines at 13px then truncate with ellipsis, full text on hover, on focus, and in the table view. `label_short` (from `dim_label`) is used on axes for any label > 24 chars.

Numbers via shared `Intl.NumberFormat` instances: **`nl-NL`** and **`en-GB`** (day-first dates, not `en-US`). `toFixed(` is lint-banned inside `src/charts/`.

Legends wrap to multiple rows. Language persistence: `localStorage['maihome.lang']` → `?lang=` URL override → `navigator.languages` → default `nl`. `document.documentElement.lang` updated on every change.

**NL length lint:** build fails if an NL string exceeds 1.4× its EN counterpart within `common`, `geography`, `homes`. Playwright visual snapshots captured in **both** locales.

### 9.7 Theming

CSS custom properties in two tiers (primitives → semantic) on `:root`, selected by `<html data-theme="light|dark">`. Absent the attribute, `@media (prefers-color-scheme: dark)` applies. **The explicit toggle wins in both directions over the OS setting.**

**No-FOUC:** a synchronous inline `<script>` in `<head>`, before any stylesheet link, under 20 lines — reads `localStorage['maihome.theme']`, resolves `'system'` via `matchMedia`, sets `documentElement.dataset.theme` and `style.colorScheme`. A React effect runs after first paint, by which time a dark-mode user has already seen a white flash.

Charts read tokens via `useChartTheme()` → `getComputedStyle(document.documentElement)`, re-resolving on a `MutationObserver` for `data-theme` **and** a `matchMedia` change listener. **One token source serves CSS and charts alike** — this is precisely why CSS-in-JS is rejected: charts need concrete values at draw time.

Lint: **no literal hex, `rgb(`, or `hsl(` outside `src/theme/tokens.css`.**

### 9.8 Interaction & motion

- **Linked highlighting:** hovering or focusing an entity in any panel highlights it in every other panel within **120ms**. A given entity's colour is byte-identical before and after any filter.
- **Motion budget:** 120ms hover/focus · 180ms cross-filter re-render · 240ms panel enter · `cubic-bezier(0.2, 0, 0, 1)`. Refetch **holds the previous render at 0.6 opacity** — no skeleton flash, no layout shift. `prefers-reduced-motion` reduces all non-opacity transitions to 0ms.

The "futuristic" impression comes from instantaneous, non-blocking, layout-stable response. Sub-200ms linked highlighting across six panels reads as far more advanced than any animation.

### 9.9 Accessibility (WCAG 2.2 AA)

- Every mark focusable; arrow keys traverse within a series; Tab between panels; Enter toggles cross-filter; Escape clears. **Keyboard focus displays exactly what hover displays.** Focus ring ≥3:1 against both mark and surface.
- The entire dashboard — filtering, table toggling, language and theme switching — operable with no pointer device.
- **Every chart has a table-view twin** from the card header, under identical suppression, plus a visually-hidden generated summary sentence naming chart type, category count, the extreme value with its n / percentage / CI, and the number of suppressed categories. **Tooltips are never the only route to a value.**
- **Colour is never the sole encoding.** Legend for every chart with ≥2 series (absent for single-series); ≤4 series additionally direct-labelled; opt-in texture mode (45°/135° fills) for full CVD, print, and `forced-colors`. Status colours always ship with icon **and** label.
- `axe-core`: zero serious/critical violations across all four theme × locale combinations.
- Three light-mode categorical slots sit below 3:1 on the light surface and carry a **mandatory relief obligation** (visible labels or table view) — enforced by lint rule, not code-review convention.

---

## 10. BUILD MILESTONES

Each milestone is independently verifiable and ends with a runnable artefact. **M1 produces something you can log into.**

### M1 — Runnable skeleton with real auth (≈1 week)
`make demo` starts `maihome-portal-db` on 55432, applies `db/*.sql`, seeds one admin + **10 invite codes**, starts the API on 8088 and Vite on 5173, prints the login URL, admin credentials and the 10 codes.

Register-with-code → verify via `FileTransport` console URL → login → an empty shell with header, language selector, theme toggle, and one hardcoded panel.

**Verify:** `make demo` on a clean checkout succeeds in <5 min. Four existing `maihome-*` containers still Up and healthy. `make down` leaves them running. Ports 8088/5173/55432 bound to `127.0.0.1` only, verified by `ss -ltn`. `/etc/nginx/` and `ufw status` unchanged. **PRIV-21** (50-way concurrent redemption) passes. **PRIV-18/19** (role isolation) pass. All §6.11 startup assertions pass.

### M2 — Privacy core + synthetic data (≈1 week)
`packages/privacy` complete: thresholds, `suppress`, `complementary_suppress`, `region_partition`, `wilson`, `enumerate_cohorts`. `synth.py` reproducing every pathology. `tests/privacy/` wired as a required CI gate.

**Verify:** **PRIV-01 through PRIV-05, PRIV-10, PRIV-12** pass under hypothesis property testing including the independent back-solver. `make synth` produces a dataset where a naive equality join loses >50% on ≥4 questions. Two runs with seed 42 are byte-identical. Exactly 24 PC4 values have count 1.

### M3 — ETL, button-index path first (≈1.5 weeks)
`buttons.py` → `reconcile.py` → `geo.py` → `aggregate.py` → `load.py`. NLP stubbed (topics table empty). Runs against synthetic only.

**Verify:** button-derived per-question respondent counts and option cardinalities reproduce §0.4 **exactly**. `q_num=33` is excluded. `etl_run.reconciliation` reproduces the §0.3 drift table. Build fails if `len(options) != len(options_nl)` on any question. Country resolves to exactly 2 codes + explicit unknown. `1234AB` appears nowhere. **PRIV-06/07/09/25** pass.

### M4 — Chart primitives + Overview (≈1.5 weeks)
`src/charts/` shared package **built before any feature panel** — `HBar`, `GhostTrack`, `Whisker`, `SuppressedMark`, `Legend`, `TableTwin`, `assertPublishable`. Theme tokens, no-FOUC script, i18n scaffold with both catalogues. Filter row + cohort readout + atomic lock. Panels P1–P4.

*Without a shared primitives package first, six panels drift into six slightly different visual languages — the exact opposite of the calm system this needs.*

**Verify:** **PRIV-14/15/16/17** pass. Wilson whisker at n=6 visibly exceeds half the bar. Component gallery renders all three cell states in light+dark × EN+NL. `axe-core` clean in all four combinations. Theme toggle re-themes charts with no remount and no flash. Language toggle produces **pixel-identical** plot geometry.

### M5 — Homes, Health, Geography (≈1.5 weeks)
P5–P16, P23–P27. Pre-projected SVG region paths generated at build time.

**Verify:** **PRIV-02** (k=10 on `/health`) and **PRIV-10** (unfiltered emits 4 buckets; `country=BE` and `country=NL` both suppress the whole panel) pass. The q5×q7 cross-tab **refuses** with the real numbers. No external origin in `dist/`. No PC4 in any response, bundle, URL or DOM node.

### M6 — NLP, Concerns, Measures (≈1.5 weeks)
`taxonomy/topics.yaml` frozen and hand-translated. `classify` → `codebook` → `stance` → `devices`. Advice whitelist. P10, P17–P22, P28–P29.

**Verify:** classification reproduces 1268/41/129 and 123 after dedupe. **PRIV-08** (every emitted label ∈ frozen taxonomy) and **PRIV-11** pass. Build with egress blocked succeeds. Zero hazard scenarios in any ranked output under any filter. Topic counts are distinct-user, not message. `make kappa` runs. Issue counts are a strict subset of topic counts.

### M7 — Hardening & real-data readiness (≈1 week)
Audit hash chain + `make audit-verify`. `query_log` on every request. MFA for admin. Retention job. `/about` generated from `etl_run`. `docs/RoPA.md`, `docs/METHOD_NOTE.md`. Playwright e2e (register→login; suppression lock in NL; theme+language persistence across reload). `make etl-real` behind the double gate, reading a restored backup.

**Verify:** every **PRIV-** invariant green against both synthetic data and the structure-only live-schema fixture. `make audit-verify` detects a single-row edit. `PORTAL_DATA_RELEASE_APPROVED=false` (default) → network capture contains nothing traceable to `answers` or `chat_history`. `make etl-real` without `--approved-by` exits non-zero. `pg_stat_activity` on the live DB shows no `maihome_portal_etl` session during a real-mode run.

---

## 11. OUT OF SCOPE FOR v1

**Product**
- Any data export — no CSV, no PNG-with-underlying-data, no PDF brief, no download endpoint. *(Two designers proposed exports. Rejected: an exported "aggregate" CSV is the single most likely route for suppressed data to escape, and it needs its own disclosure review. Add in v1.1 with provenance baked in.)*
- Per-association stock scoping / "my portfolio" filters. **Not computable** — no landlord linkage exists in the data.
- Time-series or trend analysis. Single collection wave; there is nothing to trend.
- Cross-tabs beyond depth 2. The data does not bear them.
- Filter depth ≥3, and health as a filter dimension. Permanently out at this n.
- PC4-level anything.
- Verbatim, redacted, or paraphrased quotes. Permanently out.
- `feedback` table (0 rows).
- `association_admin` self-service invitation (table modelled, capability inert).

**Analysis**
- Inductive topic models, clustering, regression, significance testing, differential privacy. *(DP is the wrong tool: holding total ε≈1 across ~50 figures needs per-query ε≈0.02, i.e. Laplace scale ≈50 against counts of 3–13 — noise five times the entire sample. Worse, it addresses inference from released statistics while our adversary already knows the population, and it would license a PC4 map by making an unsafe release look defensible. Controlled suppression forces the honest "we cannot show you PC4" into the interface. Revisit at production scale.)*
- Transformer or LLM-based NLP of any kind.
- The English-language stratum as a reportable group (n=2 — disclosive by the same k rule, including in the language selector's own analytics).

**Infrastructure**
- nginx exposure, TLS termination, SURFResearchCloud port opening, ufw rules. **v1 is loopback-only.**
- Ed25519 cube signing *(not applicable — no static cube; superseded by role isolation + a separate database)*.
- Runtime differencing refusal (§C10) — logged, not enforced.
- Removing adminer from the compose stack. **Recommended** — it is the main same-site neighbour undermining cookie isolation and holds superuser-capable access to the research database — but that is the researcher's operational call, not this build's.

**Governance (blocking go-live, not blocking the build)**
- **There is currently NO legal basis for sharing participant-derived data with a housing association.** The Privacy Notice permits only publication of aggregated anonymous findings and states no commercial third-party sharing. Building this is defensible as D6.1 Step 2.3 prototype work; **pointing it at a real association user before the basis exists would be a breach regardless of how good the disclosure control is.** `PORTAL_DATA_RELEASE_APPROVED` is a technical reminder, not a legal control.
- The DPA / data-sharing instrument, the DPIA amendment, and the RoPA entry for association-user personal data (email, IP, user agent, login history — a **new processing activity** distinct from participant data).
- The `1234AB` source scrub. It is an independent Art. 5(1)(c) minimisation obligation, but it modifies research data and needs the researcher's signed authorisation recorded in `docs/DECISIONS.md`. **The portal does not touch it.**
- Approval of `taxonomy/topics.yaml` and of each real-data build's suppression summary. `--approved-by` is required; the role needs assigning.
- Whether k=5 / k=10 / floor=10 are DPO-ratified. They are configuration, not constants, precisely so a ratified change is a config edit rather than a 30-component refactor.

---

## 12. RISKS THE IMPLEMENTER MUST NOT ENGINEER AROUND

1. **The map the user asked for cannot exist as imagined.** It resolves to three regions plus a pooled bucket, two of which are Limburg on either side of a border. The resolution badge and "what's hidden" panel exist partly to make pressure to loosen k **visible and arguable rather than silent** — which is exactly how these systems fail.
2. **The free-text corpus is ~123 messages, not 1517.** If the concerns panel is treated as a headline feature, the dashboard may look sparse. This is an honest outcome that must be **planned into the layout**, not discovered at demo time. The structured questionnaire is where the signal is.
3. **34 of 40 respondents are unique on three ordinary attributes.** Depth ≤2 is not a conservative default — it is the ceiling. Any future widening of the filter vocabulary requires re-running the lattice enumeration and the back-solver test.
4. **The recipient may already know its own tenants.** Standard SDC assumes an attacker with population registers; here the attacker has better side knowledge. k=5 is a floor calibrated to recognised national-statistics practice, not a comfortable margin — and **attribute disclosure** (learning something new about a known person) bites well before identity disclosure.
5. **The build step is the single point of failure for the entire privacy posture, and its failure mode is silent under-suppression, not a crash.** That is why fail-closed client gating, the independent back-solver, the diffable disclosure report, and the named human approver all exist. They are not redundancy; they are compensating controls for one high-consequence component.
6. **Positional option indices break if `questions.options` is ever reordered or has an element inserted mid-list** (appending is safe). The `question_set_version` content-hash gate is the only thing preventing silent mis-attribution. Do not disable it.
7. **The withdrawal path is entirely untested** — `consent_status` holds 48 rows for 40 users, all accepted, and withdrawal has never been exercised. It will fail silently unless built and rehearsed deliberately. `--with-withdrawal` in the synthetic generator exists for exactly this.
8. **`chat_history` is verbatim personal data and the backups are the weakest link** (DPIA R7, HIGH, unmitigated). Hashing invite codes, session tokens and email tokens means a leaked dump yields no working credentials — but the same dump still contains every participant's messages. **Nothing in this portal improves that**, and its security posture must not create the impression that it does.