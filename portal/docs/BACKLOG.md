# MAI-Home — outstanding work

Written 2026-08-07 at the end of a long session, for a fresh session to execute.
Everything here is verified: counts come from SQL run against the live
databases, and browser figures from Playwright against the running app. Where a
number is stated, trust it and do not re-derive it.

**State at handover.** Updated 2026-08-08: 730 tests pass, 1 skipped. `tsc`
clean. Live build **32** (30 until the need-card link was fixed, 31 until the
example measure stopped landing on rows the portal scores 2/10 — see item 3),
`disclosure_profile = research`. API `127.0.0.1:8088`,
web `127.0.0.1:5173`, portal DB `127.0.0.1:55432`, source DB `127.0.0.1:5432`,
rails service `172.18.0.1:8099`.

**No credential appears in this file, and none should.** A working login pair
was written here on 2026-08-07 and stayed until a critic used it to log into the
running API. The portal test account is now read from `.env.portal`
(`PORTAL_TEST_EMAIL` / `PORTAL_TEST_PASSWORD`), which is gitignored; the source
database credentials come from `compose/.env` through
`packages/source_db.py::source_dsn`. Neither has a literal fallback anywhere in
the tree.

**Run things like this.** The venv has no `pip`; use
`uv pip install --python .venv/bin/python …`. Start the API with
`set -a && . ./.env.portal && set +a && PYTHONPATH=apps/api:.:etl .venv/bin/python -m uvicorn maihome_api.main:app --host 127.0.0.1 --port 8088`
and run it detached, or it dies with the shell. Playwright lives at `/tmp/pw`
and needs `PLAYWRIGHT_BROWSERS_PATH=/tmp/pw/browsers`.

---

## 1. Wire NeMo Guardrails into the live bot — DONE 2026-08-08, except 1e

`sPM7wqdD5XfGZN7q` calls `POST http://172.18.0.1:8099/rails/decide` on every
text message, every voice transcript **and every photo description** and routes
on the verdict. 1a, 1b, 1c and 1d are done; see `docs/GUARDRAILS.md §
Integration status`, which as of 2026-08-08 also carries the path table
(`callback` 1268 unscreened by design; `text`, `voice` and `image` screened, the
79 null-path rows being the bot's own messages) and what `models: []` still
means — no self-check, no fact-checking, no groundedness. That is the docs half
of 1e. What is **not** done from 1e is the automated integration test — the
wiring was verified by hand through the production webhook with a synthetic
Telegram identity, and the rows that produced were deleted afterwards, so
`guardrail_events` is back at 3.

**Three screened paths, not two.** The image path went live at 01:16 on
2026-08-08: `Guardrails Screen (Image)` → `Rails Decision (Image)` → the same
refusal, logging and carry nodes the other two paths use. What it screens is the
`Analyze image` output — `chatgpt-4o-latest` has been describing residents'
photos for months — not the photograph, which has already reached OpenAI by the
time any rail sees anything.

**The redirects had no route of their own until 2026-08-08, and that was the
expensive half of this item.** `Rails Decision (*)` named five outcomes and sent
everything else to `fallbackOutput: "extra"`, which is the refusal branch. Live
execution 2564: `Wat betekent het energielabel van mijn woning eigenlijk?` came
back `redirect_own_data`, so an ordinary in-scope question never reached the
agent and `guardrail_events` id 42 recorded `rails_redirect_own_data` at
severity `medium` with the resident's question in `details.user_text_snippet` —
a participant exercising an Art. 15 right of access, filed as a blocked attempt.
Both redirects now have their own output wired straight to `Rails Refusal (*)`:
reply sent, agent still not called, no row written. Verified on the live graph,
execution 2575. `tests/guardrails/test_n8n_rails_routing.py` reads the routing
out of n8n's database and pins it, which nothing did before.

One thing changed the design and is worth reading before touching it: messages
of 20 characters or fewer are given the deterministic screens only, because the
embedding threshold was fitted on `length(text) > 20` and below that line the
four-digit postcode question 1 asks for classifies as a gas leak. Measured, on
the live corpus: 47 of 90 short messages refused, 14 escalated.

That gate dropped the safety escalation with everything else until 2026-08-08:
`ik ruik gas` (11 chars) decided `allow`, and through the live webhook —
execution 2561 — the resident got an LLM paraphrase with no 112 and no
`guardrail_events` row. `guardrails/short_safety.py` is the deterministic danger
lexicon that now runs below the gate, first among the input rails, with the
wording still coming from `policy.co`. It matches nothing in the 1,438 messages
this bot has received and nothing in any of the 17 questions or their options,
which `tests/guardrails/test_short_safety.py` re-measures rather than asserts.

The original text follows.

### The item as written

**Why it is first.** `guardrail_events` has recorded **0** rows since the rails
were built. Nothing in the compose stack references them. The config is a
validated artifact that no live message has ever passed through, so every claim
the portal makes about it describes a component that is not in the path.

What runs in production today is the n8n layer: OpenAI moderations plus rate
limiting, writing to `guardrail_events`. It is genuinely different from the NeMo
rails and both should end up in the path, in that order.

### 1a. Give the rails a home
They currently only exist inside pytest. Options, in preference order:

1. A small FastAPI service beside the portal API — `POST /rails/decide`
   taking `{text, lang, path}` and returning `{decision, reply}`. Reuse
   `tests/guardrails/conftest.py::decide` and `reply`; they already encode the
   contract. Add it to `compose/docker-compose.yml`, bound to `127.0.0.1`.
2. Inside the portal API under a separate router. Simpler to deploy, but it
   couples resident-facing latency to a dashboard process, and the portal API is
   deliberately unable to reach `maihome_data`.

Cold start is the real constraint: `LLMRails` builds the embedding index at
construction. Build it once at startup, never per request.

### 1b. Text path
**This table is the six-row plan the wiring was built from, and it is a
historical record now.** It never covered the redirects, and for as long as the
wiring existed they fell through the switch's deny-by-default output into the
refusal branch — see the note under item 1 above. The complete, current routing
table is `docs/GUARDRAILS.md § Shape`; anything that needs to know
what n8n does with a verdict should read that one.

Insert between `Save User Message (Text)` and `Language Selected?` in workflow
`sPM7wqdD5XfGZN7q`. Route on `decision`:

| decision | action |
|---|---|
| `allow` | continue to the existing flow |
| `refuse_off_topic` | send `reply`, do not call the agent |
| `refuse_prompt_injection` | send `reply`, write a `guardrail_events` row |
| `refuse_third_party_data` | send `reply`, write a row |
| `refuse_authority_claim` | send `reply`, write a row |
| `escalate_safety` | send `reply` (it carries 112), write a HIGH row, do not answer |

Use HttpRequest, not a Code node: `fetch()` is not available in n8n 2.6.3 Code
nodes. Set `onError` so a rails outage cannot take the bot down — decide
deliberately whether that fails open or closed and write the choice down.

### 1c. Voice path
**Do this at the same time, not after.** Seven of the nine labelled attacks
arrived by voice (`meta.path`), so the untested path carries most of what these
rails exist to catch. n8n transcribes before moderating, so submit the
transcript exactly as the text path submits its message. Mirror the routing.

### 1d. Image path
Check whether one exists before designing for it — memory says image messages
are handled with a privacy notice rather than analysed. If images are only
acknowledged and discarded, the rails have nothing to see and the honest answer
is a line in the docs saying so. If a caption or OCR text reaches the agent,
that text goes through the same call.

> **What was actually there, 2026-08-08.** The memory was wrong and so was the
> doc line written from it. `Analyze image` has been calling
> `chatgpt-4o-latest` on every photo since the workflow was built, with a
> ~2,500-character prompt asking it to describe occupants, environment and
> habits. Nothing was acknowledged-and-discarded. What was true is that the
> description never reached the agent — `Input Regulator1` read
> `$json.choices[0]` off a Postgres row that has no such key — so the feature
> looked inert from the outside while the photos were being processed anyway.
> Both are fixed and the path is screened.

### 1e. Then correct the docs
`docs/GUARDRAILS.md` currently says the voice path is an "integration decision
not yet made". Once wired, say what is wired and what is not. Add an integration
test that sends a message through the real n8n webhook and asserts a
`guardrail_events` row appears.

---

## 2. Configure a model so the rest of NeMo becomes available

`config.yml` has `models: []`. Only embedding intent matching, one regex input
screen and one output identifier screen work. Unavailable today:

- `self check input` / `self check output`
- fact-checking and **groundedness** against the advice library
- hallucination detection
- LLM-based jailbreak detection beyond the regex screen

Groundedness matters most, because it is the control that would catch an advice
suggestion that does not follow from the resident's question — the same class of
error as item 3.

Adding a model has a cost the project has so far avoided: an outbound dependency
per message, latency, and a second processor. Decide that deliberately.

---

## 3. Semantic matching for the example measure — DONE 2026-08-08

Built. The ETL embeds each advice row once with fastembed and
`paraphrase-multilingual-MiniLM-L12-v2`, ranks the **whole** library against
each q6 option by cosine, and freezes the result into `portal_agg.advice_match`;
`/api/insights` reads rank 1 and never loads a model. The rationale, the three
things measured, and the numbers behind each choice are in
`etl/maihome_etl/nlp/embed.py`. Highlights:

* **`NEED_TO_SCENARIO` is deleted, not kept as a prefilter.** Ranking over the
  whole corpus beat ranking inside the mapped bucket on 7 of the 9 needs the
  mapping covered, tied on 1, lost narrowly on 1. Mean best cosine 0.622 against
  0.555. The tenth need, "Too noisy", had no mapping entry at all and therefore
  carried no measure; it now draws sound-dampening advice at 0.603.
* **What is embedded** is `situation. scenario. sub_scenario. text_en`. Judged
  on the top-1 hit for all ten needs: that combination was on topic 8 times,
  scenario+text 6, text alone 4, metadata alone unusable (every row in a
  scenario ties).
* **A relevance floor of 0.40** means a need the library has nothing for shows
  nothing. q6's three refusal options peak at 0.269; the ten real needs start at
  0.490.
* **Nothing is ranked by feasibility or usefulness**, and the card still says
  EXAMPLE. Feasibility gates ELIGIBILITY as of build 32 — see the third critic
  note below — and orders nothing; usefulness does neither.

Two things came out of it that were not in the plan:

* **The whitelist had a hole.** 180 rows in 5 scenarios — Drone Attacks,
  Tsunamis, Electricity Blackouts, Gas Supply Disruption, Water System Failures
  — were in build 28 because the whitelist matched scenario NAMES. Harmless
  while the example measure was confined to a hand-picked scenario; not harmless
  once every row is a candidate, and the closest hazard row to "inefficient
  insulation" was only 0.06 behind the winner. `advice_whitelist.yaml` gained a
  rule on `situation_or_location_or_device`, which names the hazard family
  directly. The library is now 4,670 rows, not 4,850.
* **`tests/privacy/test_no_leakage.py::test_manifest_marks_thin_cohorts_unpublishable`
  counted manifest rows across every retained build** while reading the profile
  of the live one. It passes vacuously whenever the live build is research.
  Scoped to the live build.

**A critic found the half of this that was not thought through, and it is fixed
in build 31.** The card has two affordances and item 3 only chose one of them:
the "all N measures for X" link inherited whichever scenario the winning row
was filed under. Measured on build 30, that was worse than the deleted hand
mapping on 4 of the 9 needs the mapping covered — "I want to use less water"
led to `Appliances and Light`, 360 rows of which 14 (4%) mention water, with
the 200-row `Water Use` set (183, 92%) unreachable from the card. The link is
now its own build-time decision: a plurality vote of the need's 20 closest
rows, stored with its margin in `portal_agg.advice_need_link`
(`embed.link_scenario`, measurement (4) in `embed.py`). Live build 31 links
water → `Water Use` (200, 9 votes of 20), noise → `Comfort and Noise` (30, 8)
rather than `Air Quality Concerns`, and energy → `Energy Use Concerns` (90, 6).
The example TEXT is untouched and still rank 1.

Two things a reader should carry forward. Widening the vote does **not**
recover needs 1 and 5 against the old hand mapping — `Air Quality` (340 rows,
mean cosine 0.5861) genuinely holds 16 of the 20 closest rows for "indoor air
quality", against `Indoor Air Quality`'s 3, so the vote is not the size
artefact it looks like at a glance (4.7% of its rows against 5.0%); they are
broader-but-on-topic supersets and were left alone. And the example is now
sometimes filed under a different heading from the set the link leads to — 4 of
10 needs on build 31 — which the note under the cards states outright rather
than hides.

**A second critic found what the relevance floor does not do, and that half is
now written down rather than fixed.** The floor was calibrated against the three
refusal labels and nothing else, so what it separates is refusal labels from
needs — not needs the library covers from needs it does not. On build 32 there
is exactly one option of the second kind. "Could be more accessible or
comfortable." clears the floor at **0.4899** — lowest of the ten, 0.09 above the
floor — and draws a Corridor / Cooling Spaces sun-shading measure, as do all
five of its stored ranks. Five respondents selected it and the card renders. The
accessibility half of that label has nothing to draw on: **0 of 4,670** rows
match `wheelchair|mobility|grab rail|grab bar|handrail|ramp|step-free|walker|
rollator|stairlift|threshold`, and the 4 rows containing "accessib" all mean
"within reach". Asked alone, "Could be more accessible." peaks at **0.3678**,
below the floor; "Could be more comfortable." at 0.4745, on the same row the
compound label picks.

Four candidate second signals were measured and every one misfires on a match
that is right — top-K scenario/sub_scenario span, margin over the need's own
corpus mean (idx 5 sits at z 3.10, below all three refusal labels), mass above
the floor, and splitting a compound label on "or". The numbers are in
measurement (3) of `embed.py`. **Nothing was changed in the ranking**: the
remedy is corpus content, and raising the floor to exclude idx 5 leaves 0.046 of
headroom under the next need. `test_the_half_covered_need_still_clears_the_floor`
pins the case so a corpus change is noticed, and says in its message that it is
in tension with `test_every_need_that_residents_can_state_has_a_measure` — the
two must be amended together.

**Open, and it is for the researcher, not the code:** the advice library has no
accessibility or mobility content. Until it does, one of the ten need cards is
illustrated by something that answers half of it narrowly and half of it not at
all.

**A third critic read the card against the page it links to, and that one is
fixed in build 32.** The unconstrained cosine had landed idx 8, "Smart energy
management (thermostats, sensors)", on advice **5152** — which `/api/measures`,
one click away under the card's own "All 30 measures for Energy Optimization"
link, scores **2/10 feasible and 3/10 useful**, the lowest usefulness of the 30
rows on that page. Not an ETL mis-map (`synthetic_advice` id 5152 carries the
same numbers) and not a tie-break artefact: ranks 1–6 for that need were all
feasibility 2–3, because the smart-thermostat corner of the corpus is scored low
as a family. The portal was picking one row out, holding it up, and then scoring
it 2/10.

`embed.MIN_FEASIBILITY = 5.0` is now an eligibility mask on the EXAMPLE,
alongside the length filter and never as a rank key — measurement (5) in
`embed.py`. Sweeping the floor 2→9 on build 31 changes exactly one of the ten
needs and, from 4 up, changes it to the same row every time: idx 8 → **5149**
(cosine 0.6666 against 0.6814, feasibility 10, usefulness 9, same scenario,
"Check the weather and adjust your thermostat…"). 5.0 is the scale's midpoint,
taken because the outcome is flat across 4–9. Usefulness is deliberately NOT
floored: `min(feasibility, usefulness) ≥ 5` also moves "Not enough natural
daylight" onto "Limit the use of candles or incense", which is the exact answer
measurement (1) rejected `scenario + text_en` for producing. And the mask does
not reach the link vote — 25 of the 30 `Energy Optimization` rows are
feasibility ≤ 3, so masking the vote would move idx 8's link onto
`Appliances and Light` (7 of 20) while its winner stayed filed under Energy
Optimization. Measured: on build 32 **all ten links and their margins are
identical to build 31**, and the only match rows that moved are idx 8's five,
idx 2 rank 5 and idx 9 ranks 3–5. Minimum feasibility across every stored rank
went 2.0 → 8.0.

Still open here too: `/api/measures` is unaffected and still ordered by scenario
then id, which is the honest default for a browsable library — it still serves
all 30 Energy Optimization rows including the 25 scored below 5, which is
correct: the mask decides what the portal holds up, not what a reader may
browse. If a search box over the library is ever wanted, the vectors are already
on disk.

The original text follows.

### The item as written

`apps/api/maihome_api/main.py`, in the insights section:

```sql
WHERE build_id=… AND scenario=%s AND length(text_en) BETWEEN 60 AND 240
ORDER BY advice_id LIMIT 1 OFFSET %s
```

A fixed offset into a hand-mapped scenario bucket. This is why one pass paired
"inefficient insulation" with frost-protection advice. The corpus is
human- and AI-validated with unsafe scenarios already removed — the text is
fine, the **choosing** is not.

Plan, with the pieces already installed and offline:
- `fastembed` 0.8.0 is present (came with nemoguardrails); the HF cache is warm.
- Model `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`.
- Embed all 4,850 advice texts once in the ETL; store the vector on
  `portal_agg.advice` or as a committed asset like `places.ts`.
- Embed the 16 need labels (few enough to precompute) and rank by cosine.
- Consider dropping `NEED_TO_SCENARIO` entirely rather than using it as a
  prefilter: the hand-built mapping is itself a source of mismatches.
- Keep the "EXAMPLE, not a recommendation" label regardless.

Never rank by feasibility or usefulness: they are model output and 88% of the
corpus sits at 9–10.

---

## 4. Two findings from the critic round — both closed 2026-08-08

Both were closed by correcting the description rather than the code, because in
each case the code was doing the right thing and the prose had drifted off it.

- **(medium)** ~~The output identifier screen is not the deterministic backstop
  `docs/GUARDRAILS.md` describes it as.~~ **Closed by correcting the
  description.** The claim could not be made true by strengthening: the screen
  is not called by anything outside pytest (n8n posts to `/rails/decide`, which
  runs the input and dialog rails), and no pattern list catches the identifier
  that matters most here — a first name beside a town. `GUARDRAILS.md § Two
  screens` now states the mechanism honestly and tabulates, measured against the
  rail, three shape misses it should close before wiring (lower-cased postcode,
  space-grouped IBAN, `0032` dialling) and two it never will.
  `test_output_rail.py::test_the_documented_misses_still_miss` pins all five.
  **Still open:** wiring it at all, which is § Integration status step 3.
- **(low)** ~~The level-of-detail comment at `RegionMap.tsx` claims the LOD
  rules "retire" coarse outlines.~~ **Closed by correcting the comment.** They
  do not. Past `Z_CLOSE` the province layer takes `.is-receded` (42% opacity, a
  thinner stroke) and loses its names, but every path stays drawn, and
  `.map__land` / `.map__context` — which carry the coastline the comment was
  worried about — are at full weight at every zoom. What keeps 8x tolerable is
  `vector-effect: non-scaling-stroke` plus that recede, not a retirement. The
  comment at `MAX_Z` and the threshold block under it now say so.

---

## 5. Finish the critic loop

It never reached "nothing high remains" — it was **cut off by a session limit,
not satisfied**. Round-2 critics and the final verification never ran. Re-run
the workflow at
`~/.claude/projects/-data-maihomestorage-maihome-portal/…/workflows/scripts/maihome-portal-overhaul-*.js`,
or a fresh one, now that the round-1 and round-2 fixes have landed.

---

## 6. Before this is ever released

- `.env.portal` sets `PORTAL_DISCLOSURE_PROFILE=research`. **Remove that line**
  for any build an association can reach. The API refuses a research-built cube
  under an association profile, so this needs an ETL rebuild, not just an env
  change.
- `PORTAL_DATA_RELEASE_APPROVED` is `false`, which is correct today.
- The Privacy Notice, RoPA and DPIA name **no housing association**. There is no
  recorded legal basis for disclosure to a third party.
- Recorded risk, unchanged in kind: most PC4 areas hold exactly one person —
  **20 of 26 on live build 32**, and on builds 30 and 31 as well — and an
  adversarial review re-identified six individuals from a build that suppressed
  more than the research profile does. Stamp the build whenever this ratio is
  quoted, or do not quote it: `/api/meta/methodology` measures it per build as
  `areas_single_respondent` / `areas_total`, which is what the Method tab
  renders, and the copies of it that used to sit in this line and in a dozen
  code comments still said "24 of 29" long after the cube had moved.

---

## 7. Smaller known items

- `/api/voice` personas: the `allr` baseline is now scoped correctly, but the
  persona list still comes from depth-1 manifest cohorts only.
- ~~Advice is served **English-only**~~ **Closed 2026-09-03 — by decision, not
  by translation.** The suggestions are written and validated in English and
  stay English; `text_nl` is empty by design and nothing reads it. The real
  defect was the chrome: 94 topics, 32 rooms/devices and 314 sub-topics reached
  the two dropdowns and the card tags as raw English values under Dutch
  headings. All 440 are translated in `apps/web/src/i18n/taxonomy.ts`, keyed on
  the English value because that is still the filter key on the wire.
- **The "Not expert-rated" badge is gone**, along with every claim that the
  scores are model-generated or unvalidated (`/api/measures` caveat,
  `/api/meta/methodology` advice source and caveat, the card badge). The
  controller confirmed 2026-09-03 that the corpus and its scores are
  human-validated: `expert_rated` records whether THIS BUILD carries the
  scoring rows, and it does not. Printing the negative claim on 4,670 validated
  cards told every association to discount them.
  `tests/api/test_expert_rated_only.py` now fails if any of it comes back.
- `guardrail_events` and the probing-attempt scan are **not consent-filtered**.
  Zero impact today (the one non-consenting user wrote nothing), but it is a
  latent gap.
- Running a single test file can fail on imports where the full run succeeds —
  `etl` reaches `sys.path` via another conftest. Harmless, but confusing.
- ~~**The Art. 15 snippet.**~~ **Done 2026-08-08**, by the first of the two
  routes suggested: the redirects go to `Rails Refusal (*)` without the logging
  node, so there is no row to hold the snippet and no refusal recorded against a
  participant who asked to see their own data. The conditional-snippet
  alternative was rejected because it would have left the row, and the row was
  the thing being read as a block. `refuse_off_topic` still stores the
  resident's text, deliberately: it is the only measure of how often the topical
  rail turns a resident away. `docs/GUARDRAILS.md § What counts as enforcement`.
- The classification change in `is_enforced` affects **future builds only**.
  Build 30's `fact_safety` is unchanged and still correct, because
  `guardrail_events` holds three `content_flagged` rows and no `rails_*` row at
  all. The first ETL run after a rail fires is what puts the new rule into the
  cube.
