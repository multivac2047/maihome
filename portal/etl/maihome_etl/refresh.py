"""Incremental refresh: sequenced, efficient, and fail-safe.

The requirement was that portal data update after each participant interaction.
Three things are in tension there, and this module resolves all three.

EFFICIENCY — a watermark, not a poll.
`chat_history.id` is monotonic, so one cheap `max(id)` tells us whether
anything happened. When it has not moved the refresh costs a single scalar
query and returns `no_change`. Only a moved watermark triggers a rebuild.

SEQUENCE — one at a time, in order.
A Postgres advisory lock serialises refreshes across processes. Two concurrent
rebuilds could otherwise interleave and promote a build derived from a cohort
that never existed at any instant.

PRIVACY — staging is continuous, publication is gated.
Republishing after every interaction is a differencing oracle: consecutive
cubes at n and n+1 isolate the individual who arrived between them. So staging
advances freely, and the LIVE cube only moves once the cohort has changed by
MIN_NET_COHORT_DELTA (3, set by the controller) — with controlled rounding
compensating for that being below k. Until the gate opens the portal keeps
serving the last published cube, which is current-as-of-last-safe-publication
rather than stale.

FALLBACK — the last good cube always wins.
A failed refresh never takes the portal down and never serves a partial build.
Failures increment a counter, open a circuit breaker with exponential backoff,
and leave the live build exactly where it was. Consent withdrawal is the one
case that must NOT wait for the gate: it bypasses to a forced republish,
because continuing to publish a withdrawn respondent's data is unlawful in a
way that a stale figure is not (PRIV-24).
"""

from __future__ import annotations

import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import psycopg

from maihome_etl.build import extract, transform
from maihome_etl.load import load, prune_builds

from packages.privacy.thresholds import MIN_NET_COHORT_DELTA

# Serialises refreshes across processes. Arbitrary but fixed.
ADVISORY_LOCK_KEY = 0x4D41_4948          # 'MAIH'

BACKOFF_BASE_SECONDS = 30
BACKOFF_MAX_SECONDS = 3600


class Outcome:
    NO_CHANGE = "no_change"
    STAGED = "staged"
    PUBLISHED = "published"
    GATE_HELD = "gate_held"
    FAILED = "failed"
    BREAKER_OPEN = "breaker_open"


@dataclass
class RefreshReport:
    outcome: str
    cohort_n: int | None = None
    cohort_delta: int | None = None
    build_id: int | None = None
    detail: str = ""
    duration_ms: int = 0


def _state(cur) -> dict:
    cur.execute("""SELECT last_chat_id, staged_build_id, published_build_id,
                          published_cohort_n, consecutive_failures, breaker_open_until
                     FROM portal_agg.refresh_state WHERE id = true""")
    r = cur.fetchone()
    return dict(zip(("last_chat_id", "staged_build_id", "published_build_id",
                     "published_cohort_n", "consecutive_failures",
                     "breaker_open_until"), r))


def _log(cur, trigger: str, rep: RefreshReport, source_rows: int | None = None) -> None:
    cur.execute(
        """INSERT INTO portal_agg.refresh_log
             (trigger, outcome, source_rows, cohort_n, cohort_delta, duration_ms, detail)
           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (trigger, rep.outcome, source_rows, rep.cohort_n, rep.cohort_delta,
         rep.duration_ms, rep.detail[:2000]))


def _backoff(failures: int) -> timedelta:
    return timedelta(seconds=min(BACKOFF_BASE_SECONDS * (2 ** max(0, failures - 1)),
                                 BACKOFF_MAX_SECONDS))


def refresh(src_dsn: dict, dst_dsn: dict, *, trigger: str = "watermark",
            source_mode: str = "real", force_publish: bool = False) -> RefreshReport:
    """One refresh cycle. Safe to call as often as you like."""
    t0 = time.monotonic()
    dst = psycopg.connect(**dst_dsn)
    dst.autocommit = False
    try:
        with dst.cursor() as cur:
            # Non-blocking: if another refresh holds the lock, this cycle is a
            # no-op rather than a queue. Refreshes are idempotent, so skipping
            # one loses nothing.
            cur.execute("SELECT pg_try_advisory_lock(%s)", (ADVISORY_LOCK_KEY,))
            if not cur.fetchone()[0]:
                return RefreshReport(Outcome.NO_CHANGE, detail="another refresh holds the lock")

            st = _state(cur)

            # --- circuit breaker -------------------------------------------
            if st["breaker_open_until"] and st["breaker_open_until"] > datetime.now(timezone.utc):
                rep = RefreshReport(
                    Outcome.BREAKER_OPEN,
                    detail=f"breaker open until {st['breaker_open_until']:%H:%M:%S}; "
                           f"serving last published build {st['published_build_id']}")
                _log(cur, trigger, rep)
                dst.commit()
                return rep

            try:
                src = psycopg.connect(**src_dsn)
            except Exception as exc:
                return _fail(dst, cur, trigger, st, f"source unreachable: {exc}", t0)

            try:
                with src:
                    # --- watermark: the cheap early exit --------------------
                    with src.cursor() as scur:
                        scur.execute("SELECT coalesce(max(id),0) FROM chat_history")
                        watermark = scur.fetchone()[0]
                        scur.execute("SELECT count(*) FROM users WHERE consent = true")
                        live_cohort = scur.fetchone()[0]

                    unchanged = (watermark == st["last_chat_id"]
                                 and live_cohort == st["published_cohort_n"])
                    if unchanged and not force_publish:
                        rep = RefreshReport(Outcome.NO_CHANGE, cohort_n=live_cohort,
                                            detail=f"watermark unchanged at {watermark}")
                        _log(cur, trigger, rep)
                        dst.commit()
                        return rep

                    # --- rebuild -------------------------------------------
                    raw = extract(src)
                    result = transform(raw)

                build_id = load(dst, result, source_mode)
                cohort_n = len(result.respondents)
                delta = abs(cohort_n - (st["published_cohort_n"] or 0))

                # --- publication gate ----------------------------------------
                first_ever = st["published_build_id"] is None
                shrank = cohort_n < (st["published_cohort_n"] or 0)
                gate_open = (first_ever or force_publish or shrank
                             or delta >= MIN_NET_COHORT_DELTA)

                with dst.cursor() as c2:
                    c2.execute(
                        """UPDATE portal_agg.refresh_state
                              SET last_chat_id=%s, staged_build_id=%s,
                                  last_attempt_at=now(), last_success_at=now(),
                                  consecutive_failures=0, breaker_open_until=NULL,
                                  last_error=NULL
                            WHERE id=true""", (watermark, build_id))

                    if gate_open:
                        # Exactly one live build at a time — enforced by the
                        # build_one_live unique index, asserted here too.
                        c2.execute("UPDATE portal_agg.build SET is_live=false WHERE is_live")
                        c2.execute("UPDATE portal_agg.build SET is_live=true WHERE id=%s",
                                   (build_id,))
                        c2.execute(
                            """UPDATE portal_agg.refresh_state
                                  SET published_build_id=%s, published_cohort_n=%s
                                WHERE id=true""", (build_id, cohort_n))
                        outcome = Outcome.PUBLISHED
                        why = ("first build" if first_ever else
                               "forced" if force_publish else
                               "cohort shrank (withdrawal)" if shrank else
                               f"cohort delta {delta} >= {MIN_NET_COHORT_DELTA}")
                    else:
                        outcome = Outcome.GATE_HELD
                        why = (f"cohort delta {delta} < {MIN_NET_COHORT_DELTA}; "
                               f"staged build {build_id} held, "
                               f"serving {st['published_build_id']}")

                rep = RefreshReport(outcome, cohort_n=cohort_n, cohort_delta=delta,
                                    build_id=build_id, detail=why,
                                    duration_ms=int((time.monotonic() - t0) * 1000))
                _log(cur, trigger, rep, result.source_rows)
                prune_builds(dst)
                dst.commit()
                return rep

            except Exception as exc:
                return _fail(dst, cur, trigger, st,
                             f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-800:]}", t0)
    finally:
        try:
            with dst.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", (ADVISORY_LOCK_KEY,))
            dst.commit()
        except Exception:
            pass
        dst.close()


def _fail(dst, cur, trigger, st, detail, t0) -> RefreshReport:
    """A failed refresh must never take the portal down. The live build stays
    exactly where it was; only the retry schedule moves."""
    dst.rollback()
    failures = (st["consecutive_failures"] or 0) + 1
    until = datetime.now(timezone.utc) + _backoff(failures)
    with dst.cursor() as c2:
        c2.execute(
            """UPDATE portal_agg.refresh_state
                  SET last_attempt_at=now(), consecutive_failures=%s,
                      breaker_open_until=%s, last_error=%s
                WHERE id=true""", (failures, until, detail[:2000]))
        rep = RefreshReport(Outcome.FAILED, detail=detail,
                            duration_ms=int((time.monotonic() - t0) * 1000))
        _log(c2, trigger, rep)
    dst.commit()
    return rep
