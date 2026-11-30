"""Every publishable cohort must actually serve, on every endpoint.

This exists because it didn't. cohort_predicate emits "r.<dim> = ...", but two
queries selected FROM portal_agg.respondent_dim without aliasing it as r, so
every selection except "all" raised a 500 — which the UI reported to the user
as "this selection is too small to report on". A privacy message shown for a
SQL error is worse than a crash: it blames the data and teaches the reader to
distrust a control that was working correctly.

The unit tests all passed. Nothing exercised a filtered cohort end to end.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
from tests.api._live import API, login  # noqa: E402
ENDPOINTS = ("/api/dashboard", "/api/insights", "/api/voice")


@pytest.fixture(scope="module")
def session():
    return login()


@pytest.fixture(scope="module")
def cohorts(session):
    return [c["key"] for c in session.get(f"{API}/api/cohorts", timeout=10).json()["cohorts"]]


def test_manifest_is_not_empty(cohorts):
    assert len(cohorts) > 1, "no filterable cohorts — the filter UI would be useless"


def test_every_cohort_serves_every_endpoint(session, cohorts):
    failures = []
    for cohort in cohorts:
        for ep in ENDPOINTS:
            r = session.get(f"{API}{ep}", params={"cohort": cohort}, timeout=20)
            if r.status_code != 200:
                failures.append((cohort, ep, r.status_code, r.text[:120]))
    assert not failures, f"{len(failures)} cohort/endpoint combinations failed: {failures[:5]}"


def test_publishable_cohorts_are_not_reported_as_too_small(session, cohorts):
    """A cohort the manifest marks publishable must never come back suppressed.
    If it does, either the manifest and the runtime disagree, or an error is
    being dressed up as a privacy refusal."""
    wrong = []
    for cohort in cohorts:
        for ep in ENDPOINTS:
            body = session.get(f"{API}{ep}", params={"cohort": cohort}, timeout=20).json()
            if body.get("cohort_suppressed"):
                wrong.append((cohort, ep, body.get("reason_code")))
    assert not wrong, (
        f"manifest says publishable but the endpoint suppressed: {wrong[:5]}")


def test_personas_never_publish_a_real_group_as_nobody(session):
    """A persona built FROM the manifest must not report zero people.

    /api/voice hand-rolled its persona size as round(n / 5) * 5 with a literal
    base and no profile check, so under `research` — where the cohort floor is
    1 and thin groups are publishable — the six groups of one and two published
    as "0" while the map on the same page drew their dots. round_count exists
    to make that impossible; this asserts the endpoint actually calls it.
    """
    truth = session.get(f"{API}/api/filters", timeout=15).json()["dimensions"]
    personas = session.get(f"{API}/api/voice", timeout=20).json()["personas"]
    assert personas, "no personas served — the assertion below would be vacuous"
    erased = [(p["dimension"], p["value"], truth[p["dimension"]][p["value"]]["n"])
              for p in personas
              if p["n"] == 0 and truth[p["dimension"]][p["value"]]["n"] > 0]
    assert not erased, (
        f"personas published as 0 people while the manifest counts them: {erased}")


def test_persona_sizes_match_the_manifest_when_counts_are_exact(session):
    """Under `research` there is no rounding, so a persona's size must be the
    true cohort_n. Two numbers for the same group on one screen — the persona
    card and the map legend — disagreeing is the visible symptom the reader
    reports, and rounding is the only licence to differ."""
    if not session.get(f"{API}/api/meta/methodology", timeout=10).json()["exact_counts"]:
        pytest.skip("counts are rounded here; equality with the manifest is not expected")
    truth = session.get(f"{API}/api/filters", timeout=15).json()["dimensions"]
    personas = session.get(f"{API}/api/voice", timeout=20).json()["personas"]
    off = [(p["dimension"], p["value"], p["n"], truth[p["dimension"]][p["value"]]["n"])
           for p in personas if p["n"] != truth[p["dimension"]][p["value"]]["n"]]
    assert not off, f"persona size disagrees with the manifest: {off}"


def test_guardrail_panel_is_build_wide_and_declares_it(session, cohorts):
    """The one figure here that cannot follow the filter must say when it doesn't.

    portal_agg.fact_safety carries no rid deliberately — build.py: "an
    association sees that the guardrail fired, never who tripped it or what
    they wrote" — so the count is the whole build's under every selection. That
    is the control working. Giving the fact a rid to make it filterable would
    put a content flag on an identifiable household the moment a one-resident
    area is picked, which is exactly what the ETL comment forbids.

    What was wrong was that nothing said so. Under area=2200 the card read "5
    blocked attempts" beside a KPI reading "5 residents", and every sibling
    panel HAD narrowed, so the collision read as five flagged neighbours.

    Both properties are asserted together on purpose. Alone, the label test
    would be satisfied by making the number filter — the repair that breaks the
    privacy control — and the invariance test alone is what shipped.
    """
    def safety(**params):
        r = session.get(f"{API}/api/dashboard", params=params, timeout=20)
        assert r.status_code == 200, (params, r.status_code, r.text[:120])
        return r.json()["safety"]

    whole = safety(cohort="all")
    assert whole["narrower_selection"] is False, "cohort=all is not a narrowing"

    areas = [a["pc4"] for a in session.get(f"{API}/api/filters", timeout=15)
             .json()["areas"] if a["n"] > 0]
    assert areas, "no areas to select — the area half of this test would be vacuous"
    selections = ([{"cohort": c} for c in cohorts if c != "all"]
                  + [{"cohort": "all", "area": a} for a in areas[:6]])

    moved, silent = [], []
    for sel in selections:
        s = safety(**sel)
        if s["total"] != whole["total"] or s["events"] != whole["events"]:
            moved.append((sel, s["total"], whole["total"]))
        if not s["narrower_selection"]:
            silent.append(sel)
    assert not moved, (
        "guardrail counts moved with the selection, so a flagged message can now "
        f"be pinned to a group: {moved[:5]}")
    assert not silent, (
        "a narrowed selection served the build-wide guardrail count without "
        f"flagging it as build-wide: {silent[:5]}")


def test_unlisted_cohort_still_404s(session):
    """The fix must not have loosened the manifest gate."""
    r = session.get(f"{API}/api/dashboard",
                    params={"cohort": "region=NOPE&tenure=fake"}, timeout=15)
    assert r.status_code == 404
