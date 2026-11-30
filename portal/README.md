# MAI-Home — Housing Association Portal

A local-only web portal that lets a housing association understand the aggregate
needs of tenants — energy, comfort, health, barriers to renovation — **without
being able to identify any individual**.

This is Work Package 6, Deliverable 6.1, Step 3.3: *"Development of interfaces
for different target users."*

---

## Quick start

```bash
cd /data/maihomestorage/maihome/portal
make db-apply       # start the portal database and apply schema + grants
make etl            # build aggregates from the source database
make invite-bootstrap   # print 10 one-time invitation codes
make dev            # API on :8088, web on :5173
```

Open <http://127.0.0.1:5173>, choose **Create account**, and register with one of
the printed codes.

`make test` runs the full suite, including the privacy gates.

---

## The constraint that shaped everything

This study has **40 consented respondents**. Measured against the live database:

- **34 of 40 are unique** on postcode + household size + home type alone. No
  equivalence class reaches three.
- 29 distinct four-digit postcodes; **24 contain exactly one person**.
- Per-question answered-n ranges from 28 to 40.

So the portal is not a dashboard with privacy filters bolted on. Disclosure
control is the architecture:

| Control | Value | Why |
|---|---|---|
| Minimum cell | 5 | The published-table convention (Eurostat/ONS/CBS) |
| Minimum cell, health | 10 | GDPR Art. 9 special-category data |
| Cohort floor | 10 | Below this the **whole page** is withheld, not individual panels |
| Max filter dimensions | 2 | Three attributes make 34/40 unique |
| Counts rounded to | 5 | Defeats differencing between published versions |
| Percentages from | n ≥ 10 | "50%" of four people describes two individuals |
| Publication gate | 3 new respondents | Consecutive versions can't isolate an arrival |

Health is a **measure only, never a filter**. That makes
`region ∧ health ∧ lives-alone` *unexpressible* rather than merely suppressed —
and the pattern of refusals is itself a signal.

Geography is published at two resolutions, and the distinction is a disclosure
decision rather than a zoom level.

The region **partition** — `BE-2`, `BE-3`, `NL-6`, plus a pooled `OTHER` that
itself clears the threshold — is country + first postcode digit. A partition is
differenceable against its own margin, so it is emitted complete or not at all
(PRIV-10).

Individual **areas** are four-digit postcodes, drawn as points on the PC4
centroid, and each one faces the ordinary cell floor. An association can select
the areas it owns and every panel recomputes for exactly those residents; the
narrowed cohort then faces the same cohort floor as any other selection. Under
the `association` profile that means most of these areas publish no number at
all, which is the honest answer at this sample size — the map draws the place
and withholds the count, rather than pretending the place does not exist.

A PC4 centroid is not an address. It is the centre of an area of a few thousand
households, and it is the granularity the study collected.

---

## Architecture

```
maihome_data  ──▶  ETL (the only component holding both DSNs)  ──▶  portal_agg
 (source DB)         extract · button indices · geo · NLP · aggregate      │
                                                                          ▼
                                              FastAPI  ──▶  React (browser)
                                            suppress + round      renders only
                                                                what it is given
```

**The portal database is a separate container** (`maihome-portal-db`,
`127.0.0.1:55432`) with its own credentials. No credential on the API host
reaches `maihome_data`, so *"the API cannot read `chat_history`"* is a fact
about the network rather than a promise about a `GRANT`. The startup assertion
enumerates what the role can actually see and refuses to boot if participant
tables are among them.

The browser never queries the database. It receives aggregates that were already
suppressed and rounded server-side.

---

## Two data defects this works around

**Answer labels have drifted.** `answers.answer` stores localised label text
that no longer matches `questions.options` — q17 matches 3 of 36, q14 matches 10
of 36. A naive join discards 40–92% of responses on the most decision-relevant
questions. The ETL therefore reads **button telemetry option indices** from
`chat_history`, which are immutable against label edits. Denominators reconcile
exactly on all 15 telemetry-covered questions.

**The advice corpus is contaminated and unrated.** `synthetic_advice` contains
civil-defence scenarios (bomb attacks, earthquakes, chemical attacks) that carry
the *highest* feasibility scores in the table — an unfiltered ranking would
advise an association to invest in attack preparedness. **1,100 of the 5,770
rows** are excluded by whitelist, leaving 4,670. Scenario names alone caught
only 920 of them: Drone Attacks, Tsunamis, Electricity Blackouts, Gas Supply
Disruption and Water System Failures reached the portal until the whitelist
gained a rule on `situation_or_location_or_device`, which names the hazard
family directly where the scenario name does not. Separately, only **3 of 5,770
rows were ever expert-rated**, so the portal flags the scores as
model-generated and does not rank on them.

**The example measure beside a need is chosen by meaning, not by hand.** The
ETL embeds each advice row once (fastembed, multilingual MiniLM, offline) and
ranks the whole library against each q6 option by cosine, freezing the result
into `portal_agg.advice_match`. There is no need→scenario table any more: the
hand-built one had no entry for noise and put "inefficient insulation" in the
bucket whose first row is about leaving a tap running. See
`etl/maihome_etl/nlp/embed.py` for what is embedded and the measurements behind
it. The card still says **example**, and nothing is ever ranked by feasibility
or usefulness.

**Its "all N measures for X" link is a second decision, not a side effect of
the first.** For one build it was: the link went wherever the winning row was
filed, which sent "I want to use less water" to 360 rows of lighting advice —
14 of them mentioning water — while the 200-row `Water Use` set could not be
reached from that card. The scenario is now a plurality vote of the need's 20
closest rows, stored with its margin in `portal_agg.advice_need_link`. Because
the example is the closest single row and the link is the closest set, the two
can name different headings; the note under the cards says so.

---

## Refresh

```bash
make etl        # refresh now
make status     # watermark, staged vs published build, breaker state
```

Refresh is **watermarked** on `max(chat_history.id)`: when nothing has happened
it costs one scalar query and returns `no_change`. It is **sequenced** by a
Postgres advisory lock. Publication is **gated** — staging advances freely, but
the live cube only moves once the cohort has changed by 3, because consecutive
versions differing by one person isolate that person. Consent withdrawal bypasses
the gate.

A failed refresh **never takes the portal down**: the last good build keeps
serving behind a circuit breaker with exponential backoff.

---

## Before real data is shown to a real association

`PORTAL_DATA_RELEASE_APPROVED` defaults to `false` and every page carries a
non-dismissible "Demonstration data" banner until that changes. Three things are
outstanding and none of them is engineering:

1. **Legal basis.** The Privacy Notice currently states that data is not shared
   with third parties and permits only aggregated anonymous publication. A
   housing association appears in neither the DPIA nor the RoPA.
2. **DPIA re-review**, since adding a recipient is a change of purpose.
3. **Expert rating of the advice corpus**, if the Measures view is ever to rank
   anything.

---

## Layout

```
db/                schema, roles, grants
packages/privacy/  thresholds · suppress · rounding · geography · wilson
etl/               buttons · geo · build · load · refresh · nlp
etl/taxonomy/      frozen topics, devices, stances, advice whitelist
apps/api/          FastAPI — auth, sessions, audit, panels
apps/web/          React + TypeScript + Vite
guardrails/        NeMo Guardrails policy layer for the Telegram bot
tests/             privacy (CI gate) · etl · api · guardrails
docs/              GUARDRAILS.md
```

`guardrails/` is about the BOT, not the portal, and it is not yet wired into the
running n8n workflow. It is also not the same thing as the moderation layer n8n
already runs — `docs/GUARDRAILS.md` opens by separating the two, because they
share a name and a database table and nothing else.

`packages/privacy` is imported by both the batch and request paths. One
implementation, one test suite — two implementations of a privacy rule always
drift.
