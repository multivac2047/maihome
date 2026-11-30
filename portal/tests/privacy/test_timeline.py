"""Disclosure properties of the participation timeline.

The timeline used to be a per-MONTH count. Asked for daily resolution, the
obvious implementation is a per-day count, and for this cohort that is not
publishable at any suppression setting:

  sign-ups land on 5 days across a 42-day window: 13, 1, 18, 6, 2 people

Two of those five cells sit under K_CELL. Withholding them does not help,
because the 37 remaining days would each publish an exact zero, and a zero at
daily resolution over a 40-person cohort says "nobody joined on this day" — 37
of those statements bracket every respondent's join date to a handful of days.
That is the same zero-omission oracle that re-identified six people earlier in
this project.

A running total whose steps are gated on the increment has neither failure.
These tests pin that. The attacker-shaped one is
test_a_single_person_never_moves_a_step_date: for EVERY day in the window it
adds one person and asserts the dates on which the published curve moves are
unchanged, so no step can mark an individual's join date.
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api"))

from maihome_api.panels import cumulative_series  # noqa: E402
from packages.privacy.thresholds import K_CELL, ROUNDING_BASE  # noqa: E402

# The real recruitment pattern in build 19.
OBSERVED = [
    (date(2026, 4, 20), 13),
    (date(2026, 4, 25), 1),
    (date(2026, 5, 7), 18),
    (date(2026, 5, 27), 6),
    (date(2026, 6, 1), 2),
]


def test_emits_one_point_per_calendar_day():
    pts = cumulative_series(OBSERVED)
    assert len(pts) == (OBSERVED[-1][0] - OBSERVED[0][0]).days + 1 == 43
    assert pts[0]["d"] == "2026-04-20"
    assert pts[-1]["d"] == "2026-06-01"


def test_series_is_monotone_non_decreasing():
    """A cumulative total cannot fall. The chart interpolates these points, and
    a decrease would render as participation going backwards."""
    pts = cumulative_series(OBSERVED)
    assert all(pts[i]["n"] <= pts[i + 1]["n"] for i in range(len(pts) - 1))


def test_every_published_value_is_rounded():
    for p in cumulative_series(OBSERVED):
        assert p["n"] % ROUNDING_BASE == 0


def step_dates(points: list[dict]) -> list[str]:
    """The days on which the published curve changes value."""
    return [p["d"] for i, p in enumerate(points)
            if i > 0 and p["n"] != points[i - 1]["n"]]


def test_a_single_person_never_moves_a_step_date():
    """THE disclosure property, stated exactly.

    The guarantee is NOT that one extra person leaves the series byte-identical.
    Deterministic rounding cannot promise that: if the true total sits next to a
    boundary, one person shifts the whole plateau by one rounding step. Adding a
    person on 22 April does exactly that here, taking the 7 May plateau from
    30 to 35.

    What IS guaranteed, and what matters, is that the DATES on which the curve
    moves are invariant. A step can only occur where at least k people
    accumulated, so no step marks an individual's join date, and a reader cannot
    locate anybody in time. The earlier version of this control rounded the
    total without gating the increment, and it failed this test: one person
    joining on 15 May put a visible step on 15 May.
    """
    base = step_dates(cumulative_series(OBSERVED))
    lo, hi = OBSERVED[0][0], OBSERVED[-1][0]
    day = lo
    while day <= hi:
        other = step_dates(cumulative_series(sorted(OBSERVED + [(day, 1)])))
        assert other == base, (
            f"adding one person on {day} moved a step date: {base} -> {other}")
        day += timedelta(days=1)


def test_no_step_ever_represents_fewer_than_k_people():
    """The mechanism behind the property above: every change in the published
    curve is backed by at least k real people."""
    lo, hi = OBSERVED[0][0], OBSERVED[-1][0]
    counts = dict(OBSERVED)
    pts = cumulative_series(OBSERVED)
    true_running, last_true, day, i = 0, 0, lo, 0
    while day <= hi:
        true_running += counts.get(day, 0)
        if i > 0 and pts[i]["n"] != pts[i - 1]["n"]:
            assert true_running - last_true >= K_CELL
            last_true = true_running
        day += timedelta(days=1)
        i += 1


def test_the_real_one_person_day_left_no_trace():
    """25 April is a real one-person day. It must publish the same value as the
    day before it."""
    pts = {p["d"]: p["n"] for p in cumulative_series(OBSERVED)}
    assert pts["2026-04-24"] == pts["2026-04-25"] == 15


def test_no_point_reveals_a_sub_k_population():
    """Every published point describes at least K_CELL people, or is zero."""
    for p in cumulative_series(OBSERVED):
        assert p["n"] == 0 or p["n"] >= K_CELL


def test_empty_input_is_not_a_crash():
    assert cumulative_series([]) == []


@given(
    start=st.dates(min_value=date(2020, 1, 1), max_value=date(2030, 1, 1)),
    counts=st.lists(st.integers(min_value=0, max_value=25), min_size=1, max_size=30),
)
@settings(max_examples=300, deadline=None)
def test_properties_hold_for_arbitrary_recruitment(start, counts):
    by_day = [(start + timedelta(days=i * 2), c) for i, c in enumerate(counts)]
    pts = cumulative_series(by_day)
    assert all(p["n"] % ROUNDING_BASE == 0 for p in pts)
    assert all(pts[i]["n"] <= pts[i + 1]["n"] for i in range(len(pts) - 1))
    # The final published value never overstates the cohort by more than the
    # rounding half-step, so the curve cannot invent participants.
    assert abs(pts[-1]["n"] - sum(counts)) <= ROUNDING_BASE


@given(day_offset=st.integers(min_value=1, max_value=40))
@settings(max_examples=100, deadline=None)
def test_adding_one_person_anywhere_moves_at_most_one_rounding_step(day_offset):
    """The magnitude counterpart to the step-date property. Step DATES are
    fully invariant; published LEVELS are not, but one person can never move
    them by more than a single rounding step, so the curve never reveals more
    than "the total was near a boundary"."""
    extra = OBSERVED[0][0] + timedelta(days=day_offset)
    if extra > OBSERVED[-1][0]:
        return
    base = cumulative_series(OBSERVED)
    other = cumulative_series(sorted(OBSERVED + [(extra, 1)]))
    for a, b in zip(base, other):
        assert a["d"] == b["d"]
        assert abs(a["n"] - b["n"]) <= ROUNDING_BASE
