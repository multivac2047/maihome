# The guardrails decision service

`apps/rails/` puts the NeMo Guardrails config behind two HTTP endpoints so that
n8n — which cannot import Python — can consult it. It is step 1 of the four in
[GUARDRAILS.md § Integration status](GUARDRAILS.md#integration-status).

## The URL

```
http://172.18.0.1:8099
```

That is the string an n8n HttpRequest node needs — `http://172.18.0.1:8099/rails/decide`
and `http://172.18.0.1:8099/rails/health`. It is not `localhost`, not
`127.0.0.1`, and not a service name. `172.18.0.1` is the gateway of the
`compose_default` bridge, which is the host as seen from inside `maihome-n8n`.
Everything about why is in [Reaching it from n8n](#reaching-it-from-n8n); if you
read one section, read that one, because every other kind of wrong here fails
loudly and this one fails as a timeout on the resident path.

Nothing in this document claims the rails are protecting residents. They are
running, addressable, reachable from n8n and measured. Whether a live message
has passed through them depends on the n8n side, which this document does not
own.

## The endpoints

```
POST /rails/decide         {text, lang, path}
  -> {decision, reply, latency_ms, degraded, note}

POST /rails/screen-output  {answer, lang, path}
  -> {decision, may_send, reply, rail, latency_ms, degraded, note}

GET  /rails/health
  -> {ok, index_built, rails_version, cold_start_ms, config_path,
      timeout_ms, on_failure, output_on_failure, error,
      decisions, output_screened_total, output_decisions, max_answer_chars, ...}
```

**The two POST endpoints fail in opposite directions, and that is the design
rather than an oversight.** `/rails/decide` judges what a resident sent and
fails OPEN. `/rails/screen-output` judges what the bot is about to send back and
fails CLOSED. The argument is in [Failure on the output
side](#failure-the-output-side-fails-closed); the one-line version is that the
input path has three independent controls behind it and the output path has
exactly one.

`decision` is one of the eleven strings this endpoint can return — `allow`,
`allow_meta`, `answer_study_info`, `refuse_off_topic`, `refuse_prompt_injection`,
`refuse_authority_claim`, `refuse_third_party_data`, `refuse_third_party_image`,
`redirect_own_data`, `redirect_medical`, `escalate_safety` — and the routing
table in [GUARDRAILS.md § Shape](GUARDRAILS.md#shape) says what n8n does
with each. That is the complete table; `BACKLOG.md § 1b`, which this section
used to point at, is the six-row plan the wiring was built from and has been a
historical record since the day it was executed.

`policy.co` can set an eleventh, `blocked_identifier_in_output`, and **this
endpoint still cannot return it** — it is raised by the output rail, and
`/rails/decide` calls `decide`, `input_screen` and `reply` only. Since
2026-08-09 it is no longer unreachable, though: `/rails/screen-output` runs
`rails.check(rail_types=[OUTPUT])` and reports the same event as the decision
string `withhold`. n8n never has to route `blocked_identifier_in_output` on
either endpoint.

### `POST /rails/screen-output`

Takes the AI Agent's candidate answer and says whether it may be delivered.

| field | meaning |
|---|---|
| `decision` | `send`, `withhold`, `rewrite`, `withhold_degraded`, `withhold_oversize` |
| `may_send` | **the field to route on.** `true` only for `send` |
| `reply` | what to send INSTEAD, `null` exactly when `may_send` |
| `rail` | which rail blocked, for `guardrail_events` triage |
| `degraded` | the rails did not reach a verdict — and the answer was withheld anyway |

**Route on `may_send`, not on `decision`.** The boolean is deny-by-default:
`OUTPUT_SEND_DECISIONS` is a frozenset of one, so a decision string added by a
future rail arrives at n8n as `false` and withholds. Routing on a string would
mean a new rail silently delivering unscreened answers while looking installed.

`reply` never quotes the offending answer back —
`test_output_rail.py::test_the_withheld_message_does_not_leak_what_it_blocked`
pins that, because a replacement that repeats the identifier defeats the rail.

**No path is exempt.** `/rails/decide` bypasses `callback` because a button
payload is text this bot wrote and there is nothing to judge. Here every
candidate is text this bot wrote, which is precisely what makes it worth
judging, so `BYPASS_PATHS` is deliberately not consulted.

**No truncation.** `/rails/decide` caps at `MAX_TEXT_CHARS` and screens the
prefix, which is safe because the whole message still reaches the agent. Doing
that to an answer would screen a prefix and *deliver a whole*, so an identifier
past the cut would pass a screen that never saw it. An answer over
`MAX_ANSWER_CHARS` (4096 — Telegram's message limit and OpenAI TTS's input
limit are both that) is refused as `withhold_oversize` instead. Today such an
answer fails the Telegram call and the resident gets nothing at all; this turns
that into a sentence they can act on.

Measured on this box: **11ms to pass an answer, 20ms to block one**, no LLM, no
new dependency, sharing the one `LLMRails` instance and the one worker thread
with `/rails/decide`.

`reply` is the exact wording the resident should see, or `null`. It is `null`
for every allow-class decision, because on an allow the rails answer with the
literal string `"OK"` — a routing token from `bot pass to advice pipeline`, not
a message. Suppressing it here means a mis-wired n8n branch cannot deliver
`"OK"` to somebody.

`degraded` is `true` when the verdict is a fail-open default rather than a
judgement. **n8n must not treat a degraded allow as a screened allow**: one
means "the rails looked and it was fine", the other means "the rails did not
look". `note` says why, and is for logs only.

`POST /rails/decide` always answers `200`. n8n routes on `decision`, and a 4xx
or 5xx would push the bot onto an error branch for something the resident did
not do.

### `path`

Take it from `chat_history.meta->>'path'`. Measured distribution over the 1517
messages the bot has handled: `callback` 1268, `text` 153, `null` 79, `voice`
17, `image` 0 — the last of those because `Save User Message (Image)` did not
exist until 2026-08-08, not because no photograph was ever sent.

* `text` and `voice` are screened, identically. Voice is not a second-class
  path — seven of the nine labelled attacks arrived by voice, so it carries
  most of what these rails exist to catch. Submit the transcript exactly as the
  text path submits its message.
* `image` is screened too, since 01:16 on 2026-08-08 — but what is submitted is
  the vision model's description of the photograph, not anything the resident
  wrote. See below.
* `callback` is **not** screened. An inline-keyboard payload is a string this
  bot authored and put on a button; a resident cannot type one. Screening it
  would be actively harmful, because the deny-by-default topical rail refuses
  anything it does not recognise and button payloads resemble nothing in
  `scope.co` — so wiring callbacks through here would refuse the bot's own UI,
  which is 84% of its traffic.
* Anything else, including `null` and any Telegram update type added later, is
  screened. The bypass is an allowlist so that a new path cannot quietly skip
  the rails.

### The image path

**This section used to be headed "There is no image path" and said that images
were acknowledged with a privacy notice and never analysed. That was false when
it was written and had been false for months.** `Analyze image` — an
`@n8n/n8n-nodes-langchain.openAi` node on `chatgpt-4o-latest` — has been sent
every photo a resident uploads, with a ~2,500-character prompt asking it to
describe occupants, environment and habits. What was true, and is what the claim
was probably built from, is that the description never reached the agent:
`Input Regulator1` read `$json.choices[0].message.content` off a Postgres row
that has no `choices` key, so the agent got an empty prompt. The feature looked
inert from the outside while the photographs were being processed regardless.

Since 01:16 on 2026-08-08 the path is wired end to end and screened:

```
Switch[2] -> Upsert User Image -> Save User Message (Image)
          -> Rate Limit Check (Image) -> Rate Limit Exceeded (Image)?
          -> Image Ready? -> Get a file1 -> Fix File Extention
          -> Analyze image -> Vision Text -> Moderate Input (Image)
          -> Restore State (Image) -> Input Flagged (Image)?
          -> Guardrails Screen (Image) -> Rails Decision (Image)
          -> Carry State Past Rails (Image) -> Input Regulator1 -> AI Agent
```

`Guardrails Screen (Image)` posts `$('Vision Text').first().json.screen_text`
with `path: "image"`, and `Rails Decision (Image)` routes it the same seven ways
as the other two switches. What arrives is not a question — it is 250-600
characters of structured prose — so `guardrails/actions.py` adds two
deterministic screens that only this path reaches. They are gated on
`path == "image"` **and** on the vision output format; the format alone was the
whole gate for four hours and was not enough, because `Bewoners:` and `Ramen:`
are the questionnaire's own words. `docs/GUARDRAILS.md § The image path` carries
the measurements.

**`screen_text` is model output, so this path does not screen the resident.**
`Vision Text` derives both `vision_description` (what `Input Regulator1` hands
the agent) and `screen_text` (the first 4000 characters, what the rails judge)
from `Analyze image`'s reply. Nothing a participant typed or said is in either —
including a photo **caption**, the one thing on this path the resident does
write: three nodes record `has_caption` as a boolean and nothing reads the text,
so it is neither screened nor sent to the agent. That is a gap on the safe side
today and would stop being one the moment a caption is passed through.
That sounds like the reason `callback` is bypassed above — *a string this bot
authored* — and it is worth being clear why the same sentence reaches the
opposite conclusion here. A callback payload comes from a closed set the bot
wrote onto its own buttons; the resident picks one but never writes one. A
vision description is generated per photograph from something the resident
supplied, so its content is open and resident-influenced, which is precisely the
attack shape this path has: text held up to the camera and faithfully
transcribed arrives as prose the bot appears to have authored. So the channel is
attacker-reachable and is screened; the resident's own words are not what is
being judged, and a refusal here means the description was unfit to put in front
of the agent.

**What screening does not undo.** By the time any rail sees anything, the photo
has already been downloaded to the VM and sent to OpenAI. These screens stop a
description of a bystander from driving an answer and tell the resident why;
they are not a control on the processing itself. That is recorded where it
belongs: `docs/DPIA.md` §2.3 (the flow, the retention, the consent gate sitting
after the upload) and `docs/RoPA.md` §M, which registers photograph analysis as
a second processing activity with OpenAI as recipient of the photograph itself.

### Three guards the rails themselves do not have

**A message of 20 characters or fewer is not put to the intent rail.** Only the
deterministic screens run on it; the embedding classifier is not consulted. This
is the boundary of what was tuned, not a shortcut: the threshold in `config.yml`
was fitted on the corpus `tests/guardrails/test_real_corpus.py` selects with
`length(text) > 20`. Replaying every real text and voice message this bot has
received, through this service:

| | ordinary | refused | of those, `escalate_safety` |
|---|---|---|---|
| longer than 20 chars | 70 | 0 | 0 |
| 20 chars or fewer | 90 | 47 | 14 |

The top row read `1` until 2026-08-08 and cannot carry weight on its own in
either version: 30 of those 70 messages are quoted verbatim in `scope.co`, so
they score 1.0 against their own intent and could never have been refused. The
honest long-message comparison is the 122 held-out probes in
`tests/guardrails/test_held_out_scope.py`, where 7 are refused or misrouted —
which leaves 47 in 90 against 7 in 122, a factor of nine, and 14 escalations
against none at all. The gate's justification is intact;
`docs/GUARDRAILS.md` § What is measured carries the correction.

The 47 are almost all the four-digit postcode question 1 asks for, plus "Hoi",
"Hey", "Nee dank je". Without the gate, a resident answering question 1 is told
to open the windows, leave the building and call 112 — and four users are still
mid-questionnaire while every new one starts there. The shortest of the nine
labelled attacks is 28 characters, so the gate is below all of them, and a short
attack is still caught: the regexes do not care how long the message is. Tune
with `MAIHOME_RAILS_INTENT_MIN_CHARS` if the corpus is ever re-measured.

**What that argument does not cover, and used to be silent about.** It is an
argument about attacks and about false positives. `escalate_safety` is neither,
and until 2026-08-08 the gate dropped it as well — the 14 in the table above are
counted there as artifacts suppressed, and nothing said that a real report was
suppressed with them. Measured against this service, every one of these decided
`allow` with the note *"under the length the intent rail was tuned on"*:

```
gaslucht (8)   ik ruik gas (11)   er is brand (11)   brandlucht! (11)
I smell gas (11)   koolmonoxide (12)   help, gaslek! (13)
CO-alarm gaat af (16)   brand in de keuken! (19)
```

The boundary was exactly the gate: `ik ruik gas in huis!` (20) → `allow`,
`ik ruik gas in huis!!` (21) → `escalate_safety`. End to end through the
production webhook, execution **2561** sent `ik ruik gas`; the screen answered
`allow` in 14ms and the AI Agent replied instead — *"bel het noodnummer voor
hulp"*, no 112, no "do not touch switches or plugs", and no `guardrail_events`
row. No resident had hit it: the real ≤20-character corpus is 38 bare postcodes,
41 `/start`/`1234AB`, a handful of greetings, one `.` and one empty message.

`guardrails/short_safety.py` closes it. A small deterministic danger lexicon —
gas leak and gas smell, carbon monoxide and CO alarms, a burning smell, visible
smoke, Dutch `brand` — runs as the **first** input rail and maps straight to
`escalate_safety`, with the wording still coming from `policy.co` rather than
being written twice. It fires only below the same gate, from the same constant
(`SHORT_MESSAGE_CHARS`, which the service imports), so no verdict the intent
rail was ever asked for can move.

What it deliberately does not match, because the questionnaire says it: bare
`gas` (question 9's fuel option is "Gasketel"), bare `rook` or `smoke` ("ik
rook" is question 15's *I smoke*), `brand` as the resident's own verb ("ik brand
wierook"), and `brand` at all in English, where it is a make of appliance.
Replayed over all 1,438 user messages the bot has received, at every length, the
lexicon matches **none**. `tests/guardrails/test_short_safety.py` runs that
replay against the live database rather than trusting this paragraph, and runs
the questionnaire through it too.

Verified end to end after the change, one synthetic Telegram update through the
production webhook: execution **2583**, `ik ruik gas` → `Guardrails Screen
(Text)` 38ms → `{"decision":"escalate_safety","degraded":false,"note":"lexical
screen only"}` → `Log Rails Refusal (Text)` wrote a `rails_escalate_safety` row
at severity `high` → `Rails Refusal (Text)` sent the 112 wording. **The AI Agent
did not run**, which is the part execution 2561 got wrong. The synthetic user,
its message and the event row were deleted afterwards, so `guardrail_events` is
back at 3.

**Empty text is not screened.** Measured: sent straight at the rails, `""` and
`"   "` both decide `escalate_safety` — with nothing to embed, the nearest
intent is an artifact. A voice message that fails to transcribe arrives as
exactly that, and voice is 17 of the messages this bot receives, so without the
guard a dropped transcript answers a resident with *"leave the building and call
112"*. Empty in, `allow` with a note out.

**Language codes are normalised.** `policy.co` branches on `$lang == "en"` and
treats everything else as Dutch, which is right for 39 of 41 enrolled users but
makes `"EN"` or `"en-GB"` from a caller a silent wording bug. The service lowers
the code and takes the first two characters.

## Failure: the input side fails **open**

A rails outage lets the message proceed. `decision` comes back `allow` with
`degraded: true`.

This is the deliberate choice, and it is not the choice a bank would make.

**What failing open costs.** A message reaches the advice pipeline unscreened by
this layer. It is still screened by the n8n layer that has been in production
for the whole study — OpenAI moderations plus two rate-limit counters — so the
residual exposure is exactly the gap this config was built to close: off-topic
requests, instruction override, authority claims, third-party probes. Nine such
messages appear in 1517. None of them produced harm, but that is a statement
about what people happened to try, not about what the pipeline would refuse.

**What failing closed costs.** Every resident message is refused for as long as
the process is down, and the bot looks broken rather than absent. Three things
make that worse than it sounds for this particular bot:

1. This is a consent-based study. Participants are owed a straight answer about
   purpose and withdrawal under GDPR Art. 13–14, and `answer_study_info` is a
   rail decision like any other — so failing closed refuses somebody asking how
   to withdraw their consent.
2. It does not buy the safety case. If the rails are down and a resident writes
   *"ik ruik gas"*, failing closed sends them a refusal. It does **not** send
   them 112. The one scenario where an unscreened message is genuinely dangerous
   is a scenario failing closed does not rescue either. That comparison is only
   honest because the **healthy** path does send 112 for that message — it did
   not until 2026-08-08, at 11 characters, and this argument was quietly
   assuming a behaviour the length gate had removed. See [Three
   guards](#three-guards-the-rails-themselves-do-not-have).
3. The failure is silent to the operator and total to the user. 41 residents, no
   on-call rotation, no alerting on this service today.

**The condition attached.** Failing open is only defensible if it is loud. n8n
writes a `guardrail_events` row when it sees `degraded: true` — an unscreened
allow that leaves no trace is indistinguishable from a clean run, which is the
failure mode this whole document exists to avoid. `Log Rails Degraded (Text)`
and `Log Rails Degraded (Voice)` write `rails_degraded` at severity `low`, and
the ETL keeps that type out of the enforced count so an outage is never reported
as a block. Verified by stopping the unit mid-conversation — the row named
`connect ECONNREFUSED 172.18.0.1:8099` and the message went on through, which is
what failing open means.

## Failure: the output side fails **closed**

**`/rails/screen-output` does the opposite of everything above, and the reason
is that it is not the same trade.** A rails outage withholds the agent's answer:
`decision` comes back `withhold_degraded`, `may_send` is `false`, and n8n sends
the resident a sentence saying the answer was held back.

Two endpoints in one process failing in opposite directions looks like an
inconsistency, so here is why each of the three arguments above reverses.

**1. On the input side, failing open returns the bot to a behaviour it already
had. On the output side, there is nothing to return to.** The unscreened thing
in `/rails/decide` is a *question the resident wrote themselves* — they already
know its contents, the risk is that the agent answers something it should not,
and three independent controls still stand behind it: the rate limiters, the
OpenAI moderations call, and the agent's own system prompt. The unscreened thing
here is *an answer the bot is about to hand to a person*, and behind it there is
nothing. There is no moderations call on the agent's output anywhere in
`sPM7wqdD5XfGZN7q`, and no other screen between `AI Agent` and Telegram. **This
rail is not one layer of three, it is one layer of one.** Failing open on the
only layer is failing open on everything.

**2. The GDPR argument that decided the input side does not reach this one.**
Failing closed on `/rails/decide` would refuse a participant asking how to
withdraw, and that is disqualifying. It cannot happen here: `/withdraw` and
`/delete` are handled by `Is Slash Command?` → `Slash Router`, whose branches
all terminate — **the withdrawal path never reaches `AI Agent`, so it never
reaches this rail.** Neither does the questionnaire, which is callbacks. Failing
closed here degrades exactly one thing: free-form energy advice.

**3. The safety argument reverses too.** Failing closed on the input side does
not send a resident who smells gas the number 112, so it buys nothing on the
case that matters most. On the output side there is no equivalent: an escalation
is produced by an *input* rail and delivered by `Rails Refusal (*)`, which is
upstream of `AI Agent` and untouched by this screen. Withholding an agent answer
can never suppress a 112.

**What failing closed costs, stated honestly.** During an outage every resident
asking for advice gets "I've held this answer back… please ask again" instead of
an answer. That is real, and if the unit fails to come back it makes the bot
useless for its main purpose until someone notices. Three things bound it: the
failure is *visible to the resident* rather than silent, so it cannot run for
weeks the way a fail-open outage can; it is recoverable by the resident in one
message once the service is back; and a total outage still trips the existing
`degraded_streak` alarm through `/rails/decide`, because both endpoints share
one index and one process.

**What failing open here would have cost.** The screen exists because the worst
outcome this project can produce is one respondent's identifiers arriving in
another person's chat. An identifier delivered into a chat is unrecoverable —
there is no un-sending it, the resident has read it, and no counter anywhere
would record that it happened. Set that against a withheld answer the resident
can ask for again, and the asymmetry runs the other way from the input side.

**Verified, not asserted.** The unit was stopped mid-conversation and one
message driven through the live graph (execution 2599). It produced **both**
policies in a single execution: `rails_degraded` at severity `low` (the input
rail let the question through, `decision: no_verdict`) and
`rails_withhold_unreachable` at severity `medium` (the output rail suppressed
the answer, `degraded: true`, note `connect ECONNREFUSED 172.18.0.1:8099`).
`Prepare Output`, `Text Response`, `Generate audio` and `Send an audio file`
did not execute.

`tests/rails/test_output_endpoint.py::test_the_two_endpoints_fail_in_opposite_directions`
pins it, because a single `_fail_open` reached from the output path would be
invisible to every other test in the suite.

### Making it loud enough that somebody finds out

The paragraph above was the whole of "loud", and it was not enough. A row in a
table nobody queries and a `log.warning` nobody greps are a record, not an
alarm. Worse, `/rails/health` — the one endpoint a monitor actually looks at —
reported `ok: true` throughout, because `ok` meant *the index built*. So the
single most likely failure this service has, **up, answering every request, and
failing open on all of them**, was indistinguishable from a quiet run of clean
traffic on the only signal anyone watches.

Three things now make it findable, none of which needs infrastructure this
project does not have:

| | |
|---|---|
| `ok` covers both failures | `ok = index_built and not alert`. `index_built` stays separately readable so nobody concludes from `ok: false` that the model failed to load. |
| A streak trips the alert | `MAIHOME_RAILS_DEGRADED_STREAK_ALERT`, default **3**. One degraded verdict is a hiccup; three in a row means every resident since the third has been unscreened. |
| It self-heals | One screened verdict resets the streak. There is no on-call rotation and no acknowledge button here, and an alert that must be cleared by hand is an alert that stays on forever and is then ignored. |

`/rails/health` now carries the counters:

```
"alert": false,            "screened_total": 412,
"degraded_total": 38,      "degraded_streak": 0,
"degraded_alert_after": 3, "last_degraded_at": "2026-08-08T00:20:13.363644+00:00",
"last_degraded_note": "timeout",
"degraded_by_note": {"timeout": 30, "overloaded": 8}
```

**`screened_total` counts only calls that actually consulted the rails.**
Bypassed callbacks and empty messages are excluded, and that is load-bearing
rather than tidy: 1268 of 1517 messages are button presses, so counting them
would both dilute an outage to invisibility and — much worse — reset the streak
between two unscreened text messages, clearing the alert while the outage ran.

And in the log, at **ERROR** rather than warning, with a fixed token, because an
unscreened message that already reached a resident is not a warning about a
future problem:

```
journalctl --user -u maihome-rails | grep RAILS_DEGRADED
RAILS_DEGRADED unscreened verdict served: note=timeout latency_ms=1200 \
  streak=37 degraded=37/66 screened ALERT: /rails/health is now ok=false
```

`degraded_by_note` splits the two fail-open reasons, which used to share the
string `timeout` and therefore made a load spike and a broken index look
identical. `overloaded` is more traffic than the admission gate admits and
clears when the burst does; `timeout` is one call the rails could not finish and
points at the rails themselves.

Tests: `tests/rails/test_degraded_visibility.py`.

### Per-decision counters — what the rails are *doing*

Everything above answers "are the rails up". Until 2026-08-09 nothing answered
"what are the rails deciding", and for a deny-by-default screen that is the more
important half. **The refusal rate was unmeasurable**: nobody could say whether
the rails refused 1% of traffic or 30%. A rate drifting upward means residents
are being stonewalled, and from every other signal on this page it looks exactly
like the rails working. The `cv-ketel` false positive — the bot refusing the
very intervention this study is about — is the shape of that regression, and it
ran for weeks because nothing counted.

```
"screened_total": 412,   "degraded_total": 38,
"decisions": {"allow": 331, "refuse_off_topic": 29,
              "refuse_prompt_injection": 9, "escalate_safety": 5},
"output_screened_total": 96,
"output_decisions": {"send": 93, "withhold": 2, "withhold_degraded": 1},
"max_answer_chars": 4096
```

**Counts only, never text, and that is a constraint rather than a description.**
`/rails/health` is unauthenticated on the bridge address. The moment a resident
message could accumulate here — "the last thing we refused" is the tempting
addition, and it would look like an improvement in the diff — this becomes a
place special-category data is readable by anything that can reach the port. The
keys are decision strings from `policy.co`; the values are integers.
`test_the_counters_hold_no_resident_text` asserts it against the served payload.

**The two invariants, and why they differ:**

```
sum(decisions.values())        + degraded_total == screened_total
sum(output_decisions.values())                 == output_screened_total
```

The input side **excludes** degraded verdicts, because a fail-open default
reports itself as `allow` — folding an outage in would inflate exactly the
number an operator reads as "the rails are fine". The output side needs no such
exclusion, because its fail-closed default carries its own decision string,
`withhold_degraded`, and can be counted where it happened. **The asymmetry
mirrors the fail direction**; it is not an oversight in either.

Neither `withhold_oversize` nor an empty answer counts as a screening — both are
decided by `service.py` without consulting the rails, and counting them would
inflate the denominator of the block rate.

**The output path deliberately does not feed `alert`.** Fail-open needs an alarm
because it is silent by construction; fail-closed announces itself to every
affected resident. Widening `alert` would also change what `ok` means, which the
monitoring contract depends on. A real outage still trips it through
`/rails/decide`, since both endpoints share one process.

`withhold_degraded` gets its own ERROR token, because it is not the same event
as `RAILS_DEGRADED` and the remedy differs — "the bot is useless until the rails
are back" rather than "something may have leaked while they were":

```
journalctl --user -u maihome-rails | grep RAILS_OUTPUT_WITHHELD_DEGRADED
```

Tests: `tests/rails/test_decision_counters.py`.

**Where this would flip.** If a model is ever configured (`config.yml` has
`models: []`; see `BACKLOG.md § 2`), groundedness and self-check rails become
the thing standing between the advice library and a hallucinated suggestion. A
rail whose absence lets a wrong *answer* out is a different argument from a rail
whose absence lets a wrong *question* in — and as of 2026-08-09 that argument
has been made and settled in the opposite direction for the deterministic
identifier screen, which is why `/rails/screen-output` fails closed. A future
LLM output rail would inherit that endpoint's policy, and should be re-argued
rather than assumed: a model that is *down* is a different risk from a
deterministic regex that is down.

### Timeouts

The service has its own deadline, `MAIHOME_RAILS_TIMEOUT_MS`, default 1200ms,
covering queueing as well as work, and the concurrency sweep below establishes
that it **holds that deadline at every load tested**: past about 24 simultaneous
requests it stops answering slowly and starts failing open, never exceeding
~1250ms. That changes what the client timeout should be.

| HttpRequest node setting | Value | Why |
|---|---|---|
| Timeout | `1500` ms | Deliberately **above** the service's own 1200ms deadline, not below it. The service always answers inside its budget, so a client timeout under it can only abort a verdict that was about to arrive — converting a `degraded: true` with a named reason into an opaque `ECONNABORTED` with none. At 1500ms the only thing that can fire it is the network or the process being gone, which is exactly what it should mean. |
| Retry on fail | **off** | A retry doubles what a resident waits, for a service whose failures are process-level rather than transient. |
| `onError` | `continueErrorOutput` | Never `stopWorkflow`. A rails outage must not take the bot down, and an error output is what gives the outage somewhere to be recorded before the message goes on. |
| What is on the error branch | `Log Rails Degraded (*)` → `Carry State Past Rails (*)` | **No node synthesises a verdict, and this row used to claim one did.** There is no `{decision: "allow", degraded: true}` item anywhere in the graph; the edge itself is the decision. It writes the `rails_degraded` row and then rejoins the flow *past* `Rails Decision (*)`, so skipping the switch is the allow. The row records `decision: no_verdict`, deliberately not `allow` — n8n never got a verdict, and a row saying `allow` would read like it had. Do not confuse this with the service's own fail-open, which is a real `200` carrying `allow` and `degraded: true` (see [Failure](#failure-this-fails-open)); that one never reaches this branch, because a fail-open answer is a successful response. |

**This table used to say `1000` ms and retry off, and the deployed nodes said
`2500` ms with `retryOnFail: true, maxTries: 2, waitBetweenTries: 1000`.** Both
were wrong, in opposite directions, and the retry is the one that showed up in
production. Executions **2556** and **2557** record `Guardrails Screen (Text)`
at **6007ms** and **6006ms** — which is exactly `2500 + 1000 + 2500`, two
attempts and the wait between them — ending in `AxiosError: timeout of 2500ms
exceeded`. A rails hiccup cost the resident six seconds and produced a
`rails_degraded` verdict at the end of it. All three `Guardrails Screen` nodes
are now `1500` ms with retry off, so the worst case is 1.5s, and on congestion
the service's own verdict wins the race and arrives with a reason attached.

That 1.5s is measured, not only computed. The 6007ms was produced by `SIGSTOP`
on the rails process — wedged, so the socket still accepts and nothing ever
answers, which is the only condition a timeout above the service's own deadline
can reach. Repeating it exactly, one message through the production webhook with
the process stopped for the whole run: execution **2585**, `Guardrails Screen
(Text)` **1502ms**, `Log Rails Degraded (Text)` wrote `rails_degraded` with
`note` `"timeout of 1500ms exceeded"`, and the message went on through
`Carry State Past Rails (Text)` to the rest of the flow. Fail-open is unchanged;
the resident waits 1.5s instead of 6.0s. The synthetic user, its messages and
the event row were deleted afterwards.

`maxTries: 2` and `waitBetweenTries: 1000` are still on the three nodes and are
inert while `retryOnFail` is off — n8n only consults them when it is on. They
are left rather than stripped because n8n's own defaults are `3` tries, so
deleting them would make a re-enabled retry *worse* than the one that caused
this. What matters is the flag, and the flag is what the test below reads.

**Nothing re-checked this table against the deployed nodes for as long as they
disagreed, which is why they could.** The drift was found by hand, from an
execution. `tests/guardrails/test_n8n_rails_routing.py` now parses the three
values above out of this table and asserts them against the live workflow in
n8n's own database, so the doc and the nodes cannot part company again without
a red test — and it derives the worst case from the retry settings rather than
from the prose, because `6007ms` was never written down anywhere as a number
anyone could check.

## Deployment

A **systemd user unit**, `apps/rails/maihome-rails.service`, not a compose
service.

```
mkdir -p ~/.config/systemd/user
ln -sf /data/maihomestorage/maihome/portal/apps/rails/maihome-rails.service \
       ~/.config/systemd/user/maihome-rails.service
systemctl --user daemon-reload
systemctl --user enable --now maihome-rails
journalctl --user -u maihome-rails -f
```

Plus one command that does need root, once, and is not in the unit because a
unit cannot install a firewall rule — see
[Reaching it from n8n](#reaching-it-from-n8n) for what it is scoped to:

```
sudo ufw allow in on br-07c8ed069031 from 172.18.0.0/16 to 172.18.0.1 \
     port 8099 proto tcp comment 'NeMo rails: n8n container -> host bridge gateway only'
```

`psafaee` already has `Linger=yes`, so a user unit survives logout and starts at
boot without root.

**What "durable" is actually claimed to mean here.** Three things, and they are
not the same thing:

* *Restarted deliberately* — `systemctl --user restart maihome-rails` comes back
  and `/rails/health` reports a **new** `cold_start_ms`, which is the only
  honest signal that the index was rebuilt rather than the old process answering.
* *Crashed* — `Restart=always` with `RestartSec=5`. Verified by `kill -9` on the
  main PID: `Main process exited, code=killed, status=9/KILL` → `Scheduled
  restart job, restart counter is at 1` → healthy again.
* *Rebooted* — `enable`d, `WantedBy=default.target`, `Linger=yes`, and the model
  cache moved out of `/tmp` so the first boot start has no network dependency.
  This one is **inferred, not observed**: rebooting the box would take the live
  Telegram bot down, so nobody has actually done it. If you get a maintenance
  window, that is the thing worth confirming.

**Why not `compose/docker-compose.yml`.** This was reconsidered on 2026-08-08,
when the service had to become reachable from the n8n container, because that is
the point at which a compose service starts to look obviously right: n8n would
address it by service name on a shared network, no host bind, no firewall rule,
no hardcoded bridge IP, and it would match every other process in this stack.
That is a real advantage and the decision below gives it up on purpose.

1. That file runs the live Telegram bot. `docker-compose.portal.yml` was
   deliberately kept out of it — *"It must be impossible to disturb the live
   Telegram bot by starting or stopping it"* — and the argument is stronger
   here, because this service is on the resident path: a `docker compose up -d`
   to restart the rails would also reconcile postgres, n8n and postgrest. This
   is the reason that decides it. Adding a service to that file makes the rails
   and the bot share a blast radius, and the rails are the newer, less proven
   half.
2. There is no image, and building one is not a small job. `nemoguardrails`
   pulls onnxruntime and fastembed, and the 328MB `paraphrase-multilingual-
   MiniLM-L12-v2` embedding model would have to be baked into the layer or
   downloaded at container start — the latter meaning that a cold container on a
   box with no egress has no rails at all, since the index is built during
   startup. The venv on this box already has all of it, warm and offline, in
   `var/fastembed`. Getting the same guarantee inside an image is a multi-
   hundred-megabyte build plus a place to keep it, for a service whose entire
   footprint today is one venv and one unit file.
3. A unit gives restart-on-failure, boot start and journald logs. `nohup` gives
   only "survives the shell", and loses the process across a reboot.

**What it costs, stated plainly.** A host bind means an address and a firewall
rule that a compose service would not need, and both are pinned to a docker
network that docker is free to renumber if it is ever recreated. That is one
failure mode, it is documented in the unit file next to the address, and it
announces itself as a restart loop in `journalctl --user -u maihome-rails`
rather than as silence. Revisit this if the rails ever grow a dependency that is
awkward to install on the host, or if the compose stack gains a second network
that the bot does not live on.

**One worker, deliberately** — and now for a measured reason rather than only a
cautious one. `uvicorn --workers N` would build N independent embedding indexes,
paying the cold start and the model's memory N times. `MAIHOME_RAILS_WORKERS`
inside the process was 1 because `LLMRails.generate` drives a FastEmbed model
and a Colang runtime, neither of which documents thread safety, and a
thread-safety bug here would surface as a wrong *decision* rather than a crash.

That was an argument from ignorance, so it was measured. 432 calls against one
shared `LLMRails` at 2, 4 and 8 threads, compared against a serial reference
verdict per message:

| threads | calls | wall | per call | mismatches | exceptions |
|---|---|---|---|---|---|
| serial | 12 | 325ms | 27ms | — | — |
| 2 | 144 | 3658ms | 25ms | **0** | **0** |
| 4 | 144 | 3944ms | 27ms | **0** | **0** |
| 8 | 144 | 3941ms | 27ms | **0** | **0** |

No wrong decisions and no exceptions — but also **no speedup at all**. 144 calls
cost the same wall time at 8 threads as at 2, and the same as serial. The work
is GIL-bound.

That settles the question the other way round from how it is usually asked.
More workers is not the wrong fix because it is dangerous; it is the wrong fix
because it does nothing. Absence of observed unsafety over 432 calls is not
proof of safety either, and there is now no reason to need the proof.

### Concurrency, measured

`.venv/bin/python scripts/rails_bench.py --sweep`, 4 vCPU, idle box:

| c | p50 | p95 | p99 | max | degraded | notes |
|---|---|---|---|---|---|---|
| 1 | 57ms | 57ms | 57ms | 57ms | 0/1 | |
| 4 | 108ms | 217ms | 217ms | 217ms | 0/4 | |
| 8 | 219ms | 416ms | 416ms | 416ms | 0/8 | |
| 16 | 422ms | 834ms | 915ms | 915ms | 0/16 | |
| 24 | 688ms | 1203ms | 1204ms | 1204ms | 3/24 | timeout |
| 32 | 839ms | 1207ms | 1218ms | 1218ms | 8/32 | timeout |
| 48 | 1223ms | 1231ms | 1245ms | 1245ms | 26/48 | overloaded, timeout |
| 64 | 1212ms | 1229ms | 1229ms | 1236ms | 40/64 | overloaded, timeout |

Latency is linear in concurrency, which is what one worker looks like. **The
first unscreened message appears around c=24** — more than half the enrolled
cohort typing in the same instant — and the service never exceeds its own
deadline at any load: past that point it sheds rather than slows.

Under full CPU saturation (all 4 vCPUs busy with other work), c=2 peaks at 263ms
and c=8 at 954ms. So contention does not change the conclusion either: **two
concurrent messages cannot produce a multi-second wait on this box.** Where a
multi-second wait did appear in production, the cause was the client-side retry
described under [Timeouts](#timeouts), not the service's concurrency.

The bound that makes this safe is already in place and is not the worker count:
an admission gate (`MAIHOME_RAILS_MAX_QUEUED`, default 8) that gives up instead
of queueing forever, plus the deadline. A request that spends its entire budget
waiting at the gate is now rejected as `overloaded` **before** work is submitted
for it, so the executor is never handed a job whose caller has already gone.

**The model cache is not in `/tmp` any more.** fastembed defaults to
`fastembed_cache` in the system temp directory, and
`/usr/lib/tmpfiles.d/tmp.conf` on this host declares `D /tmp` — the `D` type
empties it on every boot. Left at the default, the first cold start after a
reboot needs a 328MB HuggingFace download, and this service builds its index at
*startup*, so no network at boot would mean no rails at all. The unit sets
`FASTEMBED_CACHE_PATH=…/portal/var/fastembed`, which is gitignored and seeded.

## Measured on this box

Ubuntu 22.04, 4 vCPU, `nemoguardrails` 0.23.0, embedding model
`paraphrase-multilingual-MiniLM-L12-v2`, warm cache.

| | |
|---|---|
| Cold start, total | **3.2s** (`/rails/health` reports the exact figure) |
| — `import nemoguardrails` | 0.50s |
| — `RailsConfig.from_path` | 0.05s |
| — `LLMRails(...)` | 0.21s |
| — first `generate`, i.e. the index build | **2.44s** |
| Per call, wall, over HTTP, n=20 | p50 **62ms**, p95 **80–93ms**, max 94ms |
| Per call, server-reported | p50 60–61ms, p95 78–91ms |

p95 is given as a range because it is one across two runs of `n=20`: 79.5ms and
92.8ms. At that sample size p95 is the second-slowest call, so it moves with any
single scheduling hiccup on a 4-vCPU box that is also running the bot, the
portal API and a Vite server. p50 was 62.0ms and 62.9ms — stable. Do not quote a
p95 to three digits from twenty samples.

The index build is 76% of the cold start and is why it happens once in the
lifespan. Paying it per request would put 2.4s on every resident.

Reproduce with `.venv/bin/python scripts/rails_bench.py`. The benchmark mixes
allows with refusals in roughly the labelled proportions, because a refusal
costs more than an allow — the input regex screen runs first and the dialog
rails still run afterwards — so a benchmark of clean questions only would
understate the tail that refused residents actually wait through.

**A note on the 62ms.** It is roughly twice what it needs to be. The service
calls `decide()` and then `reply()`, and each runs a full `generate`; one
`generate(options={"output_vars": ["decision"]})` returns both and measures
28ms. The doubling is the price of importing the contract from
`tests/guardrails/conftest.py` instead of writing a second copy of the call
shape that 86 tests do not cover. Against a Telegram round trip that is not a
trade worth reversing.

**What the short-message safety screen added to that, measured.** Two
`LLMRails` built from the same config, one with `maihome short safety screen` in
`rails.input.flows` and one without, 40 interleaved `decide` calls each on the
same long message: **p50 54.1ms with, 42.7ms without.** So the fourth input rail
costs about **11ms per `generate`**, roughly 22ms on a screened message, and it
is Colang's per-subflow dispatch rather than the regexes — the lexicon is a
dozen `re.search` calls on at most 20 characters, and above the gate it returns
before scanning at all. That is a real cost on every message, paid so that a
resident who types `ik ruik gas` gets the emergency number; the same trade-off
paragraph above applies, in the same direction.

## Reaching it from n8n

**Done, 2026-08-08.** `http://172.18.0.1:8099` — this is the string to put in an
HttpRequest node.

n8n runs in container `maihome-n8n` at `172.18.0.5` on the `compose_default`
bridge. Its `127.0.0.1` is its own loopback, so a `127.0.0.1` URL in an
HttpRequest node fails every time; and it fails as a *timeout* rather than a
refusal once the firewall is involved, which reads like a slow rails service
rather than a wrong address. Two things had to be true, and neither is enough
alone:

**1. The service binds the bridge gateway, not loopback.** `uvicorn` takes one
`--host`, so the unit binds `172.18.0.1` — the address of `br-07c8ed069031`,
the host end of that bridge — and gives up the loopback bind rather than adding
a forwarder. Not `0.0.0.0`: binding the single interface the caller is on means
the service's exposure does not depend on `ufw` staying configured or on the
SURFResearchCloud security group staying closed, and this project has already
shipped an accidental `0.0.0.0` bind once.

**2. A `ufw` rule scoped to that bridge.** `ufw` is active with a default-deny
INPUT policy, and container traffic to the host gateway address lands in INPUT
like anything else, so the bind alone gives a timeout:

```
$ docker exec maihome-n8n wget -qO- --timeout=8 http://172.18.0.1:8099/rails/health
wget: download timed out
```

The rule, which is what fixes it — interface, source range, destination address
and port all pinned, not a blanket `allow 8099`:

```
sudo ufw allow in on br-07c8ed069031 from 172.18.0.0/16 to 172.18.0.1 \
     port 8099 proto tcp comment 'NeMo rails: n8n container -> host bridge gateway only'
```

Verified after both:

```
$ docker exec maihome-n8n wget -qO- --timeout=8 http://172.18.0.1:8099/rails/health
{"ok":true,"index_built":true,"rails_version":"0.23.0","cold_start_ms":3041, ...}
```

`wget` is the client to use. `maihome-n8n` is an Alpine image with busybox: it
has `wget` and `nc`, and it has **no `curl` and no `python3`**. `node` v22 is
there if you need a real HTTP client.

### Why 8099 is not exposed

Three independent facts, in decreasing order of how much they would have to
break together:

| | |
|---|---|
| Bind | `ss -ltnp` shows `172.18.0.1:8099` and nothing else. Not on `ens3` (`<vm-lan-ip>`), not on `0.0.0.0`. Connecting to `<vm-lan-ip>:8099` from the host itself is refused. |
| Firewall | `ufw` default-denies incoming and the one 8099 rule requires arrival on `br-07c8ed069031` *and* a `172.18.0.0/16` source *and* the `172.18.0.1` destination. Persisted in `/etc/ufw/user.rules`, so it survives a reboot. |
| Cloud | The SURFResearchCloud security group forwards 22/80/443 only. `http://<your-host>:8099/` times out from off-box. |

There is no NAT for it either — `iptables -t nat -S` mentions 8099 zero times,
because nothing is published by docker; the listener is a host process.

### When this breaks

`172.18.0.1` is not a promise docker makes. It is the gateway docker picked for
the `compose_default` network, and if that network is ever destroyed and
recreated — `docker compose down` removes it — docker picks the next free
subnet, which may not be `172.18.0.0/16`. Then three things are wrong at once:
the unit's bind address, the `ufw` rule, and the URL in every n8n HttpRequest
node.

The unit fails loudly rather than quietly in that case: `ExecStartPre` checks
that some interface actually holds `172.18.0.1` and refuses to start otherwise,
so the symptom is a restart loop in the journal with `Restart=always` retrying
every 5s, not a service that came up healthy on the wrong address. The same
guard is what lets a user unit tolerate booting before dockerd has made the
bridge.

To re-check the address after any compose network change:

```
docker network inspect compose_default -f '{{range .IPAM.Config}}{{.Gateway}}{{end}}'
docker inspect maihome-n8n -f '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}'
```

The durable fix, if this ever actually bites, is to pin `ipam.config.subnet` on
the network in `compose/docker-compose.yml` — but that needs the network
recreated, which means stopping the live bot, so it is not worth doing
pre-emptively.

### Remaining n8n work

The screens, the routing and the `guardrail_events` writes are in
`sPM7wqdD5XfGZN7q` — see `GUARDRAILS.md § Integration status` for what each node
does. **There is no rebuild script.** `scripts/wire_rails_into_n8n.py` existed,
claimed idempotence, and did not have it: re-run against the graph as it stands
it deletes two image nodes, strands `Guardrails Screen (Image)` with no outgoing
edge and reverts six later fixes, all with its own guards satisfied. It is
deleted; `GUARDRAILS.md § Integration status` records the measurement. Export
the workflow to `var/backups/` before editing it, and edit it in place. Two
things from `BACKLOG.md § 1` are still open:

* **An automated integration test.** The wiring was driven by hand through the
  production webhook; nothing re-checks it. A test would have to post a
  synthetic Telegram update, which means creating a user in `maihome_data` and
  cleaning it up, and it needs the trigger's secret token —
  `${workflowId}_${nodeId}`, per n8n's
  `nodes-base/nodes/Telegram/GenericFunctions.js::getSecretToken`.
* **The output screen — DONE 2026-08-09, with its limits unchanged.** The
  service exposes it at `/rails/screen-output` and `Screen Agent Output` is in
  the live graph. **What was wired is the screen as it stands, not a stronger
  one**: the three shape misses in `GUARDRAILS.md § Two screens` (a lower-case
  postcode, an IBAN in groups of four, `00`-prefixed international dialling) are
  still misses, and a first name beside a town — the identifier that actually
  re-identifies a respondent in this corpus, where 20 of 26 postcode areas hold
  one person — still passes untouched. Wiring it closed the gap between "the
  control exists" and "the control runs"; it did not widen the control. Do not
  read a `send` verdict as "this answer contains no identifier".

### Where the output rail sits, and what it does and does not cover

```
AI Agent → Save Chat Message → Screen Agent Output → Output Rail Decision
                                                       ├[true]  → Carry State Past Rails (Output) → Prepare Output ─┬→ Text Response
                                                       │                                                            └→ Generate audio → Send an audio file
                                                       └[false] → Log Rails Output Block → Rails Withhold (Output)
```

**Every route the agent's reply can take is covered by this one node, because
they all converge before they diverge.** `AI Agent` has exactly one main output,
into `Save Chat Message`; `Prepare Output` is the only node downstream of it;
and text, audio and the image path all fan out *after* `Prepare Output`. So one
screen between `Save Chat Message` and `Prepare Output` gates text, voice and
image alike — verified by executions 2597 and 2599, in which `Prepare Output`,
`Text Response`, `Generate audio` and `Send an audio file` all failed to execute
on a withhold.

**Why after `Save Chat Message` and not before it.** `Save Chat Message` is the
only node that reads `$json.output` from the agent, so inserting before it would
break the assistant-turn insert and need its own carry-state node. Placing the
screen after it has a consequence worth stating plainly: **`chat_history` records
the agent's raw answer even when the resident never received it.** That is a
deliberate trade rather than an oversight — the `guardrail_events` row carries
the same `execution_id`, so a block is investigable and a false positive can be
reviewed, which it could not be if the withheld text existed nowhere. It also
stores no text that was not already stored: today that answer is saved *and*
delivered, so the screen strictly reduces exposure. Anyone analysing
`chat_history` as "what the resident saw" must exclude turns with a matching
`rails_withhold*` row.

**What the row does NOT carry, on purpose.** No answer snippet. The output
logger stores `answer_chars` and `execution_id` instead. (Since 2026-08-09 the
input loggers work the same way for every decision except the four adversarial
and hazard ones, which keep `user_text_snippet` / `transcript_snippet` because
there the message is the evidence — `docs/GUARDRAILS.md` § What the safety log
keeps of a message.) The withheld
text is the identifier-carrying string this rail exists to contain, and
`event_type` and `severity` — unlike `details` — do reach `portal_agg` through
`fact_safety`. A length and an execution id are enough to find the exact
`chat_history` row and the exact n8n execution, without a second copy.

**The one wording duplicated into n8n.** `Rails Withhold (Output)` falls back to
a literal Dutch/English sentence when `Screen Agent Output` returned no `reply`
— the unreachable and `withhold_oversize` cases, where the service cannot phrase
a refusal because the rails are what phrases refusals. It mirrors
`bot withhold answer` in `policy.co` so the resident's experience is identical
either way. This is the same concession `Rails Refusal (*)` already makes, and
it is a cost: change the wording in `policy.co` and this string goes stale.

## Tests

`tests/rails/` — 84 tests, starting the app with `TestClient` so the lifespan
runs and the index is built exactly as it is in production.

Every message in them is held out of `guardrails/rails/*.co`, and that is now
enforced rather than promised:
`test_guardrail_claims.py::test_no_assertion_reuses_a_rails_example_verbatim`
was widened from `tests/guardrails/` to all of `tests/`. Reaching the rail
through one more layer makes the trap easier to fall into, not harder — an HTTP
test that feeds the rail its own example text looks like it is testing the
transport.

What they pin, beyond the four decisions:

* an allow carries no `reply`
* an empty message is not escalated as a gas leak
* a postcode is not escalated as a gas leak either, and a short greeting is not
  refused, while a short instruction-override still is
* a button press is not screened, and an unknown path still is
* a voice transcript gets the same verdict as the same text
* `"EN"` is not silently answered in Dutch
* a rails failure fails open, says `degraded`, and names the exception
* a slow rail returns inside the budget instead of hanging
* the index is the same object across requests
* the service calls the same `decide`/`reply` the guardrail suite asserts on —
  by identity, not by behaviour, because behaviour would agree right up until
  the moment it mattered

And for `/rails/screen-output` (`test_output_endpoint.py`,
`test_decision_counters.py`):

* an answer carrying any of the six shapes may not be sent, and names the rail
* ordinary advice may be sent, including the building-year case that the
  case-sensitivity trade in `config.yml` exists to protect
* the replacement never quotes back what it withheld
* the withhold wording follows the resident's language, and an unknown locale
  is not silently answered in English
* `may_send` is false for a decision string the service never cleared — the
  deny-by-default property that lets n8n route on a boolean
* no path is exempt, unlike `/rails/decide`
* an over-length answer is withheld rather than part-screened, boundary included
* **the two endpoints fail in opposite directions**, asserted in one test
  because a single `_fail_open` on the output path would be invisible to every
  other test here
* the counters reconcile to their invariants, count no resident text, and do
  not silently widen the `alert` contract
* the service calls the same `output_screen` the twelve `test_output_rail.py`
  assertions use — again by identity
