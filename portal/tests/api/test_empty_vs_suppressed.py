"""An empty selection is not a privacy suppression.

Selecting region BE-2 together with area 6412 (Heerlen, in the Netherlands)
describes nobody. The portal used to answer that with "This selection covers too
few residents to report on without identifying individuals" — a sentence that is
wrong twice: it tells the reader they nearly exposed someone when they have
merely combined two filters that do not overlap, and it claims to be withholding
something when there is nothing there.

It matters more than a wording nit because of what it did to the page. Both
cases replaced the ENTIRE dashboard with a card, which removes the map — the one
control that could undo the selection — leaving "Clear selection" as the only
exit and discarding the reader's other choices with it. Combining two filters
that miss each other is an ordinary mistake and has to be an ordinary one to
correct.

Under the research profile the cohort floor is 1, so the ONLY way to reach the
suppressed branch at all is an empty set, and every message a reader saw there
was the wrong one.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api"))

from maihome_api.main import _suppressed_response  # noqa: E402
from tests.api._live import API, login  # noqa: E402

# BE-2 is the Antwerp region; 6412 is Heerlen in Dutch Limburg. Nobody is in
# both, and nobody ever could be — the intersection is empty by construction,
# not by sample size, which is what makes it the right probe.
DISJOINT = {"cohort": "region=BE-2", "area": "6412"}


@pytest.fixture(scope="module")
def session():
    return login()


# --------------------------------------------------------------- the response
def test_zero_is_reported_as_empty_not_as_suppression():
    r = _suppressed_response("cohort_below_floor", 0)
    assert r["reason_code"] == "cohort_empty"
    assert "identifying" not in r["message_en"].lower(), (
        "an empty selection must not be described as a privacy suppression")
    assert "identificeerbaar" not in r["message_nl"].lower()


def test_a_genuinely_thin_cohort_is_still_a_suppression():
    """The other direction, so the fix cannot pass by relabelling everything."""
    r = _suppressed_response("cohort_below_floor", 2)
    assert r["reason_code"] == "cohort_below_floor"
    assert "identifying" in r["message_en"].lower()


def test_the_empty_response_carries_no_figures():
    """Naming the case must not have loosened what it emits."""
    r = _suppressed_response("cohort_below_floor", 0)
    assert r["figures"] == []
    assert r["cohort_suppressed"] is True
    # cohort_n is safe to state here and only here: zero people is not a fact
    # about anybody. The thin case must still emit no numerics at all.
    assert r["cohort_n"] == 0
    assert "cohort_n" not in _suppressed_response("cohort_below_floor", 2)


def test_the_empty_message_tells_the_reader_what_to_do():
    """A dead end that does not name its exit is a dead end."""
    r = _suppressed_response("cohort_below_floor", 0)
    assert "remov" in r["message_en"].lower()
    assert "verwijder" in r["message_nl"].lower()


# ------------------------------------------------------------------ live API
def test_disjoint_selection_is_reported_as_empty(session):
    body = session.get(f"{API}/api/dashboard", params=DISJOINT, timeout=15).json()
    assert body["cohort_suppressed"] is True
    assert body["reason_code"] == "cohort_empty", (
        f"a disjoint region/area selection reported {body['reason_code']!r}; "
        f"the reader is told a privacy control fired when none did")
    assert body["cohort_n"] == 0


def test_every_panel_endpoint_agrees_on_the_reason(session):
    """The three page queries must not disagree about why the page is empty,
    or the reader gets one explanation beside another."""
    for path in ("/api/dashboard", "/api/insights", "/api/voice"):
        body = session.get(f"{API}{path}", params=DISJOINT, timeout=15).json()
        assert body.get("reason_code") == "cohort_empty", (
            f"{path} reported {body.get('reason_code')!r}")


def test_the_map_vocabulary_survives_an_empty_selection(session):
    """The fix depends on this: the page keeps the map on screen so the reader
    can adjust, and the map's places come from /api/filters, which is never
    narrowed by the selection. If that ever starts returning nothing, the
    recovery path silently becomes a dead end again."""
    body = session.get(f"{API}/api/filters", timeout=15).json()
    areas = body.get("areas") or []
    assert len(areas) >= 20, (
        f"/api/filters returned {len(areas)} areas; the map cannot offer a way "
        f"out of an empty selection without the full vocabulary")


def test_filters_carries_the_region_vocabulary(session):
    """The map's region legend falls back to this when a selection empties
    geography.cells — which selecting a single region always does, because
    region_partition needs two regions and one is left. Without it the control
    the reader just used disappears, and with it the only way to pick a
    different region or deselect from the drawing.

    Guarding the DEPENDENCY rather than the fallback: the fallback is a few
    lines of TSX, but it is silently useless if this payload ever stops
    carrying regions."""
    body = session.get(f"{API}/api/filters", timeout=15).json()
    regions = (body.get("dimensions") or {}).get("region") or {}
    assert len(regions) >= 4, f"only {len(regions)} regions in the vocabulary"
    assert any(v.get("publishable") for v in regions.values()), (
        "no region is publishable, so the legend fallback would render empty")
    # Unnarrowed: these counts describe the whole build. The map deliberately
    # drops them in the fallback rather than printing build-wide numbers beside
    # a filtered page.
    assert all("n" in v for v in regions.values())
