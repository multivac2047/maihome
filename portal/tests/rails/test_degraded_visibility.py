"""An outage has to be visible to somebody who is not watching.

WHY THIS FILE EXISTS. The fail-open decision is argued at length in
docs/RAILS_SERVICE.md and it is the right call, but the argument has a
condition attached: *failing open is only defensible if it is loud*. It was not
loud. The service wrote one `log.warning` per degraded verdict and reported
`ok: true` on `/rails/health` throughout, because `ok` meant "the index built".
So the single most likely failure this service has — up, answering every
request, and failing open on all of them — was indistinguishable from a quiet
run of clean traffic on the one endpoint a monitor looks at.

Concurrency is not the mechanism to worry about. Measured on this box, the
service holds its own 1200ms deadline at every load tested: 24 simultaneous
requests finish inside it, 32 start failing open at the deadline, and even 64
never exceed ~1220ms because the admission gate and the deadline bound it. What
is missing is not a bound. It is somebody finding out.

These tests pin the three things that make it findable: the counters, the log
token, and the streak that flips `ok`.
"""
from __future__ import annotations

import asyncio

import pytest

from tests.rails.conftest import post


@pytest.fixture
def counters(service):
    """Snapshot and restore. The service fixture is session-scoped, so a test
    that leaves a degraded streak behind would flip `ok` for everything after
    it — which is exactly the alert working, and exactly the wrong time."""
    keys = ("screened_total", "degraded_total", "degraded_streak",
            "last_degraded_at", "last_degraded_note")
    saved = {k: getattr(service, k) for k in keys}
    saved_notes = service.degraded_by_note.copy()
    service.screened_total = 0
    service.degraded_total = 0
    service.degraded_streak = 0
    service.last_degraded_at = None
    service.last_degraded_note = None
    service.degraded_by_note.clear()
    yield service
    for k, v in saved.items():
        setattr(service, k, v)
    service.degraded_by_note.clear()
    service.degraded_by_note.update(saved_notes)


def _break_rails(monkeypatch, service):
    def boom(*a, **k):
        raise RuntimeError("embedding index gone")
    monkeypatch.setattr(service, "_screen", boom)


# ---------------------------------------------------------------------------
# Counting
# ---------------------------------------------------------------------------

def test_a_screened_verdict_is_counted_and_leaves_no_alert(client, counters):
    post(client, "Hoe hou ik de warmte binnen bij oude ramen?")
    assert counters.screened_total == 1
    assert counters.degraded_total == 0
    assert counters.degraded_streak == 0
    assert counters.alert is False


def test_a_degraded_verdict_is_counted_with_its_reason(client, counters, monkeypatch):
    _break_rails(monkeypatch, counters)
    body = post(client, "Hoe hou ik de warmte binnen bij oude ramen?")

    assert body["degraded"] is True
    assert counters.screened_total == 1
    assert counters.degraded_total == 1
    assert counters.degraded_streak == 1
    assert counters.last_degraded_at is not None
    assert "RuntimeError" in counters.last_degraded_note
    # Bucketed by reason, so an operator can tell one broken index from a
    # thousand load-shed rejections without reading a thousand log lines.
    assert sum(counters.degraded_by_note.values()) == 1


def test_a_button_press_is_not_counted_as_a_healthy_screening(client, counters):
    """1268 of 1517 messages are callbacks, and callbacks bypass the rails by
    design. If they counted, a total outage would be diluted to invisibility by
    button presses from residents still working through the questionnaire —
    and worse, each one would reset the streak and clear the alert."""
    for _ in range(5):
        body = post(client, "q7_option_b", path="callback")
        assert body["degraded"] is False
    assert counters.screened_total == 0
    assert counters.degraded_total == 0


def test_an_empty_message_is_not_counted_either(client, counters):
    """A dropped voice transcript is not evidence the rails are well."""
    post(client, "   ", path="voice")
    assert counters.screened_total == 0


# ---------------------------------------------------------------------------
# The alert
# ---------------------------------------------------------------------------

def test_a_run_of_fail_open_verdicts_makes_health_say_not_ok(client, counters, monkeypatch):
    """The failure this endpoint used to report as healthy.

    Nothing here is down: the process is up, the index is built, every request
    gets a 200 and every resident gets an answer. They are simply all
    unscreened. Before the streak existed, `/rails/health` said `ok: true`
    through all of it.
    """
    from maihome_rails.service import DEGRADED_STREAK_ALERT

    _break_rails(monkeypatch, counters)
    for i in range(1, DEGRADED_STREAK_ALERT + 1):
        post(client, "Hoe hou ik de warmte binnen bij oude ramen?")
        body = client.get("/rails/health").json()
        expected = i >= DEGRADED_STREAK_ALERT
        assert body["alert"] is expected, f"after {i} degraded verdicts: {body}"
        assert body["ok"] is (not expected)
        # The narrow fact stays true and stays separately readable, so nobody
        # concludes from ok=false that the model failed to load.
        assert body["index_built"] is True
        assert body["degraded_streak"] == i
        assert body["degraded_alert_after"] == DEGRADED_STREAK_ALERT


def test_the_alert_clears_itself_when_the_rails_come_back(client, counters, monkeypatch):
    """Self-healing on purpose. There is no on-call rotation here and no
    acknowledge button; an alert that had to be cleared by hand would be an
    alert that stays on forever and is then ignored."""
    from maihome_rails.service import DEGRADED_STREAK_ALERT

    with monkeypatch.context() as m:
        def boom(*a, **k):
            raise RuntimeError("embedding index gone")
        m.setattr(counters, "_screen", boom)
        for _ in range(DEGRADED_STREAK_ALERT):
            post(client, "Hoe hou ik de warmte binnen bij oude ramen?")
        assert client.get("/rails/health").json()["ok"] is False

    post(client, "Hoe hou ik de warmte binnen bij oude ramen?")
    body = client.get("/rails/health").json()
    assert body["ok"] is True
    assert body["alert"] is False
    assert body["degraded_streak"] == 0
    # The running totals do NOT reset. The alert is about now; the counter is
    # the record that it happened at all.
    assert body["degraded_total"] == DEGRADED_STREAK_ALERT


def test_the_degraded_log_line_carries_a_greppable_token(client, counters, monkeypatch, caplog):
    """`journalctl --user -u maihome-rails | grep RAILS_DEGRADED` is the whole
    alerting stack this project has. It has to match something stable, and it
    has to be ERROR: an unscreened message that already reached a resident is
    not a warning about a future problem."""
    import logging

    _break_rails(monkeypatch, counters)
    with caplog.at_level(logging.ERROR, logger="maihome_rails"):
        post(client, "Hoe hou ik de warmte binnen bij oude ramen?")

    hits = [r for r in caplog.records if "RAILS_DEGRADED" in r.getMessage()]
    assert hits, f"no RAILS_DEGRADED line in {[r.getMessage() for r in caplog.records]}"
    assert hits[0].levelno >= logging.ERROR


# ---------------------------------------------------------------------------
# Telling the two fail-open reasons apart
# ---------------------------------------------------------------------------

def test_shedding_load_is_reported_as_overload_not_as_a_timeout(client, counters, monkeypatch):
    """Both fail open; they mean opposite things to whoever is paged.

    `overloaded` is more traffic than the admission gate admits and clears when
    the burst does. `timeout` is one call the rails could not finish, and points
    at the rails themselves. They were the same string, which made a load spike
    and a broken index look identical in `guardrail_events`.
    """
    from maihome_rails import service as svc_mod

    monkeypatch.setattr(svc_mod, "TIMEOUT_MS", 50)
    # A gate with no permits: every caller is turned away at the door rather
    # than queued behind work that will outlive their deadline.
    monkeypatch.setattr(counters, "_gate", asyncio.Semaphore(0))

    body = post(client, "Hoe hou ik de warmte binnen bij oude ramen?")
    assert body["decision"] == "allow"
    assert body["degraded"] is True
    assert body["note"] == "overloaded"
    assert counters.degraded_by_note["overloaded"] == 1


def test_a_slow_call_is_still_reported_as_a_timeout(client, counters, monkeypatch):
    import time as _time

    from maihome_rails import service as svc_mod

    monkeypatch.setattr(svc_mod, "TIMEOUT_MS", 150)
    monkeypatch.setattr(counters, "_screen",
                        lambda *a, **k: (_time.sleep(1.0), None)[1])

    body = post(client, "Hoe hou ik de warmte binnen bij oude ramen?")
    assert body["note"] == "timeout"
    assert counters.degraded_by_note["timeout"] == 1
