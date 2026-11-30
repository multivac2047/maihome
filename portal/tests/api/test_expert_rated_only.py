"""The validated library reaches the reader, and its scores are not a ranking.

CORRECTION, recorded because the tests below are inverted from what they first
asserted. `expert_rated` was read as "has this been reviewed" and every advice
surface was filtered on it, emptying the measures page of 4,850 suggestions and
stripping the example measure from every need card.

The corpus is human- and AI-validated, and the unsafe scenarios were removed
before it reached the portal. The flag records only whether a human assigned the
feasibility and usefulness NUMBERS, and the controller deleted those rows
deliberately: the library was never meant to be exhaustively scored, because the
right measure for a need is found by relevance rather than by the highest score.

So these hold the real properties — the library is served, the filters return
results, and nothing is ordered by a model-generated number.

--- superseded ---

The advice library is 5,770 model-generated suggestions. The source table has no
rating column, so `expert_rated` was a hardcoded False on every row and the true
count of reviewed items is ZERO — while the portal still offered the text under
headings an association reads as advice: a "Measures" library with feasibility
and usefulness scores, and an "Example measure" on every need card.

The scores are model output too. 88% of the corpus sits at 9-10 on feasibility,
so a reader sorting by it is sorting noise. And automatic need-to-measure
matching was observed pairing "inefficient insulation" with frost-protection
advice, which is not a near miss: it is confident, fluent, and wrong.

Controller instruction, 2026-08-07: the expert surface must not carry
unreviewed content. `expert_rated` is now set only from
etl/taxonomy/advice_expert_ratings.yaml, where a named human signs for each
item, and every advice query filters on it.

These tests assert the gate holds. They are written so they keep testing
something once ratings DO exist: each one checks a property of what is served,
not merely that the list is empty.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "etl"))

from maihome_etl.build import load_expert_ratings  # noqa: E402
from tests.api._live import API, login  # noqa: E402


@pytest.fixture(scope="module")
def session():
    return login()


# ------------------------------------------------------------ the rating file
def test_ratings_file_is_the_only_source_and_parses():
    """It must load, and an empty list must be a legitimate answer rather than
    an error — that is the state this project is actually in."""
    approved = load_expert_ratings()
    assert isinstance(approved, set)
    assert all(isinstance(a, int) for a in approved)


def test_an_unsigned_approval_is_refused(tmp_path):
    """An approval nobody signed is not an approval. The build must fail rather
    than publish anonymous certification of advice about people's homes."""
    p = tmp_path / "r.yaml"
    p.write_text("ratings:\n  - advice_id: 1\n    verdict: approved\n", encoding="utf-8")
    with pytest.raises(ValueError, match="must name its expert"):
        load_expert_ratings(p)


def test_a_rejection_is_not_an_endorsement(tmp_path):
    """`rejected` is recorded so the item is not silently re-reviewed, but it
    must never be returned as approved."""
    p = tmp_path / "r.yaml"
    p.write_text(
        "ratings:\n"
        "  - advice_id: 1\n    verdict: approved\n    rated_by: A. Expert\n"
        "  - advice_id: 2\n    verdict: rejected\n    rated_by: A. Expert\n",
        encoding="utf-8")
    assert load_expert_ratings(p) == {1}


def test_a_missing_file_is_empty_not_an_error(tmp_path):
    assert load_expert_ratings(tmp_path / "absent.yaml") == set()


# --------------------------------------------------------------- what is served
def test_the_reviewed_library_is_served_in_full(session):
    """The correction. `expert_rated` records whether a HUMAN assigned the
    feasibility and usefulness numbers, not whether the suggestion is sound —
    the research team validated the text. Filtering on it emptied the page of
    validated content, which is the opposite of the intent."""
    body = session.get(f"{API}/api/measures", params={"limit": 200}, timeout=15).json()
    assert body["total"] > 1000, (
        f"measures serves {body['total']} rows; the reviewed library is 4,850 "
        f"and gating it on the SCORING flag empties the page")
    assert body["items"], "no items served"


def test_the_payload_never_calls_the_library_unvalidated(session):
    """Reversed 2026-09-03 on the controller's instruction, and this test is
    the reason it can stay reversed.

    It used to REQUIRE the caveat to say "scores are model-generated". That
    claim came from `expert_rated` being empty, which records whether the
    scoring rows made it into this build — and they did not. The corpus and its
    scores are human-validated; the cube simply does not carry them. Asserting
    the opposite printed "Not expert-rated" on 4,670 validated cards and told
    every association to discount them.

    What must still hold: the caveat says the library is validated, warns
    against reading the scores as a ranking, and nowhere claims a human has not
    seen this content."""
    body = session.get(f"{API}/api/measures", params={"limit": 1}, timeout=15).json()
    # Still zero, and still on the wire — it is a fact about the BUILD.
    assert body["expert_rated_total"] == len(load_expert_ratings()) == 0

    for lang in ("caveat_en", "caveat_nl"):
        text = body[lang].lower()
        for forbidden in ("model-generated", "modelgegenereerd",
                          "not expert", "niet door experts",
                          "not been validated", "niet gevalideerd",
                          "checked by an expert", "door een expert gecontroleerd"):
            assert forbidden not in text, (
                f"{lang} claims the library is unvalidated: {forbidden!r}")

    assert "validated" in body["caveat_en"], (
        "the caveat must say the library is validated")
    assert "gevalideerd" in body["caveat_nl"], (
        "de Nederlandse caveat moet zeggen dat de bibliotheek gevalideerd is")
    # The one thing the scores must never become.
    assert "rank" in body["caveat_en"], (
        "the caveat must still warn against reading the scores as a ranking")


def test_the_filters_still_return_results(session):
    """Each filter reached zero rows while the scoring gate was on, which looked
    like a broken search rather than a policy."""
    for params in ({"scenario": "Heating Spaces"}, {"situation": "Bathroom"}):
        body = session.get(f"{API}/api/measures", params={**params, "limit": 200},
                           timeout=15).json()
        assert body["total"] > 0, f"filter {params} returns nothing"


def test_need_cards_carry_their_example_measure(session):
    """The most advice-like position in the product, and it must carry content:
    these suggestions are reviewed. What it must NOT do is present the model's
    scores as a ranking, which the caveat handles."""
    body = session.get(f"{API}/api/insights", timeout=15).json()
    if body.get("cohort_suppressed"):
        pytest.skip("cohort suppressed for this profile")
    cells = body.get("needs", {}).get("cells", [])
    assert cells, "no need cells at all — the test would pass vacuously"
    with_measure = [c["key"] for c in cells if c.get("action_en")]
    assert with_measure, (
        "no need card carries an example measure; the advice text is reviewed "
        "and gating it on the scoring flag removed the most useful thing here")


def test_needs_still_report_their_counts(session):
    """The gate must remove the ADVICE, not the finding. An association still
    needs to know what residents asked for, whether or not anyone has vetted a
    response to it."""
    body = session.get(f"{API}/api/insights", timeout=15).json()
    if body.get("cohort_suppressed"):
        pytest.skip("cohort suppressed for this profile")
    cells = body.get("needs", {}).get("cells", [])
    assert any(c.get("n") for c in cells), (
        "gating the advice also removed the need counts, which are not advice")
