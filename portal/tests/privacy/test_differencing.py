"""Cross-version differencing tests.

MIN_NET_COHORT_DELTA is 3, below K_CELL, by controller decision. These tests
are the evidence that the compensating control actually compensates: they
simulate a cohort growing by exactly the permitted minimum, publish both cubes
through the real pipeline, and then attack the pair.
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from packages.privacy.rounding import (  # noqa: E402
    differencing_exposure, guard_against_differencing, round_count,
    round_line, rounding_interval,
)
from packages.privacy.suppress import Cell, CellState, Line, suppress_line  # noqa: E402
from packages.privacy.thresholds import (  # noqa: E402
    K_CELL, MIN_NET_COHORT_DELTA, MIN_NET_COHORT_DELTA_FLOOR, ROUNDING_BASE,
    assert_safe,
)


def publish(counts, total=None):
    """The real pipeline: suppress, then round."""
    line = Line("t", [Cell(str(i), c, total or sum(counts))
                      for i, c in enumerate(counts)], total)
    return round_line(suppress_line(line))


def as_map(line: Line) -> dict[str, int | None]:
    return {c.key: (c.numerator if c.state is CellState.PUBLISHED else None)
            for c in line.cells}


# --------------------------------------------------------------- the setting
def test_controller_choice_is_recorded_and_above_the_hard_floor():
    assert MIN_NET_COHORT_DELTA == 3
    assert MIN_NET_COHORT_DELTA >= MIN_NET_COHORT_DELTA_FLOOR


def test_config_is_accepted_only_because_rounding_compensates():
    assert_safe()                       # passes as configured
    import packages.privacy.thresholds as t
    old = t.ROUNDING_BASE
    try:
        t.ROUNDING_BASE = 1             # remove the compensating control
        with pytest.raises(RuntimeError, match="ROUNDING_BASE"):
            t.assert_safe()
    finally:
        t.ROUNDING_BASE = old


def test_delta_of_one_is_refused_outright():
    import packages.privacy.thresholds as t
    old = t.MIN_NET_COHORT_DELTA
    try:
        t.MIN_NET_COHORT_DELTA = 1
        with pytest.raises(RuntimeError, match="hard floor"):
            t.assert_safe()
    finally:
        t.MIN_NET_COHORT_DELTA = old


# ------------------------------------------------------------------ rounding
def test_zero_is_never_rounded_up():
    """Rounding 0 to 5 would invent respondents who do not exist."""
    assert round_count(0) == 0


@pytest.mark.parametrize("n,expected", [(1, 5), (2, 5), (3, 5), (7, 5), (8, 10),
                                        (12, 10), (13, 15), (40, 40)])
def test_rounds_to_the_grid(n, expected):
    assert round_count(n) == expected


@given(st.integers(min_value=0, max_value=500))
@settings(max_examples=300)
def test_published_value_always_lands_on_the_grid(n):
    r = round_count(n)
    assert r == 0 or r % ROUNDING_BASE == 0
    lo, hi = rounding_interval(r)
    assert lo <= n <= hi or n == 0


def test_rounding_does_not_resurrect_suppressed_cells():
    """A 3 is withheld, not published as 5."""
    line = publish([3, 20, 17], total=40)
    assert line.cells[0].numerator is None


# --------------------------------------------- the attack this is defending
def test_three_new_respondents_cannot_be_isolated():
    """The exact scenario the controller's choice permits: cohort 40 -> 43,
    the minimum publishable step. Attack the two published cubes."""
    before = [12, 11, 9, 8]                      # n = 40
    after = [13, 12, 10, 8]                      # n = 43, the 3 arrivals spread
    v1, v2 = publish(before, 40), publish(after, 43)
    exposure = differencing_exposure(as_map(v1), as_map(v2))
    for key, delta in exposure.items():
        assert delta >= ROUNDING_BASE, (
            f"cell {key} moved by {delta}, which attributes change to a group "
            f"smaller than {ROUNDING_BASE}")


def test_three_arrivals_concentrated_in_one_cell():
    """The worst case: all three land in the same category."""
    v1, v2 = publish([12, 11, 9, 8], 40), publish([15, 11, 9, 8], 43)
    for key, delta in differencing_exposure(as_map(v1), as_map(v2)).items():
        assert delta >= ROUNDING_BASE


@given(
    base=st.lists(st.integers(min_value=5, max_value=30), min_size=3, max_size=6),
    arrivals=st.lists(st.integers(min_value=0, max_value=3), min_size=3, max_size=6),
)
@settings(max_examples=600, deadline=None)
def test_no_apparent_delta_ever_reveals_a_sub_threshold_group(base, arrivals):
    """Property form: for any starting distribution and any spread of up to
    MIN_NET_COHORT_DELTA arrivals, every observable change is at least a full
    rounding step."""
    arrivals = arrivals[:len(base)] + [0] * max(0, len(base) - len(arrivals))
    after = [b + a for b, a in zip(base, arrivals)]
    if sum(arrivals) > MIN_NET_COHORT_DELTA:
        return
    v1, v2 = publish(base, sum(base)), publish(after, sum(after))
    for delta in differencing_exposure(as_map(v1), as_map(v2)).values():
        assert delta >= ROUNDING_BASE


def test_repeated_publication_cannot_be_averaged_away():
    """Rounding is deterministic, so observing the same cube many times yields
    the same answer — unlike independent noise, which averages out. This is the
    property that makes rounding the right tool and DP the wrong one here."""
    counts = [12, 11, 9, 8]
    seen = {tuple(as_map(publish(counts, 40)).items()) for _ in range(50)}
    assert len(seen) == 1


# ---------------------------------------------------------------- the guard
def test_cell_emerging_from_suppression_is_held_one_version():
    """A cell that was withheld and now qualifies reveals, by appearing, that it
    crossed the threshold between builds."""
    line = suppress_line(Line("t", [Cell("a", 6, 40), Cell("b", 20, 40)], None))
    guarded = guard_against_differencing(line, prev_published={"a": None, "b": 20})
    assert guarded.cells[0].numerator is None, "emerging cell published immediately"


def test_unchanged_cells_keep_publishing():
    """The guard must not withhold everything forever — a stable cell stays
    visible, or the portal stops being useful."""
    line = suppress_line(Line("t", [Cell("a", 15, 40), Cell("b", 20, 40)], None))
    guarded = guard_against_differencing(round_line(line),
                                         prev_published={"a": 15, "b": 20})
    assert [c.numerator for c in guarded.cells] == [15, 20]


def test_brand_new_cell_is_allowed():
    """A key absent from the previous cube entirely (a new category, not a
    previously-suppressed one) has nothing to difference against."""
    line = suppress_line(Line("t", [Cell("new", 15, 40)], None))
    guarded = guard_against_differencing(round_line(line), prev_published={})
    assert guarded.cells[0].numerator == 15
