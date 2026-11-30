"""Disclosure-control property tests — a required CI gate (spec §5).

The interesting tests here are adversarial: rather than checking that
suppression ran, they generate arbitrary tables, suppress them, and then try to
recover the hidden values by arithmetic. If the back-solver ever succeeds the
suppression is decorative and the test fails.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from packages.privacy.geography import OTHER, region_partition  # noqa: E402
from packages.privacy.suppress import (  # noqa: E402
    Cell, CellState, Line, Reason, back_solvable, suppress_line,
)
from packages.privacy.thresholds import (  # noqa: E402
    COHORT_FLOOR, K_CELL, K_HEALTH, MAX_FILTER_DEPTH, ZERO_DISCLOSURE_FLOOR,
    assert_safe,
)
from packages.privacy.wilson import interval_width, wilson_interval  # noqa: E402


def mkline(counts, total=None, health=False):
    return Line(
        name="t",
        cells=[Cell(key=str(i), numerator=c, denominator=total or sum(counts),
                    touches_health=health)
               for i, c in enumerate(counts)],
        total=total,
    )


# ---------------------------------------------------------------- thresholds
def test_thresholds_are_safe():
    assert_safe()


def test_thresholds_cannot_be_silently_weakened(monkeypatch):
    import packages.privacy.thresholds as t
    monkeypatch.setattr(t, "K_CELL", 2)
    with pytest.raises(RuntimeError, match="below the published-table minimum"):
        t.assert_safe()


def test_depth_limit_reflects_measured_uniqueness():
    """34 of 40 respondents are unique on three attributes. Depth 2 is the
    maximum this data bears, not a preference."""
    assert MAX_FILTER_DEPTH == 2


# ------------------------------------------------------------ PRIV-01 / -05
def test_no_published_cell_below_k():
    line = suppress_line(mkline([1, 2, 4, 7, 30]))
    for c in line.cells:
        assert c.numerator is None or c.numerator == 0 or c.numerator >= K_CELL


def test_suppressed_numerator_is_destroyed_not_flagged():
    """The value must be gone, so a serialiser that forgets to check `state`
    still cannot leak it."""
    line = suppress_line(mkline([2, 20, 18]))
    for c in line.cells:
        if c.suppressed:
            assert c.numerator is None


def test_zero_is_indistinguishable_from_sub_k_at_small_denominators():
    """The oracle a critic loop demonstrated: a zero published as a zero says
    "nobody HERE chose this", and intersecting that across cohorts identifies
    the absent people by elimination. Six answer options collapsed to a single
    respondent each while every numerator on the wire was correctly None.

    Below ZERO_DISCLOSURE_FLOOR, zero must be withdrawn with the SAME state and
    the SAME reason as a sub-k cell — a differing `reason` would rebuild the
    oracle out of metadata."""
    line = suppress_line(mkline([0, 3, 20, 20]))
    zero, small = line.cells[0], line.cells[1]
    assert zero.numerator is None and small.numerator is None
    assert zero.state is small.state, "zero is distinguishable from sub-k by state"
    assert zero.reason is small.reason, "zero is distinguishable from sub-k by reason"


def test_zero_is_published_once_the_denominator_describes_a_population():
    """Above the floor an exact zero is a statement about a population rather
    than about which individuals are missing, and is safe to publish."""
    big = Line("t", [Cell("a", 0, ZERO_DISCLOSURE_FLOOR),
                     Cell("b", 500, ZERO_DISCLOSURE_FLOOR)], None)
    line = suppress_line(big)
    assert line.cells[0].state is CellState.STRUCTURAL_ZERO
    assert line.cells[0].numerator == 0


def test_complement_rule_38_of_40():
    """PRIV-05. 38 passes k, but the residual 2 does not — publishing 38 of 40
    publishes the 2 as surely as naming them."""
    line = suppress_line(mkline([38, 2], total=40))
    assert all(c.suppressed for c in line.cells), \
        "38-of-40 leaked: the complement rule did not fire"


# ------------------------------------------------------------------ PRIV-04
def test_single_suppressed_cell_with_total_is_never_emitted():
    line = suppress_line(mkline([3, 20, 17], total=40))
    assert sum(1 for c in line.cells if c.suppressed) != 1


@given(
    counts=st.lists(st.integers(min_value=0, max_value=60), min_size=2, max_size=8),
    with_total=st.booleans(),
)
@settings(max_examples=800, deadline=None)
def test_suppressed_cells_are_never_back_solvable(counts, with_total):
    """The adversarial property. Generate any table, suppress it, then attempt
    recovery from what survived plus the margin."""
    total = sum(counts) if with_total else None
    line = suppress_line(mkline(counts, total=total))
    assert not back_solvable(line, K_CELL), (
        f"recovered a suppressed value from counts={counts} total={total}")


@given(counts=st.lists(st.integers(min_value=0, max_value=60), min_size=2, max_size=8))
@settings(max_examples=400, deadline=None)
def test_suppression_is_idempotent(counts):
    once = suppress_line(mkline(counts, total=sum(counts)))
    twice = suppress_line(Line("t", once.cells, once.total))
    assert [c.state for c in once.cells] == [c.state for c in twice.cells]


@given(counts=st.lists(st.integers(min_value=1, max_value=60), min_size=2, max_size=8))
@settings(max_examples=400, deadline=None)
def test_suppression_terminates_and_never_publishes_more_than_input(counts):
    line = suppress_line(mkline(counts, total=sum(counts)))
    assert len(line.cells) == len(counts)
    for orig, c in zip(counts, line.cells):
        assert c.numerator in (None, orig, 0) or c.numerator == orig


# ------------------------------------------------------------------- health
def test_health_cells_use_the_higher_floor():
    """PRIV-02. Art. 9 special-category data carries double the floor."""
    line = suppress_line(mkline([7, 30], total=37, health=True), k=K_HEALTH)
    assert line.cells[0].suppressed, "n=7 published under the Art.9 floor of 10"


def test_health_floor_is_stricter_than_general():
    assert K_HEALTH > K_CELL


# --------------------------------------------------------------- cascade cap
def test_mostly_suppressed_line_is_withdrawn_whole():
    """A row of hatching looks broken and teaches nothing."""
    line = suppress_line(mkline([1, 1, 1, 1, 30]))
    assert all(c.state is CellState.LINE_UNPUBLISHABLE for c in line.cells)


# --------------------------------------------------------- PRIV-10 (PRIV-GEO)
def test_geo_unfiltered_emits_the_measured_partition():
    p = region_partition({"BE-2": 11, "BE-3": 13, "NL-6": 8,
                          "BE-1": 1, "NL-1": 2, "NL-5": 2}, cohort_n=37)
    assert p.emitted
    assert p.regions == {"BE-2": 11, "BE-3": 13, "NL-6": 8, OTHER: 5}


def test_geo_suppresses_when_remainder_would_identify():
    """country=BE: regions 11 and 13 both clear k, but the leftover is 1."""
    p = region_partition({"BE-2": 11, "BE-3": 13, "BE-1": 1}, cohort_n=25)
    assert p.suppressed and p.reason == "remainder_below_k"


def test_geo_suppresses_with_too_few_regions():
    p = region_partition({"NL-6": 8, "NL-1": 2, "NL-5": 2}, cohort_n=12)
    assert p.suppressed


def test_geo_suppresses_below_cohort_floor():
    p = region_partition({"A": 20, "B": 20}, cohort_n=COHORT_FLOOR - 1)
    assert p.suppressed and p.reason == "cohort_below_floor"


@given(
    counts=st.dictionaries(
        st.text(alphabet="ABCDE", min_size=1, max_size=2),
        st.integers(min_value=0, max_value=40), min_size=1, max_size=6),
)
@settings(max_examples=500, deadline=None)
def test_geo_never_emits_a_region_below_k(counts):
    p = region_partition(counts, cohort_n=max(COHORT_FLOOR, sum(counts.values())))
    if p.emitted:
        assert all(n >= K_CELL for n in p.regions.values())
        assert len(p.regions) >= 2


@given(counts=st.dictionaries(
    st.text(alphabet="ABCDE", min_size=1, max_size=2),
    st.integers(min_value=0, max_value=40), min_size=1, max_size=6))
@settings(max_examples=500, deadline=None)
def test_geo_partition_is_complete_when_emitted(counts):
    """Every respondent is accounted for, so there is no hidden residual to
    difference against a separately published total."""
    n = sum(counts.values())
    p = region_partition(counts, cohort_n=max(COHORT_FLOOR, n))
    if p.emitted:
        assert sum(p.regions.values()) == n


# ------------------------------------------------------------------- Wilson
def test_wilson_stays_in_unit_interval():
    for n in range(1, 60):
        for k in range(0, n + 1):
            lo, hi = wilson_interval(k, n)
            assert 0.0 <= lo <= hi <= 1.0


def test_wilson_band_is_wide_when_data_is_thin():
    """The visual argument for showing it: at n=6 the band should be alarming."""
    assert interval_width(3, 6) > 0.6
    assert interval_width(20, 40) < 0.35


def test_wilson_zero_n_is_total_ignorance_not_a_crash():
    assert wilson_interval(0, 0) == (0.0, 1.0)


def test_wilson_rejects_impossible_input():
    with pytest.raises(ValueError):
        wilson_interval(5, 3)
