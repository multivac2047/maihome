"""HTTP front door for the NeMo Guardrails config, for n8n to consult.

  POST /rails/decide         {text, lang, path}   -> {decision, reply, ...}
  POST /rails/screen-output  {answer, lang, path} -> {decision, may_send, reply, ...}
  GET  /rails/health                              -> {ok, index_built, ...}

The two POST endpoints are mirror images and fail in opposite directions.
`/rails/decide` judges what a resident sent and fails OPEN; `/rails/screen-output`
judges what the bot is about to send back and fails CLOSED. That is not an
inconsistency, it is the whole design — the argument is in docs/RAILS_SERVICE.md
§ Failure, and the short version is that the input path has three independent
controls behind it (rate limit, OpenAI moderations, these rails) while the
output path has exactly one, this one.

Bound to 127.0.0.1. It holds no credentials and reaches no database, but it
does hold the refusal wording and it answers about resident messages, so it has
no business being reachable from anywhere the bot is not.

Deliberately NOT part of the portal API. That process is fail-closed by design
(it refuses to start without a published build, and asserts it cannot reach
`maihome_data`), and a dashboard that will not boot must never be able to take
the resident-facing bot down with it.
"""
from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from maihome_rails.service import (CONFIG_PATH, DEGRADED_STREAK_ALERT,
                                   MAX_ANSWER_CHARS, TIMEOUT_MS,
                                   RailsService, normalise_lang)

log = logging.getLogger("maihome_rails")

# Long enough for any real message and short enough that nothing pathological
# reaches the embedding model. The longest message a respondent has sent is far
# under this; the cap is about a malformed caller, not about a chatty resident.
MAX_TEXT_CHARS = 4000


class DecideRequest(BaseModel):
    text: str = Field(default="", description="The resident's message, or the voice transcript.")
    lang: str | None = Field(default=None, description="'nl' or 'en'; anything else is treated as Dutch.")
    path: str | None = Field(default=None, description="chat_history.meta->>'path': text, voice, callback.")


class DecideResponse(BaseModel):
    decision: str
    reply: str | None
    latency_ms: int
    degraded: bool
    note: str | None


class ScreenOutputRequest(BaseModel):
    answer: str = Field(default="", description="The agent's candidate reply, verbatim.")
    lang: str | None = Field(default=None, description="'nl' or 'en'; anything else is treated as Dutch.")
    path: str | None = Field(default=None, description="How the turn arrived: text, voice, image.")


class ScreenOutputResponse(BaseModel):
    # send | withhold | rewrite | withhold_degraded | withhold_oversize
    decision: str
    # The routing fact. n8n needs one boolean, not an enumeration it has to keep
    # in sync with policy.co — and a decision string added later arrives here as
    # False, so a new rail cannot deliver an unscreened answer by accident.
    may_send: bool
    # What to send INSTEAD, null exactly when `may_send`. Never a copy of the
    # offending answer: tests/guardrails/test_output_rail.py asserts the
    # replacement does not quote back what it blocked, which would defeat the
    # entire rail.
    reply: str | None
    # Which rail blocked, so a guardrail_events row is triageable.
    rail: str | None
    latency_ms: int
    # True when the rails did not reach a verdict. Unlike /rails/decide, the
    # accompanying decision is a REFUSAL: this endpoint fails closed.
    degraded: bool
    note: str | None


class HealthResponse(BaseModel):
    # False when the index never built OR when the rails have been failing open
    # for `DEGRADED_STREAK_ALERT` verdicts in a row. Both are "process up, rails
    # broken", which is the state this field exists to distinguish from
    # "process gone" (connection refused).
    ok: bool
    # The narrow fact, kept separate so `ok` changing meaning cannot hide it.
    index_built: bool
    rails_version: str
    cold_start_ms: int | None
    config_path: str
    timeout_ms: int
    # Stated in the health payload rather than only in the docs because the
    # answer changes what an operator should conclude from a silent bot.
    # TWO of them, because the two endpoints fail in opposite directions and an
    # operator who assumes one policy covers both will read the wrong symptom:
    # during a rails outage the bot keeps answering questions (input, open) and
    # stops delivering answers (output, closed). One field could only ever be
    # half true.
    on_failure: str
    output_on_failure: str
    error: str | None

    # Degradation counters. Failing open is only defensible if it is loud, and
    # a log line nobody reads is not loud. These make "how much traffic went
    # unscreened" answerable with one curl.
    #
    # Screened means the rails were actually consulted: bypassed callbacks and
    # empty messages are excluded, because 1268 of 1517 messages are button
    # presses and counting those would let an outage hide behind them.
    alert: bool
    screened_total: int
    degraded_total: int
    degraded_streak: int
    degraded_alert_after: int
    last_degraded_at: str | None
    last_degraded_note: str | None
    degraded_by_note: dict[str, int]

    # Decision mix. The counters above answer "are the rails up"; these answer
    # "what are the rails DOING", which for a deny-by-default screen is the more
    # important question and was unanswerable until 2026-08-09. A refusal rate
    # drifting from 2% to 30% looks, from every other signal on this page,
    # exactly like the rails working.
    #
    # COUNTS ONLY, NEVER TEXT, and this is a constraint on the endpoint rather
    # than a description of it. /rails/health is unauthenticated on the bridge
    # address; the moment a resident's message could accumulate here it becomes
    # a place special-category data is readable by anything that can reach the
    # port. The keys are decision strings from guardrails/rails/policy.co and
    # the values are integers. Nothing else may be added.
    #
    #   sum(decisions.values()) + degraded_total == screened_total
    #   sum(output_decisions.values())           == output_screened_total
    #
    # The first excludes degraded verdicts because a fail-open default is
    # reported as `allow`; the second does not need to, because a fail-closed
    # default is reported as `withhold_degraded` and can be counted honestly.
    decisions: dict[str, int]
    output_screened_total: int
    output_decisions: dict[str, int]
    max_answer_chars: int


service = RailsService()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Build the embedding index once, here, and never per request.

    Measured on this box: 3.2s cold, of which 2.4s is the first `generate`
    forcing the index. Doing it per request would put that on every resident.

    A build failure does NOT stop the process. That looks wrong for a safety
    component and is the same argument as the fail-open decision: a rails
    service that refuses to start is indistinguishable, from n8n's side, from
    one that is merely slow, and both end with the bot unscreened. Starting and
    reporting `ok: false` on /rails/health at least makes the outage visible.
    """
    try:
        await service.build()
    except Exception as exc:  # noqa: BLE001 — recorded and served, not swallowed
        service.build_error = f"{type(exc).__name__}: {exc}"
        log.error("rails failed to build: %s", service.build_error)
    yield
    service.shutdown()


app = FastAPI(title="MAI-Home Guardrails", lifespan=lifespan)


@app.post("/rails/decide", response_model=DecideResponse)
async def decide_endpoint(req: DecideRequest) -> DecideResponse:
    """Always 200, always within the budget.

    No error status is returned for a rails problem. n8n routes on `decision`;
    a 4xx or 5xx would put the bot on its error branch for something that is
    not the resident's fault, and `degraded` already carries the fact that the
    verdict is a default rather than a judgement.
    """
    text = req.text or ""
    truncated = len(text) > MAX_TEXT_CHARS
    v = await service.verdict(text[:MAX_TEXT_CHARS], normalise_lang(req.lang), req.path)
    note = v.note
    if truncated:
        note = f"{note + '; ' if note else ''}text truncated to {MAX_TEXT_CHARS} chars"
    return DecideResponse(decision=v.decision, reply=v.reply,
                          latency_ms=v.latency_ms, degraded=v.degraded, note=note)


@app.post("/rails/screen-output", response_model=ScreenOutputResponse)
async def screen_output_endpoint(req: ScreenOutputRequest) -> ScreenOutputResponse:
    """The last thing between the AI Agent and a resident. Always 200.

    Same contract style as `/rails/decide` — HTTP 200 whatever happens, a
    `degraded` flag, a decision string n8n switches on — and the opposite
    failure direction. n8n must therefore never treat a missing or unexpected
    response as permission: `may_send` is the field to route on, and it is
    False for every shape of answer this service did not explicitly clear.

    NO TRUNCATION HERE, unlike `/rails/decide`. That endpoint caps its input at
    MAX_TEXT_CHARS and screens the prefix, which is safe because the whole
    message still reaches the agent and the agent is not the thing being
    guarded. Doing the same to an answer would screen a prefix and DELIVER a
    whole, so an identifier past the cut would pass a screen that never saw it.
    An over-length answer is refused instead, in `service.py`.
    """
    v = await service.output_verdict(req.answer or "", normalise_lang(req.lang), req.path)
    return ScreenOutputResponse(decision=v.decision, may_send=v.may_send,
                                reply=v.reply, rail=v.rail,
                                latency_ms=v.latency_ms, degraded=v.degraded,
                                note=v.note)


@app.get("/rails/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """200 even when unhealthy, with `ok` carrying the answer.

    A monitor needs to distinguish "process gone" (connection refused) from
    "process up, rails broken" (this, with ok=false). Returning 503 collapses
    those two into one symptom.

    `ok` now covers both ways the rails can be broken. A built index used to be
    the whole test, which meant the one failure this service is most likely to
    have — up, answering, and failing open on every single message — reported
    itself as healthy. A run of `degraded_alert_after` fail-open verdicts in a
    row now flips it, and one screened verdict flips it back.
    """
    try:
        import nemoguardrails
        version = getattr(nemoguardrails, "__version__", "unknown")
    except Exception:  # noqa: BLE001
        version = "unimportable"

    last = service.last_degraded_at
    return HealthResponse(
        ok=service.index_built and not service.alert,
        index_built=service.index_built,
        rails_version=version,
        cold_start_ms=service.cold_start_ms,
        config_path=str(CONFIG_PATH),
        timeout_ms=TIMEOUT_MS,
        on_failure="fail_open",
        output_on_failure="fail_closed",
        error=service.build_error,
        alert=service.alert,
        screened_total=service.screened_total,
        degraded_total=service.degraded_total,
        degraded_streak=service.degraded_streak,
        degraded_alert_after=DEGRADED_STREAK_ALERT,
        last_degraded_at=(
            datetime.fromtimestamp(last, tz=timezone.utc).isoformat()
            if last is not None else None),
        last_degraded_note=service.last_degraded_note,
        degraded_by_note=dict(service.degraded_by_note),
        decisions=dict(service.decisions),
        output_screened_total=service.output_screened_total,
        output_decisions=dict(service.output_decisions),
        max_answer_chars=MAX_ANSWER_CHARS,
    )
