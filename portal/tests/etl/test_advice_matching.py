"""The example measure is chosen by meaning, and by nothing else.

THE DEFECT THIS EXISTS FOR. The measure beside a stated need used to be picked
with `WHERE scenario = <hand-mapped bucket> ORDER BY advice_id LIMIT 1 OFFSET
idx % 5`. Nothing in the system held the claim that the row it landed on had
anything to do with the need, so "Inefficient heating/cooling or insulation"
shipped illustrated by "Leave the bathroom sink faucet running at a low
temperature while showering", and "Too noisy / poor sound insulation" shipped
with nothing at all because the mapping had no entry for noise.

Similarity is not a property a test can assert directly — there is no labelled
set here and inventing one would be inventing the answer. So these check the
properties that MUST hold whatever the model says, and they are the ones that
were violated before:

  * the ranking is over the whole library, with no hand-written mapping left to
    drift against the questionnaire;
  * the "all N measures for X" link beside the example is decided by the
    RANKING, not inherited from wherever the single winning row was filed —
    which is how a card headed "I want to use less water" came to link to 360
    rows of lighting advice;
  * nothing civil-contingency can be chosen, which stopped being guaranteed by
    accident the moment the scenario prefilter was dropped;
  * an option the whole library is far from — the three refusal labels — draws
    NOTHING, rather than the least-bad row. That is the whole of what the
    relevance floor is calibrated to do, and one live pin below records the
    case it does NOT cover: a need the corpus half-covers scores above the
    floor and is illustrated anyway;
  * the chosen row is a real row of the same build, of a length the card can
    render, and one the portal's own model does not call infeasible — the card
    and the measures page it links to show the same row, and build 31 shipped
    an example scored 2/10 there;
  * feasibility gates that eligibility and orders NOTHING, and usefulness does
    neither.

The model is not run here. `rank_needs` is exercised against hand-built vectors
so the arithmetic is checked without an 80-second embedding pass, and the live
build is checked as data.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np
import psycopg
import pytest
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "etl"))

from maihome_etl.nlp import embed  # noqa: E402
from maihome_etl.nlp.codebook import is_advice_allowed  # noqa: E402
from packages.contracts.questionnaire import NEEDS_Q_NUM  # noqa: E402

E = dotenv_values(ROOT / ".env.portal")
DSN = dict(host=E.get("PORTAL_DB_HOST", "127.0.0.1"),
           port=int(E.get("PORTAL_DB_PORT", 55432)), dbname=E["PORTAL_DB_NAME"],
           user="portal_api", password=E["PORTAL_API_PASS"])

# The three civil-contingency buckets in situation_or_location_or_device. Every
# other value in the corpus is a room or a device.
HAZARD_SITUATIONS = {"Natural Hazards", "Societal Hazards",
                     "Technological/System Hazards"}

# q6 idx 5, "Could be more accessible or comfortable." — the one need the
# library half-covers. Pinned by index AND by label, because the pin is about
# the option, not about position 5 of a list the researcher can reorder.
HALF_COVERED_IDX = 5
HALF_COVERED_LABEL = "Could be more accessible or comfortable."

# Eleven words any accessibility measure would have to reach for somewhere in
# `situation. scenario. sub_scenario. text_en`. Build 31 matches 0 of 4,670,
# which is why idx 5 draws sun-shading advice: there is nothing else to draw.
# The four rows containing "accessib" all mean "within reach" and are not
# matched here, deliberately.
ACCESSIBILITY_LEXICON = re.compile(
    r"wheelchair|mobility|grab rail|grab bar|handrail|ramp|step-free|"
    r"walker|rollator|stairlift|threshold", re.I)


# --------------------------------------------------------------- the whitelist
def test_the_hazard_families_are_excluded_by_situation():
    """180 rows in 5 scenarios reached build 28 because the whitelist matched
    scenario NAMES and nobody had thought of "Drone Attacks". The situation
    column names the family directly."""
    for scenario in ("Drone Attacks", "Tsunamis", "Electricity Blackouts",
                     "Gas Supply Disruption", "Water System Failures"):
        situation = ("Societal Hazards" if scenario == "Drone Attacks" else
                     "Natural Hazards" if scenario == "Tsunamis" else
                     "Technological/System Hazards")
        assert not is_advice_allowed(scenario, situation), (
            f"{scenario!r} is still admitted; the example measure is ranked over "
            f"the whole library, so an admitted row is a reachable one")


def test_housing_rows_are_not_caught_by_the_situation_rule():
    """The rule keys on the word "hazard", which must not fire on a room or a
    device. An over-broad exclusion would quietly shrink the library."""
    for situation in ("Bathroom", "Kitchen", "Living Room", "General",
                      "Ground-Source Heat Pump", "Solar Thermal Hot Water System",
                      "Balanced Ventilation (MVHR)", "Night Ventilation Assist"):
        assert is_advice_allowed("Heating Spaces", situation), situation


def test_the_scenario_gate_still_works_without_a_situation():
    """`situation` is optional so an older caller keeps the weaker gate rather
    than raising."""
    assert not is_advice_allowed("Bomb Attacks")
    assert is_advice_allowed("Heating Spaces")


# ------------------------------------------------------------ the document text
def test_the_document_carries_metadata_and_text():
    """Measured: metadata plus text picked the right measure for 8 of 10 needs;
    the text alone managed 4, and the metadata alone ties every row inside a
    scenario, which is the arbitrary tie-break being removed."""
    doc = embed.advice_document(
        {"situation": "Bathroom", "scenario": "Water Use",
         "sub_scenario": "shower_efficiency", "text_en": "Install a low-flow showerhead."})
    assert doc == "Bathroom. Water Use. shower efficiency. Install a low-flow showerhead."


def test_the_document_survives_missing_metadata():
    """sub_scenario is nullable in the source and situation is blank on some
    rows. A None must not become the string "None" in vector space."""
    doc = embed.advice_document(
        {"situation": "", "scenario": "Water Use", "sub_scenario": None,
         "text_en": "Install a low-flow showerhead."})
    assert doc == "Water Use. Install a low-flow showerhead."


# ------------------------------------------------------------------ the ranking
def _fake_vectors(monkeypatch, mapping: dict[str, list[float]]):
    """Pin embed_documents to a lookup table so the ranking arithmetic can be
    checked without loading a model."""
    def fake(documents):
        return np.array([mapping[d] for d in documents], dtype=np.float32)
    monkeypatch.setattr(embed, "embed_documents", fake)


def test_the_best_match_wins_regardless_of_row_order(monkeypatch):
    """The whole point: the row chosen is the closest one, not the first one.
    Under the old code the answer was whichever advice_id sorted lowest."""
    # Both clear the floor, so the ranking rather than the floor decides. `far`
    # has the lower advice_id and would have won under `ORDER BY advice_id`.
    _fake_vectors(monkeypatch, {
        "need": [1.0, 0.0],
        "far": [0.5, 0.866],
        "near": [0.9, 0.436],
    })
    out, _links = embed.rank_needs({0: "need"}, [11, 22], ["far", "near"],
                                   scenarios=["A", "B"],
                                   eligible=[True, True], top_k=2)
    assert [m["advice_id"] for m in out] == [22, 11]
    assert out[0]["match_rank"] == 1 and out[1]["match_rank"] == 2
    assert out[0]["score"] > out[1]["score"]


def test_an_ineligible_row_is_never_chosen(monkeypatch):
    """Eligibility is the card's length constraint. A perfect match that cannot
    render is not a match."""
    _fake_vectors(monkeypatch, {
        "need": [1.0, 0.0],
        "perfect but unrenderable": [1.0, 0.0],
        "good enough": [0.8, 0.6],
    })
    out, _links = embed.rank_needs({0: "need"}, [11, 22],
                                   ["perfect but unrenderable", "good enough"],
                                   scenarios=["A", "B"], eligible=[False, True])
    assert [m["advice_id"] for m in out] == [22]


def test_an_infeasible_row_is_not_the_example_but_still_votes(monkeypatch):
    """The two masks, in one case, because they are one change.

    `illustrative` is the feasibility floor of embed.py (5): the closest row is
    not held up as the example if the portal's own measures page would score it
    infeasible one click later. It is NOT a rank key — the row that wins is
    simply the closest of the survivors.

    And it does not reach the link vote, which asks where the topic LIVES.
    Here the two low rows carry the scenario, so masking the vote as well would
    send the reader to the one scenario the ranking barely mentions — which is
    what build 31's `Energy Optimization` corner would have done: 25 of its 30
    rows are feasibility 3 or below."""
    _fake_vectors(monkeypatch, {
        "need": [1.0, 0.0],
        "closest, infeasible": [1.0, 0.0],
        "next, infeasible": [0.99, 0.141],
        "feasible": [0.9, 0.436],
    })
    docs = ["closest, infeasible", "next, infeasible", "feasible"]
    scenarios = ["Energy Optimization", "Energy Optimization", "Appliances and Light"]

    # Without the second mask the closest row wins, as it always has.
    unmasked, _ = embed.rank_needs({8: "need"}, [11, 22, 33], docs,
                                   scenarios=scenarios, eligible=[True] * 3)
    assert unmasked[0]["advice_id"] == 11

    matches, links = embed.rank_needs({8: "need"}, [11, 22, 33], docs,
                                      scenarios=scenarios, eligible=[True] * 3,
                                      illustrative=[False, False, True])
    assert [m["advice_id"] for m in matches] == [33], (
        "an infeasible row is still reachable as the example")
    assert links == [{"opt_idx": 8, "scenario": "Energy Optimization",
                      "support": 2, "ranked": 3}], (
        "the feasibility mask reached the link vote, which answers a different "
        "question and must see the whole ranking")


def test_a_label_the_whole_library_is_far_from_gets_no_measure(monkeypatch):
    """q6 carries "I prefer not to share", which has no measure. Measured on
    build 28, the refusal options peak at 0.269 and the ten real needs start at
    0.490, so the floor separates them. Showing the nearest row anyway is the
    failure this module exists to remove.

    Named for what it checks. It used to be called ...a_need_with_nothing_
    relevant..., which is a claim about coverage that neither this test nor the
    floor supports — see the live pin below and (3) in embed.py."""
    _fake_vectors(monkeypatch, {
        "refusal": [1.0, 0.0],
        "unrelated": [0.2, 0.98],
    })
    assert embed.rank_needs({12: "refusal"}, [11], ["unrelated"],
                            scenarios=["A"], eligible=[True]) == ([], [])


def test_ranks_below_the_floor_are_dropped_from_a_kept_need(monkeypatch):
    """A need can have one good match and four poor ones. The runners-up are
    stored for review, so they must not become a bag of everything."""
    _fake_vectors(monkeypatch, {
        "need": [1.0, 0.0],
        "good": [1.0, 0.0],
        "weak": [0.1, 0.995],
    })
    out, _links = embed.rank_needs({0: "need"}, [11, 22], ["good", "weak"],
                                   scenarios=["A", "B"],
                                   eligible=[True, True], top_k=5)
    assert [m["advice_id"] for m in out] == [11]


def test_an_empty_library_is_not_an_error(monkeypatch):
    assert embed.rank_needs({0: "need"}, [], [], scenarios=[],
                            eligible=[]) == ([], [])
    assert embed.rank_needs({}, [1], ["a"], scenarios=["A"],
                            eligible=[True]) == ([], [])


# ------------------------------------------------------- where the link leads
# The card has two affordances and they are two decisions. These pin the second
# one, which for one build was not a decision at all: the "all N measures for X"
# link went wherever the single winning row was filed. On build 30 that sent
# "I want to use less water" to Appliances and Light — 360 rows, 14 of them
# mentioning water — with the 200-row Water Use set unreachable from the card.
def test_the_link_follows_the_ranking_not_the_winning_row(monkeypatch):
    """THE DEFECT. One row of `Air Quality Concerns` wins on cosine while the
    rest of the need's close matches sit in `Comfort and Noise`. The example is
    still that row — it is the best measure — but the link is the set."""
    _fake_vectors(monkeypatch, {
        "too noisy": [1.0, 0.0],
        "heavy furniture against a noisy wall": [1.0, 0.0],
        "rugs and curtains": [0.99, 0.141],
        "acoustic panels": [0.98, 0.199],
        "seal the door gaps": [0.97, 0.243],
    })
    docs = ["heavy furniture against a noisy wall", "rugs and curtains",
            "acoustic panels", "seal the door gaps"]
    matches, links = embed.rank_needs(
        {4: "too noisy"}, [11, 22, 33, 44], docs,
        scenarios=["Air Quality Concerns"] + ["Comfort and Noise"] * 3,
        eligible=[True] * 4)
    assert matches[0]["advice_id"] == 11, "the example is still the closest row"
    assert links == [{"opt_idx": 4, "scenario": "Comfort and Noise",
                      "support": 3, "ranked": 4}]


def test_the_link_vote_is_wider_than_the_stored_ranks(monkeypatch):
    """LINK_K is 20 and TOP_K is 5 because the two answer different questions.
    A scenario can hold a minority of the top 5 and a plurality of the top 20 —
    measured on build 30, that is the difference between linking "Too noisy" to
    Air Quality Concerns and to Comfort and Noise."""
    docs = [f"row {i}" for i in range(20)]
    # Unit vectors on strictly descending cosines, 1.00 down to 0.62 so every
    # row clears the floor. The first five are one scenario and the remaining
    # fifteen another, so the two windows disagree by construction.
    cos = [1.0 - i * 0.02 for i in range(20)]
    _fake_vectors(monkeypatch, {"need": [1.0, 0.0],
                                **{d: [c, (1 - c * c) ** 0.5]
                                   for d, c in zip(docs, cos)}})
    scenarios = ["Top Five"] * 5 + ["The Rest"] * 15
    matches, links = embed.rank_needs({0: "need"}, list(range(20)), docs,
                                      scenarios=scenarios, eligible=[True] * 20)
    assert {m["advice_id"] for m in matches} == set(range(5))
    assert links[0]["scenario"] == "The Rest"
    assert (links[0]["support"], links[0]["ranked"]) == (15, 20)


def test_a_row_below_the_floor_does_not_vote(monkeypatch):
    """The floor already decides whether a need has an example at all. A row it
    calls irrelevant must not decide where the reader is sent either — on a
    thin need the far field is large, and it is all one scenario."""
    _fake_vectors(monkeypatch, {
        "need": [1.0, 0.0],
        "relevant": [0.9, 0.436],
        "far a": [0.2, 0.98],
        "far b": [0.19, 0.982],
        "far c": [0.18, 0.984],
    })
    _matches, links = embed.rank_needs(
        {0: "need"}, [11, 22, 33, 44], ["relevant", "far a", "far b", "far c"],
        scenarios=["Water Use"] + ["Bulk Scenario"] * 3, eligible=[True] * 4)
    assert links == [{"opt_idx": 0, "scenario": "Water Use",
                      "support": 1, "ranked": 1}]


def test_a_tie_breaks_on_the_closest_row_and_not_on_row_order(monkeypatch):
    """Two scenarios, one vote each. The winner must be a property of the
    vectors, or the same build run twice could link the same card two ways."""
    vectors = {"need": [1.0, 0.0],
               "closer": [0.95, 0.312], "further": [0.9, 0.436]}
    _fake_vectors(monkeypatch, vectors)
    forward = embed.rank_needs({0: "need"}, [11, 22], ["closer", "further"],
                               scenarios=["Closer Set", "Further Set"],
                               eligible=[True, True])[1]
    reversed_ = embed.rank_needs({0: "need"}, [22, 11], ["further", "closer"],
                                 scenarios=["Further Set", "Closer Set"],
                                 eligible=[True, True])[1]
    assert forward == reversed_ == [{"opt_idx": 0, "scenario": "Closer Set",
                                     "support": 1, "ranked": 2}]


def test_a_row_with_no_scenario_names_no_set_to_browse(monkeypatch):
    """`scenario` is NOT NULL in the cube but blank on some source rows. A blank
    winner would render "All 0 measures for" and link nowhere."""
    _fake_vectors(monkeypatch, {
        "need": [1.0, 0.0],
        "unfiled": [1.0, 0.0],
        "filed": [0.9, 0.436],
    })
    _matches, links = embed.rank_needs({0: "need"}, [11, 22],
                                       ["unfiled", "filed"],
                                       scenarios=["", "Water Use"],
                                       eligible=[True, True])
    assert links == [{"opt_idx": 0, "scenario": "Water Use",
                      "support": 1, "ranked": 1}]


def test_the_loader_refuses_a_link_into_an_empty_measure_list(monkeypatch):
    """The other end of the same decision. A link is a scenario NAME, which no
    foreign key can check, so the loader compares it against the build's own
    advice and refuses before it opens a cursor — the whitelist and the ranking
    read the corpus at different moments, and a card promising measures that are
    not there is worse than a card with no link."""
    from maihome_etl.build import BuildResult
    from maihome_etl.load import load

    class RefusesToBeUsed:
        def cursor(self):
            raise AssertionError("the loader reached the database anyway")

    result = BuildResult(
        respondents=[], questions=[], options=[],
        advice=[{"advice_id": 1, "scenario": "Water Use"}],
        safety=[], manifest=[], rejects={}, source_rows=0, reconciliation={},
        advice_links=[{"opt_idx": 2, "scenario": "Scenario The Whitelist Dropped",
                       "support": 9, "ranked": 20}])

    with pytest.raises(ValueError, match="empty measure list"):
        load(RefusesToBeUsed(), result, "source")


# --------------------------------------------------------------- the live build
@pytest.fixture(scope="module")
def live():
    """(matches, advice) for the published build, or a skip."""
    try:
        with psycopg.connect(**DSN, connect_timeout=5) as c, c.cursor() as cur:
            cur.execute("SELECT id FROM portal_agg.build WHERE is_live")
            row = cur.fetchone()
            if not row:
                pytest.skip("no published build")
            bid = row[0]
            cur.execute("""SELECT opt_idx, match_rank, advice_id, score
                             FROM portal_agg.advice_match
                            WHERE build_id=%s AND q_num=%s
                         ORDER BY opt_idx, match_rank""", (bid, NEEDS_Q_NUM))
            matches = cur.fetchall()
            cur.execute("""SELECT advice_id, situation, scenario, text_en,
                                  feasibility, usefulness
                             FROM portal_agg.advice WHERE build_id=%s""", (bid,))
            advice = {r[0]: r[1:] for r in cur.fetchall()}
            cur.execute("""SELECT opt_idx, label_en FROM portal_agg.dim_option
                            WHERE build_id=%s AND q_num=%s""", (bid, NEEDS_Q_NUM))
            labels = dict(cur.fetchall())
    except psycopg.OperationalError as exc:
        pytest.skip(f"portal db unreachable: {exc}")
    return matches, advice, labels


@pytest.fixture(scope="module")
def live_corpus():
    """One searchable string per advice row of the published build.

    Exactly the document `embed.advice_document` builds, because what the
    ranking can see is what a coverage question has to be asked of."""
    try:
        with psycopg.connect(**DSN, connect_timeout=5) as c, c.cursor() as cur:
            cur.execute("SELECT id FROM portal_agg.build WHERE is_live")
            row = cur.fetchone()
            if not row:
                pytest.skip("no published build")
            cur.execute("""SELECT situation, scenario, sub_scenario, text_en
                             FROM portal_agg.advice WHERE build_id=%s""", (row[0],))
            return [embed.advice_document(
                dict(zip(("situation", "scenario", "sub_scenario", "text_en"), r)))
                for r in cur.fetchall()]
    except psycopg.OperationalError as exc:
        pytest.skip(f"portal db unreachable: {exc}")


@pytest.fixture(scope="module")
def live_links():
    """({opt_idx: (scenario, support, ranked)}, rows per scenario), or a skip."""
    try:
        with psycopg.connect(**DSN, connect_timeout=5) as c, c.cursor() as cur:
            cur.execute("SELECT id FROM portal_agg.build WHERE is_live")
            row = cur.fetchone()
            if not row:
                pytest.skip("no published build")
            bid = row[0]
            try:
                cur.execute("""SELECT opt_idx, scenario, support, ranked
                                 FROM portal_agg.advice_need_link
                                WHERE build_id=%s AND q_num=%s
                             ORDER BY opt_idx""", (bid, NEEDS_Q_NUM))
            except psycopg.errors.UndefinedTable:
                pytest.skip("no portal_agg.advice_need_link; run `make db-apply`")
            links = {r[0]: r[1:] for r in cur.fetchall()}
            cur.execute("""SELECT scenario, count(*) FROM portal_agg.advice
                            WHERE build_id=%s GROUP BY 1""", (bid,))
            sizes = dict(cur.fetchall())
    except psycopg.OperationalError as exc:
        pytest.skip(f"portal db unreachable: {exc}")
    return links, sizes


def test_every_need_with_a_measure_also_has_a_link(live, live_links):
    """Both halves of the card come from the build. A need with an example and
    no link row would fall back to the example's own scenario, which is the
    behaviour being removed."""
    matches, _advice, _labels = live
    links, _sizes = live_links
    if not matches:
        pytest.skip("build predates portal_agg.advice_match; rerun the ETL")
    if not links:
        pytest.skip("build predates portal_agg.advice_need_link; rerun the ETL")
    shown = {opt for opt, rank, *_ in matches if rank == 1}
    assert shown - set(links) == set(), (
        f"needs whose card links by inheritance rather than by decision: "
        f"{sorted(shown - set(links))}")


def test_the_link_leads_to_measures_that_exist(live_links):
    """"All 0 measures for X" is the failure a scenario name carries no key
    against. The loader refuses such a build; this checks the one that shipped."""
    links, sizes = live_links
    if not links:
        pytest.skip("build predates portal_agg.advice_need_link; rerun the ETL")
    for opt, (scen, support, _ranked) in links.items():
        assert sizes.get(scen, 0) >= support, (
            f"opt {opt} links to {scen!r}, which this build has "
            f"{sizes.get(scen, 0)} rows of but {support} votes for")


def test_the_api_serves_the_stored_link(live_links):
    """End to end, because the two tables are only useful if the card reads the
    right one. /api/insights used to send the reader to the example's scenario;
    it must now send them to the build's decision, count included."""
    links, sizes = live_links
    if not links:
        pytest.skip("build predates portal_agg.advice_need_link; rerun the ETL")
    sys.path.insert(0, str(ROOT))
    from tests.api._live import API, login

    body = login().get(f"{API}/api/insights", timeout=15).json()
    if body.get("cohort_suppressed"):
        pytest.skip("cohort suppressed for this profile")
    served = {int(c["key"]): c for c in body.get("needs", {}).get("cells", [])
              if c["key"].isdigit() and c.get("action_en")}
    assert served, "no need card carries a measure; the test would pass vacuously"
    for opt, cell in served.items():
        scen, _support, _ranked = links[opt]
        assert cell["action_scenario"] == scen, (
            f"opt {opt} is served a link to {cell['action_scenario']!r} while "
            f"the build decided {scen!r}")
        assert cell["action_count"] == sizes[scen], (
            f"opt {opt} counts {cell['action_count']} measures for {scen!r}, "
            f"which holds {sizes[scen]}")


def test_no_link_is_carried_by_a_single_row(live_links):
    """The defect in one line: a browsable set of a few hundred rows chosen by
    one row's filing. Measured on build 30 the weakest plurality is 6 of 20, so
    this has room — it fires when the vote stops being a vote."""
    links, _sizes = live_links
    if not links:
        pytest.skip("build predates portal_agg.advice_need_link; rerun the ETL")
    thin = {opt: row for opt, row in links.items() if row[1] < 2}
    assert not thin, f"links decided by a single row: {thin}"


def test_every_need_that_residents_can_state_has_a_measure(live):
    """Ten substantive q6 options. The hand mapping covered nine — it had no
    entry for noise — and this is the test that would have caught that.

    IN TENSION with the pin below, on purpose and knowingly. Any coverage
    signal that suppressed idx 5's weak example would break this assertion, so
    the two have to be amended together; the reasoning for leaving both as they
    are is measurement (3) in embed.py."""
    matches, _advice, labels = live
    if not matches:
        pytest.skip("build predates portal_agg.advice_match; rerun the ETL")
    # Import here: panels owns the refusal vocabulary and duplicating it is how
    # the ETL and the API drift apart.
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from maihome_api.panels import is_substantive

    substantive = {i for i, lab in labels.items() if is_substantive(lab)}
    matched = {opt for opt, rank, *_ in matches if rank == 1}
    assert substantive - matched == set(), (
        f"needs with no example measure: "
        f"{sorted((i, labels[i]) for i in substantive - matched)}")


def test_the_half_covered_need_still_clears_the_floor(live, live_corpus):
    """The known hole in the relevance floor, pinned so a corpus change moves it.

    The floor separates the three refusal labels from the ten needs, which is
    the only thing it was calibrated against. It does NOT separate a need the
    library covers from one it does not, because an uncovered need is still
    about housing and so is not far from everything. Build 31 has exactly one
    of those: "Could be more accessible or comfortable." draws a sun-shading
    measure at 0.4899, 0.09 clear of the floor, and the accessibility half of
    the label has no answer in the library at all.

    This asserts the situation as it stands rather than the situation as it
    should be, because the remedy is content and not arithmetic — four second
    signals were measured and every one of them misfires on a good match, see
    (3) in embed.py. What the assertions buy is notice: if the corpus gains
    accessibility advice, or if the floor is moved to exclude this need, this
    fails and (3) has to be rewritten rather than quietly outlived."""
    matches, _advice, labels = live
    if not matches:
        pytest.skip("build predates portal_agg.advice_match; rerun the ETL")
    assert labels.get(HALF_COVERED_IDX) == HALF_COVERED_LABEL, (
        f"q6 idx {HALF_COVERED_IDX} is now {labels.get(HALF_COVERED_IDX)!r}; "
        f"the questionnaire moved under this pin, re-measure before editing it")

    covered = [d for d in live_corpus if ACCESSIBILITY_LEXICON.search(d)]
    assert not covered, (
        f"{len(covered)} rows now carry accessibility vocabulary, e.g. "
        f"{covered[0][:120]!r}. The need may finally have an answer: re-measure "
        f"its top-1 and rewrite measurement (3) in embed.py")

    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from maihome_api.panels import is_substantive

    best = {opt: float(score) for opt, rank, _aid, score in matches
            if rank == 1 and is_substantive(labels.get(opt, ""))}
    assert best[HALF_COVERED_IDX] == min(best.values()), (
        f"the half-covered need is no longer the weakest match "
        f"({best[HALF_COVERED_IDX]}); the ranking moved, re-measure (3)")
    assert best[HALF_COVERED_IDX] >= embed.RELEVANCE_FLOOR, (
        f"the floor now catches idx {HALF_COVERED_IDX} at "
        f"{best[HALF_COVERED_IDX]} — which is a behaviour change, not a fix, "
        f"and test_every_need_that_residents_can_state_has_a_measure will have "
        f"failed beside this. Measurement (3) in embed.py is now wrong")


def test_no_refusal_option_draws_a_measure(live):
    """"All of the above", "None of the above" and "I prefer not to share" are
    not needs. They never render, but a match row against one of them means the
    floor has drifted up into the real needs' range."""
    matches, _advice, labels = live
    if not matches:
        pytest.skip("build predates portal_agg.advice_match; rerun the ETL")
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from maihome_api.panels import is_substantive

    drew = {opt for opt, *_ in matches if not is_substantive(labels.get(opt, ""))}
    assert not drew, f"refusal options drew a measure: {sorted(drew)}"


def test_no_chosen_measure_is_civil_contingency(live):
    """The prefilter used to make this true by accident. Now the whitelist has
    to, because every row in the build is a candidate for every need."""
    matches, advice, _labels = live
    if not matches:
        pytest.skip("build predates portal_agg.advice_match; rerun the ETL")
    bad = [(opt, aid, advice[aid][0]) for opt, _rank, aid, _score in matches
           if advice[aid][0] in HAZARD_SITUATIONS]
    assert not bad, f"civil-contingency rows are reachable as measures: {bad}"


def test_every_match_points_at_a_renderable_row_of_this_build(live):
    """A match against a row the whitelist dropped would render an empty card
    beside a working "all measures" link."""
    matches, advice, _labels = live
    if not matches:
        pytest.skip("build predates portal_agg.advice_match; rerun the ETL")
    for opt, rank, aid, _score in matches:
        assert aid in advice, f"opt {opt} rank {rank} points at missing advice {aid}"
        text = advice[aid][2]
        assert embed.MIN_TEXT_LEN <= len(text) <= embed.MAX_TEXT_LEN, (
            f"opt {opt} rank {rank}: {len(text)} chars does not fit the card")


def test_the_needs_do_not_all_show_the_same_measure(live):
    """The failure that produced this whole line of work: an early version
    mapped most needs to "Heating Spaces" and took the first row, so four of
    five cards carried identical text. Identical cards teach the reader that
    the action layer is decorative."""
    matches, _advice, _labels = live
    if not matches:
        pytest.skip("build predates portal_agg.advice_match; rerun the ETL")
    firsts = [aid for _opt, rank, aid, _s in matches if rank == 1]
    assert len(set(firsts)) == len(firsts), "two needs share an example measure"


def test_the_ranking_is_not_a_feasibility_ranking(live):
    """88% of the corpus sits at 9-10 on feasibility, so anything sorted by it
    is sorted by a model's habit. MIN_FEASIBILITY is a mask and the test below
    pins it; this one pins the other half — that it does not leak into the
    ORDER. Within a need's own stored ranks the sequence is cosine, so a
    runner-up is free to be more feasible than the row that beat it, and on
    build 32 two needs are exactly that. Sorting by feasibility could not
    produce it."""
    matches, advice, _labels = live
    if not matches:
        pytest.skip("build predates portal_agg.advice_match; rerun the ETL")
    per_need: dict[int, list[float]] = {}
    for opt, _rank, aid, _s in sorted(matches, key=lambda r: (r[0], r[1])):
        per_need.setdefault(opt, []).append(float(advice[aid][3]))
    outranked = {opt: f for opt, f in per_need.items() if f[0] < max(f)}
    assert outranked, (
        "every need's example is the most feasible row of its own stored "
        "ranks, which is what ranking by feasibility would produce")

    use = [advice[aid][4] for _opt, rank, aid, _s in matches if rank == 1]
    assert len(set(use)) > 1, (
        "every chosen measure carries the same usefulness; nothing masks or "
        "orders on it, so this means the ranking has stopped discriminating")


def test_no_example_is_a_measure_the_portal_itself_calls_infeasible(live):
    """THE DEFECT, at the other end. The need card holds one row up as the
    example and links to /measures, which prints that same row's feasibility
    and usefulness. Build 31 illustrated "Smart energy management (thermostats,
    sensors)" with advice 5152 — feasibility 2/10, usefulness 3/10, and the
    lowest usefulness of the 30 rows on the page the card linked to.

    Not a ranking change: MIN_FEASIBILITY masks what may be SHOWN, exactly
    where the card's length filter already lives, and the row it promoted is
    0.0148 of cosine behind and in the same scenario. See (5) in embed.py."""
    matches, advice, _labels = live
    if not matches:
        pytest.skip("build predates portal_agg.advice_match; rerun the ETL")
    # Every stored rank, not just rank 1: the runners-up exist so a reviewer
    # can see what else could have been shown, and a 2/10 among them is a 2/10
    # waiting for a corpus change to promote.
    low = [(opt, rank, aid, float(advice[aid][3])) for opt, rank, aid, _s in matches
           if advice[aid][3] is not None
           and float(advice[aid][3]) < embed.MIN_FEASIBILITY]
    assert not low, (
        f"examples the portal's own model calls infeasible: {low}")
