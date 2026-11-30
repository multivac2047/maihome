"""The disclosure plate on the KPI strip must be a measurement.

WHAT WAS THERE. The fifth plate read "Data leaks / Datalekken 0", with the
tooltip "No figure below threshold has ever been sent". Both the number and the
sentence were written in Dashboard.tsx and neither was connected to anything:
`/api/dashboard` returned no such field, so the plate could not move when the
cohort filter moved every other plate on the strip, and it could not have
fallen after a real disclosure. Nothing in this system records whether a
sub-threshold figure was ever published — `portal_auth.audit_event` holds
login/register/logout and nothing else — so the historical claim had no source
at all. Under the live `research` profile it was also unfalsifiable: the floor
is 1, so no published figure CAN be below threshold.

WHAT IS THERE NOW. The count of cells the server withheld while assembling THIS
response, walked off the `state` each cell already carries, published in
`kpi.cells_withheld` and written to `portal_auth.query_log.cells_suppressed` by
the same walk. Zero remains the honest answer under research, and the plate's
tooltip now says why it is zero rather than claiming a track record.

These tests exist because "0" looks identical whether it is measured or typed.
The census test drives the counter with a payload that DOES withhold, so a
regression to a literal cannot pass; the live tests re-derive the figure from
the response body independently of the server's own arithmetic.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api"))

from maihome_api.main import _cell_census  # noqa: E402
from tests.api._live import API, login  # noqa: E402

DASHBOARD_TSX = ROOT / "apps" / "web" / "src" / "features" / "Dashboard.tsx"

# published + zero are the two states that mean the reader was handed a number.
PUBLISHED = ("published", "zero")


def _cell(key: str, state: str) -> dict:
    """A cell as panels._emit puts it on the wire. A withheld one carries no
    numerator at all — the value is destroyed rather than flagged."""
    return {"key": key, "n": 3 if state in PUBLISHED else None,
            "state": state, "reason": "none" if state in PUBLISHED else "below_k"}


# ------------------------------------------------------------------ the source
def test_the_hardcoded_leaks_plate_is_gone():
    src = DASHBOARD_TSX.read_text(encoding="utf-8")
    # The words, in both languages, anywhere but the note explaining why they
    # were removed. Splitting on the comment would let the claim back in inside
    # one, so the check is on JSX instead: no label may say it.
    for word in ("Datalekken", "Data leaks"):
        assert f"'{word}'" not in src, (
            f"{word!r} is back as a label on the KPI strip. The portal cannot "
            "measure whether a figure below threshold was ever sent, so it must "
            "not print a count of leaks.")
    assert "No figure below threshold has ever been sent" not in src


def test_no_kpi_plate_is_a_literal():
    """Every plate reads a field off the server's kpi object.

    The defect was not the word "leaks" on its own, it was `value={0}` — a
    number the cohort filter could not move while it moved everything beside it.
    """
    src = DASHBOARD_TSX.read_text(encoding="utf-8")
    literals = re.findall(r"<Kpi\s+value=\{(-?\d+(?:\.\d+)?)\}", src)
    assert not literals, (
        f"KPI plate(s) hardcode a value: {literals}. A plate on this strip "
        "states a property of the current selection and must come from the "
        "response, so that it moves when the selection does.")


# ------------------------------------------------------------------ the census
def test_census_counts_what_is_on_the_wire():
    body = {
        "kpi": {"respondents": 40},
        "needs": {"cells": [_cell("a", "published"), _cell("b", "zero"),
                            _cell("c", "suppressed")], "suppressed": False},
        # Nested one level down, which the count this replaced never reached.
        "sentiment": {"stance": {"cells": [_cell("d", "published")]},
                      "valence": {"cells": [_cell("e", "line_unpublishable")]}},
        # The map's area layer is cells too, and it is a list, not a figure.
        "geography": {"cells": [], "suppressed": True,
                      "places": [_cell("f", "published"), _cell("g", "suppressed")]},
        # Safety events carry an `n` and no `state`. They are not cells and must
        # not be counted as published ones.
        "safety": {"events": [{"type": "content_flagged", "n": 3, "severity": "high"}]},
    }
    published, withheld, figures = _cell_census(body)
    # published: a, b (a genuine zero IS published), d and the place f.
    # withheld: c, e and the place g. figures: geography, withdrawn whole.
    assert (published, withheld, figures) == (4, 3, 1)


def test_census_is_not_stuck_at_zero():
    """The property the old plate could not have: it moves."""
    assert _cell_census({"f": {"cells": [_cell("a", "published")]}}) == (1, 0, 0)
    assert _cell_census({"f": {"cells": [_cell("a", "suppressed")]}}) == (0, 1, 0)


def test_a_figure_withdrawn_whole_is_not_folded_into_the_cell_count():
    """A suppressed figure emits no cells, so a pure cell count would report
    "nothing withheld" beside a locked panel. It is counted, and counted apart:
    one withheld panel is an unknown number of withheld cells and adding it to
    a cell total would be inventing the figure this plate exists to stop."""
    published, withheld, figures = _cell_census(
        {"geography": {"cells": [], "suppressed": True}})
    assert (published, withheld, figures) == (0, 0, 1)


# -------------------------------------------------------------------- the API
@pytest.fixture(scope="module")
def session():
    return login()


def _recount(body: dict) -> tuple[int, int, int]:
    """Re-derive the census from the response, without calling the server's."""
    published = withheld = figures = 0
    stack = [body]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if isinstance(node.get("state"), str) and "n" in node:
                if node["state"] in PUBLISHED:
                    published += 1
                else:
                    withheld += 1
                continue
            if node.get("suppressed") is True and "cells" in node:
                figures += 1
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return published, withheld, figures


def test_dashboard_publishes_the_measured_figures(session):
    k = session.get(f"{API}/api/dashboard", timeout=30).json()["kpi"]
    for field in ("cells_published", "cells_withheld", "figures_withheld",
                  "min_cell_n"):
        assert field in k, f"/api/dashboard no longer reports {field}"
    assert k["cells_published"] > 0


def test_the_plate_agrees_with_the_body_it_came_with(session):
    """Every cohort the strip can show, checked against its own payload.

    This is the test the old plate could not have had: there was nothing to
    compare a literal against.
    """
    for params in ({}, {"cohort": "country=NL"}, {"cohort": "country=BE"}):
        body = session.get(f"{API}/api/dashboard", params=params, timeout=30).json()
        if body.get("cohort_suppressed"):
            continue
        k = body["kpi"]
        # The KPI object is not itself part of the census — exclude it, or the
        # comparison is self-referential.
        expected = _recount({key: v for key, v in body.items() if key != "kpi"})
        assert (k["cells_published"], k["cells_withheld"],
                k["figures_withheld"]) == expected, (
            f"cohort {params}: the strip states a different census from the "
            "body it was computed with")


def test_narrowing_to_one_area_withholds_the_geography_partition(session):
    """A withholding the live profile CAN produce, so the plate is exercised.

    The research floor is 1, so no cell is ever withheld here; what still
    withholds is PRIV-10, which emits a region partition only when at least two
    regions clear it. One postcode lies in one region, so any single-area
    selection suppresses the map's choropleth — and the strip has to say so
    rather than report a clean zero beside a locked panel.
    """
    body = session.get(f"{API}/api/dashboard", timeout=30).json()
    places = body["geography"]["places"]
    if not places:
        pytest.skip("no placed postcodes in this build")
    pc4 = places[0]["pc4"]
    narrowed = session.get(f"{API}/api/dashboard",
                           params={"area": pc4}, timeout=30).json()
    if narrowed.get("cohort_suppressed"):
        pytest.skip(f"area {pc4} is below the cohort floor")
    assert narrowed["geography"]["suppressed"] is True
    assert narrowed["kpi"]["figures_withheld"] >= 1, (
        f"area {pc4} suppressed the geography partition but the strip reports "
        "nothing withheld")
