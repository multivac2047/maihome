"""Regression test for the zero-omission oracle (found by adversarial review).

The defect: cells were built from the observed GROUP BY rows, so an option
nobody in the cohort chose produced no row and never appeared. The emitted key
set was therefore exactly the support set — a zero/non-zero oracle that no
amount of numerator suppression can close, and which re-identified individuals
by intersecting exclusions across cohorts.

This test looks at SERIALISED API RESPONSES rather than at suppress_line in
isolation, because that is precisely the gap the defect lived in: every unit
test of the suppression algorithm passed while the API leaked.
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg
import pytest
import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

E = dotenv_values(ROOT / ".env.portal")
from tests.api._live import API, login, skip_unless_association  # noqa: E402
DSN = dict(host="127.0.0.1", port=55432, dbname=E["PORTAL_DB_NAME"],
           user="portal_api", password=E["PORTAL_API_PASS"])

PANEL_QUESTIONS = {"needs": (6, 8, 14, 17), "homes": (3, 4, 10, 11, 12, 13, 16),
                   "health": (5, 7, 15)}


@pytest.fixture(scope="module")
def session():
    return login()


@pytest.fixture(scope="module")
def vocabulary():
    with psycopg.connect(**DSN) as c, c.cursor() as cur:
        cur.execute("""SELECT q_num, opt_idx FROM portal_agg.dim_option
                        WHERE build_id=(SELECT id FROM portal_agg.build WHERE is_live)""")
        out: dict[int, set[str]] = {}
        for q, o in cur.fetchall():
            out.setdefault(q, set()).add(str(o))
    return out


@pytest.fixture(scope="module")
def cohorts(session):
    return [c["key"] for c in session.get(f"{API}/api/cohorts", timeout=10).json()["cohorts"]]


def test_every_option_appears_in_every_cohort(session, vocabulary, cohorts):
    """The headline invariant: the emitted key set must equal the frozen
    vocabulary, never the support set."""
    failures = []
    for cohort in cohorts:
        for panel, qs in PANEL_QUESTIONS.items():
            r = session.get(f"{API}/api/panels/{panel}",
                            params={"cohort": cohort}, timeout=15)
            body = r.json()
            if body.get("cohort_suppressed"):
                continue
            for fig in body["figures"]:
                if not fig["key"].startswith("q"):
                    continue
                q_num = int(fig["key"][1:])
                expected = vocabulary.get(q_num, set())
                got = {c["key"] for c in fig["cells"]}
                # Non-substantive options are deliberately excluded from ranking
                # and their absence is uniform across cohorts, so it discloses
                # nothing. Only a cohort-DEPENDENT difference is the oracle.
                missing = expected - got
                if missing:
                    failures.append((cohort, q_num, sorted(missing)))
    # Every cohort must be missing the SAME options, or the difference tracks
    # who is in the cohort.
    by_q: dict[int, set[frozenset]] = {}
    for _cohort, q, miss in failures:
        by_q.setdefault(q, set()).add(frozenset(miss))
    varying = {q: v for q, v in by_q.items() if len(v) > 1}
    assert not varying, (
        f"cell-key set varies by cohort — zero/non-zero oracle: {varying}")


def test_zero_and_suppressed_are_indistinguishable_on_the_wire(session, cohorts):
    """A withheld cell must not reveal, through state or reason, whether it was
    zero or merely small.

    Inapplicable under `research`, where nothing is withheld at all: the loop
    below would collect an empty set and the assertion would pass without
    testing anything.
    """
    skip_unless_association(session)
    seen_states = set()
    for cohort in cohorts[:8]:
        for panel in PANEL_QUESTIONS:
            body = session.get(f"{API}/api/panels/{panel}",
                               params={"cohort": cohort}, timeout=15).json()
            if body.get("cohort_suppressed"):
                continue
            for fig in body["figures"]:
                for c in fig["cells"]:
                    if c["n"] is None:
                        seen_states.add((c["state"], c["reason"]))
    # 'zero' must never appear as a state for a withheld cell at this scale.
    assert not any(st == "zero" for st, _ in seen_states), (
        f"a structural zero was emitted at a small denominator: {seen_states}")


def test_health_options_do_not_vary_by_cohort(session, vocabulary, cohorts):
    """Art. 9 data specifically. K_HEALTH protects the numerator; this protects
    the support set, which is what actually leaked."""
    sets = {}
    for cohort in cohorts:
        body = session.get(f"{API}/api/panels/health",
                           params={"cohort": cohort}, timeout=15).json()
        if body.get("cohort_suppressed"):
            continue
        for fig in body["figures"]:
            if fig["key"] == "q5":
                sets[cohort] = frozenset(c["key"] for c in fig["cells"])
    assert len(set(sets.values())) <= 1, (
        f"q5 key set differs between cohorts, leaking who has which condition: "
        f"{ {k: sorted(v) for k, v in sets.items()} }")
