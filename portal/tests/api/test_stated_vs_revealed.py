"""The "stated versus revealed" rows must count the option their heading names.

THE DEFECT THIS EXISTS FOR. Two of the three rows pointed one option away from
the answer their heading described. q12 opt 3 is "Other mechanical ventilation."
(10 respondents); it was published as "Homes with no mechanical ventilation",
which is opt 4 and 5 respondents. q13 opt 0 is "Dynamic electricity contract
(hourly prices)." (5); it was published as "Homes already with solar", which is
opt 1 and 20. The section's whole claim is that the distance between the two
bars is the investment case, so a wrong index does not degrade the figure, it
inverts the argument: air read as a perfect match (10 stated, 10 revealed) when
half those homes ventilate by opening a window, and renewables read as mild
oversupply (3 vs 5) while half the stock already has panels on the roof.

WHY THE ORDINARY TESTS COULD NOT SEE IT. Every layer was internally consistent.
The opt_idx existed, the SQL was right, the count was exact and correctly
unsuppressed, the frontend printed the string the API sent. The only thing that
was wrong was the correspondence between a hand-written English heading and an
integer, and nothing in the system holds both ends of that.

So STATED_VS_REVEALED_PAIRS now carries the dim_option label each index is meant
to select, and this module joins that claim to the built cube. The prose heading
is deliberately NOT compared against the option text — "Homes already with solar"
should not have to read "Solar panels on the building (PV)." — the expected
label is stated separately and explicitly, and it is that pair which is checked.
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api"))

from maihome_api.main import STATED_VS_REVEALED_PAIRS  # noqa: E402
from tests.api._live import API, login  # noqa: E402

E = dotenv_values(ROOT / ".env.portal")
DSN = dict(host=E.get("PORTAL_DB_HOST", "127.0.0.1"),
           port=int(E.get("PORTAL_DB_PORT", 55432)), dbname=E["PORTAL_DB_NAME"],
           user="portal_api", password=E["PORTAL_API_PASS"])


@pytest.fixture(scope="module")
def session():
    return login()


@pytest.fixture(scope="module")
def live_options():
    """{(q_num, opt_idx): label_en} for the build the portal is serving."""
    try:
        with psycopg.connect(**DSN, connect_timeout=5) as c, c.cursor() as cur:
            cur.execute("""SELECT q_num, opt_idx, label_en FROM portal_agg.dim_option
                            WHERE build_id=(SELECT id FROM portal_agg.build WHERE is_live)""")
            rows = cur.fetchall()
    except psycopg.OperationalError as exc:
        pytest.skip(f"no portal database: {exc}")
    assert rows, "the live build has no options — every assertion below is vacuous"
    return {(q, o): label for q, o, label in rows}


def test_every_index_resolves_to_the_option_it_claims(live_options):
    """The guard proper. An index that has drifted from the label beside it —
    by a typo now or by a questionnaire reorder later — fails here rather than
    being published as a confident wrong number."""
    wrong = []
    for p in STATED_VS_REVEALED_PAIRS:
        sq, so = p["stated"]
        expected = p["stated_option_en"]
        actual = live_options.get((sq, so))
        if actual != expected:
            wrong.append((p["key"], "stated", f"q{sq} opt {so}", expected, actual))
        rq, ros = p["revealed"]
        for opt, expected in zip(ros, p["revealed_option_en"], strict=True):
            actual = live_options.get((rq, opt))
            if actual != expected:
                wrong.append((p["key"], "revealed", f"q{rq} opt {opt}", expected, actual))
    assert not wrong, (
        "a stated/revealed row counts an option other than the one it names "
        f"(key, side, where, expected, actual): {wrong}")


def test_pairs_are_fully_declared():
    """A row added without its expected labels would skip the check above
    silently, which is how the original defect survived review."""
    missing = [p.get("key") for p in STATED_VS_REVEALED_PAIRS
               if not p.get("stated_option_en")
               or len(p.get("revealed_option_en", [])) != len(p["revealed"][1])]
    assert not missing, f"rows with no expected option label to check: {missing}"


def test_served_counts_are_the_count_of_the_option_named(session, live_options):
    """End to end, against the LABELS rather than the indices.

    The truth here is recomputed by looking each expected option label up in
    dim_option and counting that option, so this test never consults the indices
    it is checking. That matters more than it sounds: the server under test is a
    separate process holding whatever it imported at start-up, so a check that
    derived truth from the in-process table would agree with itself and pass
    while a stale server published the old numbers.

    Equality is only meaningful where counts are exact. Under `association` the
    same figures are rounded and thin ones withheld, so this skips rather than
    being weakened — the label check above is profile-independent and is the
    part that guards the defect."""
    if not session.get(f"{API}/api/meta/methodology", timeout=10).json()["exact_counts"]:
        pytest.skip("counts are rounded here; equality with the cube is not expected")
    served = {r["key"]: r for r in
              session.get(f"{API}/api/insights", timeout=20).json()["stated_vs_revealed"]}
    assert served, "no stated_vs_revealed rows served"
    by_label = {}
    for (q, opt), label in live_options.items():
        assert (q, label) not in by_label, (
            f"q{q} has two options labelled {label!r}; a label cannot identify an option")
        by_label[(q, label)] = opt
    off = []
    with psycopg.connect(**DSN, connect_timeout=5) as c, c.cursor() as cur:
        cur.execute("SELECT id FROM portal_agg.build WHERE is_live")
        build = cur.fetchone()[0]
        for p in STATED_VS_REVEALED_PAIRS:
            row = served.get(p["key"])
            assert row, f"row {p['key']} was not served"
            cells = {c_["key"]: c_["n"] for c_ in row["cells"]}
            for side, q, wanted in (("stated", p["stated"][0], [p["stated_option_en"]]),
                                    ("revealed", p["revealed"][0], p["revealed_option_en"])):
                opts = [by_label.get((q, label)) for label in wanted]
                if None in opts:
                    off.append((p["key"], side, wanted, cells.get(side),
                                "no such option in the live build"))
                    continue
                cur.execute("""SELECT count(DISTINCT rid) FROM portal_agg.fact_answer
                                WHERE build_id=%s AND q_num=%s AND opt_idx = ANY(%s)""",
                            (build, q, opts))
                truth = cur.fetchone()[0]
                if cells.get(side) != truth:
                    off.append((p["key"], side, wanted, cells.get(side), truth))
    assert not off, (
        "the published figure is not the number of people who chose the option "
        f"the row names (key, side, option, served, truth): {off}")
