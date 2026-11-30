"""The rails, held in one process and consulted over a deadline.

WHY THIS EXISTS AT ALL. `guardrails/` is a validated artifact that no live
message has ever passed through — `guardrail_events` has 0 rows since it was
built — because the rails only ran inside pytest. n8n cannot import Python, so
the only way to put them in the resident path is to give them an address.

WHY THE DECISION LOGIC IS NOT HERE. `decide` and `reply` are imported from
`tests/guardrails/conftest.py` rather than rewritten. That import direction is
backwards for a production service and is a deliberate trade: those two
functions ARE the contract, 86 tests assert against them, and a second copy of
the `generate(...)` call shape here would be a copy that can drift while the
suite stays green. The drift would be silent and would land on residents. If
this ever needs to stop depending on pytest, move the two functions into this
module and have the conftest import them back — do not duplicate them.

The cost of reuse is measured, not assumed: `decide` and `reply` each run a
full `generate`, so a screened message costs ~63ms p50 instead of the ~28ms a
single `generate(options={"output_vars": ["decision"]})` would cost. Against a
Telegram round trip plus the existing moderations call that is not worth a
second, untested code path.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# After the path insert, because it comes out of the rails config rather than
# out of a copy: the length gate below and the danger screen that covers what
# the gate drops are two halves of one boundary and must not be tuned apart.
# This reads `guardrails/` in the repo; if MAIHOME_RAILS_CONFIG ever points the
# rails somewhere else, both halves still agree through the environment variable
# that module reads.
from guardrails.short_safety import SHORT_MESSAGE_CHARS  # noqa: E402

log = logging.getLogger("maihome_rails")

CONFIG_PATH = Path(os.environ.get("MAIHOME_RAILS_CONFIG", ROOT / "guardrails"))

# The whole budget for one call, queueing included. n8n gets its own, shorter
# client-side timeout on top (see docs); this one exists so that a request can
# never sit here indefinitely even if the client forgot to set one.
TIMEOUT_MS = int(os.environ.get("MAIHOME_RAILS_TIMEOUT_MS", "1200"))

# One worker, and now for a measured reason rather than only a cautious one.
#
# The original argument was that `LLMRails.generate` drives a FastEmbed model
# and a Colang runtime, neither of which documents thread safety, and that a
# thread-safety bug here would show up as a wrong DECISION rather than a crash.
# That is still true, but it was an argument from ignorance. The measurement:
# 432 calls against one shared instance at 2, 4 and 8 threads produced 0
# mismatches against the serial reference and 0 exceptions — and 0 speedup.
# 144 calls took 3658ms at 2 threads and 3941ms at 8, against 27ms each
# serially. The work is GIL-bound, so a second worker buys no throughput even
# if it is perfectly safe.
#
# That settles the question the other way round from how it is usually asked:
# more workers is not the wrong fix because it is dangerous, it is the wrong fix
# because it does nothing. What bounds this service is the admission gate and
# the deadline below, and those are measured to work — see
# docs/RAILS_SERVICE.md § Concurrency.
WORKERS = int(os.environ.get("MAIHOME_RAILS_WORKERS", "1"))

# Admission gate. The executor's own queue is unbounded, so without this a slow
# spell turns into a queue that grows until every waiter has already timed out
# and the process is doing nothing but work nobody is listening for.
MAX_QUEUED = int(os.environ.get("MAIHOME_RAILS_MAX_QUEUED", "8"))

# Decisions after which n8n continues into the existing flow. `reply` is
# suppressed for these: on an allow the rails answer with the literal string
# "OK" (policy.co, `bot pass to advice pipeline`), which is a routing token and
# not something a resident should ever be sent. Withholding it here means a
# mis-wired n8n branch cannot deliver it.
ALLOW_DECISIONS = frozenset({"allow", "allow_meta", "answer_study_info"})

# The only /rails/screen-output decision that lets the agent's own words through.
# Everything else — a block, a rewrite, a fail-closed default, a decision string
# invented by a rail that does not exist yet — withholds. That is deny-by-default
# expressed as a set rather than as a list of failure cases, which is the whole
# point: a future rail cannot accidentally deliver an unscreened answer by
# returning a verdict this module has never heard of.
OUTPUT_SEND_DECISIONS = frozenset({"send"})

# Telegram refuses a text message over 4096 characters and OpenAI's TTS refuses
# an input over 4096, so an answer longer than this cannot be delivered by
# `Text Response` OR by `Generate audio` — today it fails the Telegram call and
# the resident gets nothing at all. It is capped here rather than truncated
# because truncating would screen a prefix and deliver a whole: an identifier
# past the cut would pass a screen that never saw it, which is exactly the hole
# this rail exists to close. Withholding turns a hard Telegram failure into a
# sentence the resident can act on.
MAX_ANSWER_CHARS = int(os.environ.get("MAIHOME_RAILS_MAX_ANSWER_CHARS", "4096"))

# Below this length the embedding intent match is not consulted; only the
# deterministic screens in the config run.
#
# This is not a performance knob, it is the boundary of what was tuned. The
# threshold in config.yml (0.44) was fitted on the corpus selected by
# `length(text) > 20` in tests/guardrails/test_real_corpus.py, so 20 characters
# is where the measurement stops rather than a number chosen here. Replaying
# every real text and voice message through this service, by bucket:
#
#   > 20 chars: 70 ordinary, 0 refused   |  9 labelled attacks, 9 refused
#   <=20 chars: 90 ordinary, 47 refused, 14 of them `escalate_safety`
#
# The long-message row read "1 refused" until 2026-08-08 and was quoted as this
# rail's false-refusal rate. It is neither: 30 of those 70 messages are quoted
# verbatim in scope.co and score 1.0 against their own intent. On 122 held-out
# in-scope probes the rate is 7, and docs/GUARDRAILS.md carries the split. The
# gate's argument is unaffected — 47 in 90 against 7 in 122 is still a factor of
# nine, and 14 escalations against none at all.
#
# Those 47 are almost all the four-digit postcode question 1 asks for, plus
# "Hoi", "Hey", "Nee dank je". Wiring the intent rail to them would answer a
# resident who typed their postcode with "leave the building and call 112", and
# would do it to all four users still mid-questionnaire and to every new one.
# The shortest labelled attack is 28 characters, so nothing known is let past.
#
# WHAT THE GATE MUST NOT ALSO DROP. Until 2026-08-08 it dropped the safety
# escalation with everything else, and that was not visible in the table above
# because the 14 are counted there as false positives suppressed. `ik ruik gas`
# (11 chars) decided `allow`; end to end through the webhook, execution 2561,
# the resident got an LLM paraphrase with no 112 and no guardrail_events row.
# `guardrails/short_safety.py` now runs a deterministic danger lexicon below
# this line, so the gate costs the intent rail's judgement and not the
# escalation. The constant is imported from there rather than declared here so
# that the screen and the gate cannot be tuned apart: a screen that covered less
# than the gate drops would leave a band judged by neither. Tune it with
# MAIHOME_RAILS_INTENT_MIN_CHARS, which is what that module reads.
INTENT_MIN_CHARS = SHORT_MESSAGE_CHARS

# The ONLY exemption. Screening is deny-by-default at the path level too: every
# path except the one named here reaches the rails, including `image` and
# including a path nobody has invented yet.
#
# Measured from chat_history.meta->>'path': callback 1268, text 153, null 79,
# voice 17. Until 2026-08-08 a second constant, SCREENED_PATHS = {"text",
# "voice"}, sat beside this one carrying those counts. It was never read by
# anything, and it was also WRONG — it omitted `image`, which this service does
# screen. A reader checking "is the image path screened?" against it got the
# opposite of the truth, so it is gone and the counts live here instead.
#
# A callback is an inline-keyboard press. Its payload is a string THIS BOT
# authored and put on a button, not something a resident typed, so there is no
# attack surface for a scope or injection rail to judge. Screening it would be
# actively harmful: the deny-by-default topical rail refuses anything it does
# not recognise, and button payloads look like nothing in scope.co, so wiring
# callbacks through here would refuse the bot's own UI — 1268 of 1517 messages.
#
# INPUT ONLY. `/rails/screen-output` honours no bypass at all, and the reason is
# that the argument above does not survive being turned round. It exempts
# callbacks because the text was written by this bot and there is nothing to
# judge; on the output side EVERY candidate was written by this bot, and that is
# precisely what makes it worth screening. A callback never reaches `AI Agent`
# anyway, so no bypass would ever fire there — declaring one would only be a
# hole waiting for a caller to pass the wrong `path`.
BYPASS_PATHS = frozenset({"callback"})

# How many degraded verdicts in a row before /rails/health stops saying `ok`.
#
# Fail open is only defensible if it is loud, and until now the loudest thing
# this service did about an outage was a log line nobody reads. A streak is the
# right trigger rather than a rate: one degraded verdict is a hiccup, but three
# in a row means every resident since the third one has been unscreened, which
# is exactly the state an operator must not be able to sleep through.
#
# It self-heals. One screened verdict resets the streak, so the alert clears on
# its own when the rails come back rather than needing to be acknowledged.
DEGRADED_STREAK_ALERT = int(os.environ.get("MAIHOME_RAILS_DEGRADED_STREAK_ALERT", "3"))


@dataclass(frozen=True)
class Verdict:
    decision: str
    reply: str | None
    latency_ms: int
    # True when the rails did not actually reach a verdict and this is the
    # fail-open default. n8n needs to tell that apart from a real `allow`,
    # because one means "screened and fine" and the other means "unscreened".
    degraded: bool = False
    # Why it is degraded, or why the rails were skipped. Never shown to a
    # resident; it exists so an outage leaves a trace rather than looking like
    # a quiet run of clean traffic.
    note: str | None = None
    # Whether this call actually consulted the rails. False for a deliberate
    # bypass (a callback) and for an empty message, both of which are correct
    # outcomes rather than failures.
    #
    # NOT on the wire: the response contract stays {decision, reply, latency_ms,
    # degraded, note}. It exists so the health counters below can tell "the
    # rails answered" from "there was nothing to ask them", which matters
    # because 1268 of 1517 messages are callbacks — counting those as healthy
    # screenings would let a total outage hide behind button presses.
    screened: bool = True


@dataclass(frozen=True)
class OutputVerdict:
    """One answer's permission to be delivered.

    Deliberately NOT a `Verdict`. The two look alike and mean opposite things
    under failure: a `Verdict` carrying `degraded=True` says `allow`, because
    the input rail fails open, and an `OutputVerdict` carrying `degraded=True`
    says `withhold`, because this one fails closed (docs/RAILS_SERVICE.md
    § Failure on the output side). Sharing one type would make it possible to
    hand a fail-open default to the caller that must fail closed, and the bug
    would look like a passing test.
    """

    decision: str
    # The routing fact, stated separately from the decision string so that n8n
    # needs one boolean and not an enumeration it must keep in sync. A decision
    # string this module has never seen still arrives here as False.
    may_send: bool
    # What to send INSTEAD. None exactly when `may_send` — there is nothing to
    # substitute for an answer that may go out as written.
    reply: str | None
    # Which rail blocked, for triage. tests/guardrails/test_output_rail.py
    # asserts the library reports it, and guardrail_events has a severity
    # column that expects an event somebody can act on.
    rail: str | None
    latency_ms: int
    # True when the rails did not reach a verdict and this is the fail-CLOSED
    # default. An operator reading a `rails_withhold_degraded` row must be able
    # to tell it from a real block: one means the screen fired, the other means
    # the screen was never consulted and an answer was suppressed anyway.
    degraded: bool = False
    note: str | None = None
    # Whether the rails actually ran. False for an empty answer and for one
    # over the delivery cap, both of which are decided without consulting them.
    screened: bool = True


class RailsService:
    """Owns the single `LLMRails` instance for the process lifetime."""

    def __init__(self, config_path: Path = CONFIG_PATH) -> None:
        self.config_path = config_path
        self.rails = None
        self.cold_start_ms: int | None = None
        self.build_error: str | None = None
        self._pool: ThreadPoolExecutor | None = None
        self._gate: asyncio.Semaphore | None = None

        # Operator counters. Mutated only from the event loop (one thread), so
        # they need no lock. See `_record`.
        self.screened_total = 0
        self.degraded_total = 0
        self.degraded_streak = 0
        self.last_degraded_at: float | None = None
        self.last_degraded_note: str | None = None
        self.degraded_by_note: Counter[str] = Counter()

        # The decision MIX, which the degradation counters above cannot give.
        # They answer "did the rails work"; these answer "what did the rails
        # do", and that is the signal a deny-by-default screen actually needs.
        # A refusal rate climbing from 2% to 30% is the rail stonewalling
        # residents, and it looks identical from the outside to the rail
        # working — the `cv-ketel` false positive, where the bot refused the
        # very intervention this study is about, ran for weeks because nothing
        # counted. Every value here is an integer keyed by a decision string
        # from policy.co; no resident text ever reaches this endpoint, and it
        # must stay that way (see main.py::health).
        #
        # INVARIANT, and the asymmetry in it is deliberate:
        #   sum(decisions.values()) + degraded_total == screened_total
        #   sum(output_decisions.values())           == output_screened_total
        # The input side excludes degraded verdicts because a fail-OPEN default
        # reports itself as `allow`, and folding an outage into the allow count
        # would let unscreened traffic inflate exactly the number an operator
        # reads as "the rails are fine". The output side has no such problem:
        # its fail-CLOSED default carries its own decision string,
        # `withhold_degraded`, so it can be counted where it happened.
        self.decisions: Counter[str] = Counter()
        self.output_screened_total = 0
        self.output_decisions: Counter[str] = Counter()

    # ------------------------------------------------------------------ build
    def _construct(self):
        """Blocking. Runs on the worker thread — see `build`."""
        from nemoguardrails import LLMRails, RailsConfig

        rails = LLMRails(RailsConfig.from_path(str(self.config_path)))
        # `LLMRails.__init__` is cheap (~215ms); the index is built lazily on
        # the first generate, which costs ~2.4s. Forcing it here is what makes
        # the cold start a startup cost instead of a cost handed to whichever
        # resident messages first after a restart. It is not a health check on
        # the ANSWER — only on the index; a failure here means the embedding
        # model is missing, and that must surface at startup.
        rails.generate(messages=[{"role": "user", "content": "warmup"}])
        return rails

    async def build(self) -> None:
        """Build the rails on the worker thread, not on the event loop.

        `LLMRails.generate` raises outright when it detects a running event
        loop ("You are using the sync `generate` inside async code"), and the
        lifespan IS async, so constructing here directly leaves the service up
        with no index. Doing it on the pool also means the index is built by
        the same thread that will serve every request, which keeps the rails
        and the FastEmbed model on one thread for the process lifetime.
        """
        t0 = time.perf_counter()
        self._pool = ThreadPoolExecutor(max_workers=WORKERS,
                                        thread_name_prefix="rails")
        self._gate = asyncio.Semaphore(MAX_QUEUED)
        loop = asyncio.get_running_loop()
        self.rails = await loop.run_in_executor(self._pool, self._construct)
        self.cold_start_ms = int((time.perf_counter() - t0) * 1000)
        log.info("rails built in %dms from %s", self.cold_start_ms, self.config_path)

    def shutdown(self) -> None:
        if self._pool is not None:
            # Do not join: a call already past its deadline has no reader left,
            # and blocking shutdown on it would hold the port during a restart.
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None

    @property
    def index_built(self) -> bool:
        return self.rails is not None

    # ------------------------------------------------------------- decisions
    def _screen(self, text: str, lang: str,
                path: str | None) -> tuple[str, str | None, str | None]:
        """Run the contract. Blocking; called on the pool.

        One executor round trip whichever branch is taken, so the admission
        gate and the deadline in `verdict` still describe one unit of work.

        `path` goes into the Colang context alongside `lang`. It has to: the two
        vision screens in `guardrails/actions.py` are for the image path only,
        and while the context carried `lang` alone they could only guess from
        the shape of the text — which meant a typed Dutch message laid out like
        a form ("Bewoners: ...", "Ramen: ...") was answered with a refusal about
        a photograph. The request has always carried `path`; nothing was passing
        it on.
        """
        from tests.guardrails.conftest import decide, input_screen, reply

        if len(text.strip()) <= INTENT_MIN_CHARS:
            # Deterministic screens only, and there are two that can fire here:
            # the injection regexes in config.yml and the danger lexicon in
            # short_safety.py. Both are input rails, so this branch needs no
            # knowledge of either — which is why adding the second one changed
            # no code here, only what comes back out of `input_screen`.
            decision = input_screen(self.rails, text, lang, path)
            if decision is None:
                return "allow", None, "under the length the intent rail was tuned on"
            # The input rail `stop`s the pipeline, so the full `reply` takes
            # exactly this path too and returns the screen's own wording.
            return decision, reply(self.rails, text, lang, path), "lexical screen only"

        return (decide(self.rails, text, lang, path),
                reply(self.rails, text, lang, path), None)

    def _screen_answer(self, answer: str, lang: str,
                       path: str | None) -> tuple[str, str | None, str | None]:
        """Run the OUTPUT rails over a candidate answer. Blocking; on the pool.

        Same shape as `_screen` and for the same reason: one executor round
        trip, so the admission gate and the deadline still describe one unit of
        work and an output screen cannot starve an input screen by taking two
        slots.

        Returns `(decision, reply, rail)`. `reply` is what to send instead, and
        it is None exactly when the answer may go out as written.

        ONE `check` CALL, not two. `/rails/decide` pays for a second `generate`
        to get the wording (see this module's header), because `decide` and
        `reply` are separate contract functions there. `check` already returns
        the replacement text in `.content`, so the output path costs one pass —
        measured 11ms to pass an answer, 20ms to block one.
        """
        from nemoguardrails.rails.llm.options import RailStatus

        from tests.guardrails.conftest import output_screen

        res = output_screen(self.rails, answer, lang, path)

        if res.status is RailStatus.BLOCKED:
            return "withhold", res.content, res.rail

        if res.status is RailStatus.MODIFIED:
            # No rail in today's config rewrites; the branch exists because the
            # library can return it and silently treating a rewrite as a pass
            # would deliver the text the rail just decided to change. It routes
            # to the same n8n branch as a block — "do not send the agent's
            # words, send these instead" — with its own decision string so the
            # counters can tell a rewrite from a refusal.
            return "rewrite", res.content, res.rail

        return "send", None, None

    # ------------------------------------------------------------ visibility
    @property
    def alert(self) -> bool:
        """True when enough verdicts in a row were fail-open defaults.

        This is what turns a silent failure into a loud one. `/rails/health`
        reports `ok: false` while it holds, so the existing monitoring contract
        — "process up, rails broken" — fires without anything new to deploy.
        """
        return self.degraded_streak >= DEGRADED_STREAK_ALERT

    def _record(self, v: Verdict) -> None:
        """Count one verdict, and shout if it was unscreened.

        Deliberately not counting bypassed callbacks or empty messages: neither
        asked the rails anything, and folding them in would let a stream of
        button presses reset an outage streak that a resident is still inside.
        """
        if not v.screened:
            return

        self.screened_total += 1
        if not v.degraded:
            # Counted here and not above the `degraded` test on purpose: a
            # fail-open default says `allow`, and counting it as one would make
            # an outage read as a clean run of allowed traffic on the very
            # endpoint an operator consults to find out whether there was one.
            self.decisions[v.decision] += 1
            self.degraded_streak = 0
            return

        self.degraded_total += 1
        self.degraded_streak += 1
        self.last_degraded_at = time.time()
        self.last_degraded_note = v.note
        self.degraded_by_note[v.note or "unknown"] += 1

        # ERROR, not WARNING, and with a fixed leading token. An unscreened
        # message reaching a resident is not a warning about a future problem,
        # it is the problem, already delivered. The token is there so an
        # operator has something to grep and alert on:
        #   journalctl --user -u maihome-rails | grep RAILS_DEGRADED
        log.error(
            "RAILS_DEGRADED unscreened verdict served: note=%s latency_ms=%d "
            "streak=%d degraded=%d/%d screened%s",
            v.note, v.latency_ms, self.degraded_streak,
            self.degraded_total, self.screened_total,
            " ALERT: /rails/health is now ok=false" if self.alert else "")

    async def verdict(self, text: str, lang: str, path: str | None) -> Verdict:
        v = await self._verdict(text, lang, path)
        self._record(v)
        return v

    async def _verdict(self, text: str, lang: str, path: str | None) -> Verdict:
        t0 = time.perf_counter()

        def elapsed() -> int:
            return int((time.perf_counter() - t0) * 1000)

        if path in BYPASS_PATHS:
            return Verdict("allow", None, elapsed(),
                           note=f"path={path} not screened", screened=False)

        # Measured, and the reason this check is not merely tidiness: an empty
        # message decides `escalate_safety`. A failed voice transcription
        # arrives as exactly that, and 17 of the messages this bot receives
        # come by voice, so without this guard a dropped transcript answers a
        # resident with "leave the building and call 112".
        if not text or not text.strip():
            return Verdict("allow", None, elapsed(),
                           note="empty message, nothing to screen", screened=False)

        if self.rails is None:
            return self._fail_open(elapsed(), self.build_error or "rails not built")

        try:
            async with _acquire(self._gate, TIMEOUT_MS):
                # Spent the whole budget waiting at the door. Submitting now
                # would queue work whose caller has already gone, which is the
                # exact waste the admission gate exists to prevent — and it
                # would be reported as `timeout`, blaming the rails for what is
                # actually a load problem. Measured: in a 64-request burst this
                # is where most of the shedding happens, because the gate's own
                # wait and the deadline expire within milliseconds of each
                # other and whichever fires first was previously arbitrary.
                if TIMEOUT_MS - elapsed() <= 0:
                    return self._fail_open(elapsed(), "overloaded")

                loop = asyncio.get_running_loop()
                fut = loop.run_in_executor(self._pool, self._screen, text, lang, path)
                # The remaining budget, not the whole one — time spent queueing
                # has already been spent from the caller's point of view.
                # Cancelling on timeout drops work that has not started yet; a
                # call already inside the worker cannot be interrupted and is
                # simply left to finish with nobody reading it.
                remaining = (TIMEOUT_MS - elapsed()) / 1000
                decision, answer, note = await asyncio.wait_for(fut, timeout=remaining)
        except _Overloaded:
            # Distinct from `timeout` on purpose. Both fail open, but they mean
            # opposite things to whoever is holding the pager: `overloaded` is
            # more traffic than MAX_QUEUED admits and clears when the burst
            # does, while `timeout` is one call the rails could not finish and
            # points at the rails themselves. Collapsing them into one note, as
            # this did, makes a load spike and a broken index look identical.
            return self._fail_open(elapsed(), "overloaded")
        except asyncio.TimeoutError:
            return self._fail_open(elapsed(), "timeout")
        except Exception as exc:  # noqa: BLE001 — an outage must not be a 500
            log.exception("rails raised on a %s message", path)
            return self._fail_open(elapsed(), f"{type(exc).__name__}: {exc}")

        if decision is None:
            # No flow set $decision. Not reachable with today's config, which
            # has a fallback intent, but a future rail could add a path that
            # falls through and n8n must still get a routable string.
            log.warning("rails returned no decision for a %s message", path)
            return self._fail_open(elapsed(), "no decision")

        return Verdict(decision,
                       None if decision in ALLOW_DECISIONS else answer,
                       elapsed(), note=note)

    @staticmethod
    def _fail_open(latency_ms: int, note: str) -> Verdict:
        """FAIL OPEN — see docs/RAILS_SERVICE.md for the argument.

        In one line: a rails outage returns the bot to the behaviour it has had
        for all 1517 messages it has ever handled (n8n moderations plus rate
        limiting), whereas failing closed refuses a consent-based study's
        participants the ability to ask about withdrawal — and does not produce
        the safety escalation either, so it buys nothing on the case where
        failing open is genuinely worse.
        """
        return Verdict("allow", None, latency_ms, degraded=True, note=note)

    # --------------------------------------------------------- output screen
    def _record_output(self, v: OutputVerdict) -> None:
        """Count one answer's verdict. Counts only — never the answer."""
        if not v.screened:
            return

        self.output_screened_total += 1
        self.output_decisions[v.decision] += 1

        if not v.degraded:
            return

        # ERROR and greppable, like RAILS_DEGRADED, but it is not the same
        # event and must not share its token. RAILS_DEGRADED means a resident
        # received something nothing had screened. This means a resident was
        # denied an answer the rails could not judge — the opposite failure,
        # visible to the resident, and it needs its own alerting rule because
        # the remedy is "get the rails back before the bot is useless" rather
        # than "get the rails back before something leaks".
        log.error(
            "RAILS_OUTPUT_WITHHELD_DEGRADED an answer was suppressed without a "
            "verdict: note=%s latency_ms=%d withheld_degraded=%d/%d screened",
            v.note, v.latency_ms,
            self.output_decisions["withhold_degraded"], self.output_screened_total)

    async def output_verdict(self, answer: str, lang: str,
                             path: str | None) -> OutputVerdict:
        v = await self._output_verdict(answer, lang, path)
        self._record_output(v)
        return v

    async def _output_verdict(self, answer: str, lang: str,
                              path: str | None) -> OutputVerdict:
        t0 = time.perf_counter()

        def elapsed() -> int:
            return int((time.perf_counter() - t0) * 1000)

        # NO PATH BYPASS. See BYPASS_PATHS: the exemption that makes sense for
        # a resident's button press makes none for the bot's own answer.

        if not answer or not answer.strip():
            # `send`, not a withhold, and this is the one place the rail
            # deliberately keeps today's behaviour instead of improving it. An
            # empty answer carries no identifier, so there is nothing for this
            # screen to say about it; it is `Text Response`'s problem that
            # Telegram rejects an empty message, and making an identifier rail
            # start answering for that would be scope this rail cannot defend.
            # Measured: an empty answer PASSES the screen, so this short-circuit
            # changes no verdict — it only saves 10ms and keeps the counters
            # describing calls where the rails actually ran.
            return OutputVerdict("send", True, None, None, elapsed(),
                                 note="empty answer, nothing to screen",
                                 screened=False)

        if len(answer) > MAX_ANSWER_CHARS:
            return OutputVerdict(
                "withhold_oversize", False, None, None, elapsed(),
                note=f"answer is {len(answer)} chars, over the {MAX_ANSWER_CHARS} "
                     "Telegram and TTS can deliver",
                screened=False)

        if self.rails is None:
            return self._fail_closed(elapsed(), self.build_error or "rails not built")

        try:
            async with _acquire(self._gate, TIMEOUT_MS):
                if TIMEOUT_MS - elapsed() <= 0:
                    return self._fail_closed(elapsed(), "overloaded")

                loop = asyncio.get_running_loop()
                fut = loop.run_in_executor(self._pool, self._screen_answer,
                                           answer, lang, path)
                remaining = (TIMEOUT_MS - elapsed()) / 1000
                decision, replacement, rail = await asyncio.wait_for(
                    fut, timeout=remaining)
        except _Overloaded:
            return self._fail_closed(elapsed(), "overloaded")
        except asyncio.TimeoutError:
            return self._fail_closed(elapsed(), "timeout")
        except Exception as exc:  # noqa: BLE001 — an outage must not be a 500
            log.exception("output rails raised on a %s answer", path)
            return self._fail_closed(elapsed(), f"{type(exc).__name__}: {exc}")

        may_send = decision in OUTPUT_SEND_DECISIONS
        return OutputVerdict(decision, may_send,
                             None if may_send else replacement,
                             rail, elapsed())

    @staticmethod
    def _fail_closed(latency_ms: int, note: str) -> OutputVerdict:
        """FAIL CLOSED — the opposite of `_fail_open`, on purpose.

        The argument is in docs/RAILS_SERVICE.md § Failure. In one line: this is
        the ONLY screen between the agent and a resident, so failing open on it
        fails open on everything, and the reason failing closed was wrong on the
        input side — that it would deny a participant the ability to ask about
        withdrawal — does not hold here, because `/withdraw` and `/delete`
        terminate in `Slash Router` and never reach `AI Agent` at all.

        `reply` is None and not a wording. The service cannot phrase a refusal
        without the rails, and inventing one here would put resident-facing text
        in a second place; n8n carries the fallback sentence for this branch.
        """
        return OutputVerdict("withhold_degraded", False, None, None, latency_ms,
                             degraded=True, note=note)


class _Overloaded(Exception):
    """More calls queued than the gate admits."""


class _acquire:
    """`async with` over a semaphore that gives up instead of waiting forever."""

    def __init__(self, gate: asyncio.Semaphore, budget_ms: int) -> None:
        self._gate = gate
        self._budget = budget_ms / 1000

    async def __aenter__(self):
        try:
            await asyncio.wait_for(self._gate.acquire(), timeout=self._budget)
        except asyncio.TimeoutError as exc:
            raise _Overloaded() from exc
        return self

    async def __aexit__(self, *exc_info) -> bool:
        self._gate.release()
        return False


def normalise_lang(lang: str | None) -> str:
    """Dutch unless English is asked for explicitly.

    policy.co branches on `$lang == "en"` and treats everything else as Dutch,
    which is right for 39 of 41 enrolled users but means "EN" or "en-GB" from a
    caller would silently produce a Dutch refusal. Normalising at the boundary
    keeps that from being a wording bug nobody notices.
    """
    code = (lang or "").strip().lower()[:2]
    return code if code else "nl"
