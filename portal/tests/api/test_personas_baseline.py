"""The persona baseline must be counted over the population it divides by.

THE BUG. The `allr` CTE counted every respondent in the build:

    SELECT count(DISTINCT f.rid)::float / %(an)s FROM portal_agg.fact_answer f
     WHERE f.build_id = <build>            -- no cohort, no area

while `an` was the SELECTED cohort_n. On an unfiltered view the two populations
coincide and the figure is right, which is why this survived. Narrow to
area=2200 and the numerator still counts 40 people while the denominator is 5,
so the baseline proportion is inflated up to eightfold. The `g.p > a.p` filter
then holds almost nowhere and the personas quietly empty — which a reader sees
as "this selection has no groups" rather than as a fault. Where a row did
survive, the published proportion could exceed 1.

Two things are asserted here, and the second is the one that would have caught
it: not merely that proportions stay in range, but that a filtered selection
still PRODUCES personas. A test that only checked bounds would have passed
against the empty list the bug produced.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api"))

from maihome_api import panels  # noqa: E402
from tests.api._live import API, login  # noqa: E402

# 2200 (Herentals, 5 people) and 3500 (Hasselt, 5) — a real ten-person subset,
# large enough to clear the floor under either profile.
AREAS = "2200,3500"


@pytest.fixture(scope="module")
def session():
    return login()


def personas(session, **params):
    body = session.get(f"{API}/api/voice", params=params, timeout=20).json()
    if body.get("cohort_suppressed"):
        pytest.skip(f"cohort suppressed for {params}")
    return body.get("personas", [])


# ------------------------------------------------------- the predicate itself
def test_predicate_prefix_keeps_two_cohorts_apart():
    """The personas query binds a persona predicate AND a selection predicate in
    one statement. Without distinct prefixes both emit `f0` and `areas`, and
    merging the dicts keeps one set of values for both clauses — not a SQL
    error, just confidently wrong arithmetic."""
    pw, pp = panels.cohort_predicate({"country": "BE"}, ["2200"], prefix="p")
    bw, bp = panels.cohort_predicate({"region": "BE-2"}, ["3500"], prefix="b")
    assert not (set(pp) & set(bp)), f"parameter names collide: {set(pp) & set(bp)}"
    assert "%(p0)s" in pw and "%(pareas)s" in pw
    assert "%(b0)s" in bw and "%(bareas)s" in bw


def test_every_placeholder_is_bound_and_every_binding_is_used():
    """The invariant that actually matters, rather than the literal spelling of
    a parameter. Callers always pass the fragment and its dict together, so the
    names are private — but they must agree with each other, or psycopg raises
    at execute time on a query that looked fine in review."""
    import re
    for kwargs in ({"filters": {"country": "BE"}, "areas": ["2200"]},
                   {"filters": {"country": "BE", "region": "BE-2"}, "areas": None},
                   {"filters": {}, "areas": ["2200", "3500"]},
                   {"filters": {"country": "BE"}, "areas": ["2200"], "prefix": "p"}):
        w, p = panels.cohort_predicate(**kwargs)
        placeholders = set(re.findall(r"%\((\w+)\)s", w))
        assert placeholders == set(p), (
            f"{kwargs}: placeholders {placeholders} != bindings {set(p)}")


def test_default_prefix_is_f():
    """Unchanged for every existing caller, which passes no prefix."""
    w, p = panels.cohort_predicate({"country": "BE"}, ["2200"])
    assert set(p) == {"f0", "fareas"}
    assert "%(f0)s" in w


# ------------------------------------------------------------- what is served
def test_no_persona_trait_reports_an_impossible_lift(session):
    """A lift is a difference of two proportions, so it lives in [-1, 1]. The
    inflated baseline could push it outside that."""
    for params in ({}, {"area": AREAS}, {"area": "2200"}):
        for p in personas(session, **params):
            for t in p["traits"]:
                assert -1.0 <= t["lift"] <= 1.0, (
                    f"lift {t['lift']} out of range for {p['key'] if 'key' in p else p} "
                    f"under {params}")


def test_a_filtered_selection_still_produces_personas(session):
    """THE regression. The bug did not crash: it emptied the list. A ten-person
    selection has groups in it, and the page must find them."""
    got = personas(session, area=AREAS)
    assert got, (
        f"no personas for area={AREAS}; the baseline is being counted over a "
        f"different population from the one it is divided by")


def test_persona_sizes_never_exceed_the_selection(session):
    """A persona inside a selection is a subset of it. A size larger than the
    cohort is the same population mismatch showing up in the count."""
    body = session.get(f"{API}/api/voice", params={"area": AREAS}, timeout=20).json()
    if body.get("cohort_suppressed"):
        pytest.skip("suppressed")
    dash = session.get(f"{API}/api/dashboard", params={"area": AREAS}, timeout=20).json()
    cohort_n = dash["cohort_n"]
    for p in body.get("personas", []):
        assert p["n"] <= cohort_n, (
            f"persona {p['dimension']}={p['value']} has n={p['n']} inside a "
            f"cohort of {cohort_n}")


def test_a_dimension_that_is_constant_in_the_selection_has_no_traits(session):
    """Both areas are Belgian, so within them `country=BE` is everyone and
    nothing distinguishes that group. Zero traits is the correct answer, and it
    is evidence the baseline is scoped to the selection rather than the build —
    against the whole build, BE would look distinctive."""
    for p in personas(session, area=AREAS):
        if p["dimension"] == "country" and p["value"] == "BE":
            assert p["traits"] == [], (
                "country=BE is the entire selection yet reports distinguishing "
                "traits, so the baseline is still the whole build")
            return
    pytest.skip("country=BE persona not present in this selection")
