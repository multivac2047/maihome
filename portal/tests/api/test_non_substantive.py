"""Which option labels count as refusals, and which are answers that merely
start like one.

THE DEFECT. NON_SUBSTANTIVE was matched as a substring, so "i don't know" swept
up q8's "I don't know what I could do." — the reason 4 of 30 respondents gave
for not acting, two of whom named nothing else and so appeared in no bar while
still sitting in the denominator. It never reached suppression, so no disclosure
profile could restore it and no "withheld" note mentioned it: the option was
removed from the vocabulary before Cells existed. Across the whole live build
that pattern removed nothing else, and the barriers card is exactly where a
knowledge gap should be legible, since the measures library is what answers it.

WHAT THIS PINS. Whole-label matching trades one failure mode for another: a
reworded refusal in a future questionnaire would no longer be caught by
resemblance and would rank as a resident need, which is the bug the list was
written for. So the refusal vocabulary itself is pinned here. A new or reworded
refusal changes the set and fails, loudly, before the build ships — and the
EN/NL cross-check catches a rewording of one language alone.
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

from maihome_api.panels import is_substantive  # noqa: E402
from tests.api._live import API, login  # noqa: E402

E = dotenv_values(ROOT / ".env.portal")
DSN = dict(host="127.0.0.1", port=55432, dbname=E["PORTAL_DB_NAME"],
           user="portal_api", password=E["PORTAL_API_PASS"])

# The refusals and absences in the live questionnaire, in both languages. These
# are the ONLY labels the filter may remove.
REFUSALS = {
    "I prefer not to share", "I prefer not to share.",
    "I don't know.", "I don't know, or I prefer not to share.",
    "All of the above.", "None of the above", "None of the above.",
    "Dat deel ik liever niet", "Ik wil het liever niet delen.",
    "Ik weet het niet.", "Ik weet het niet / wil niet delen.",
    "Al het bovenstaande.", "Geen van bovenstaande opties.",
    "Geen van het bovenstaande", "Geen van het bovenstaande.",
}

# Answers that OPEN with a refusal phrase and then say something. Each is a real
# label from the live build; the first is the one that was being dropped.
ANSWERS_THAT_START_LIKE_REFUSALS = [
    "I don't know what I could do.",
    "Ik weet niet wat ik kan doen.",
    "No fixed heating system",
    "Nobody really makes those decisions.",
    "Not interested in investing right now.",
    "No mechanical ventilation — windows only.",
]


@pytest.fixture(scope="module")
def vocabulary():
    """Every option label in the live build: [(q_num, opt_idx, en, nl)]."""
    try:
        with psycopg.connect(**DSN, connect_timeout=5) as c, c.cursor() as cur:
            cur.execute("""SELECT q_num, opt_idx, label_en, label_nl
                             FROM portal_agg.dim_option
                            WHERE build_id=(SELECT id FROM portal_agg.build
                                             WHERE is_live)
                         ORDER BY q_num, opt_idx""")
            return cur.fetchall()
    except psycopg.OperationalError as exc:
        pytest.skip(f"no portal database: {exc}")


@pytest.mark.parametrize("label", sorted(REFUSALS))
def test_refusals_are_not_substantive(label):
    assert not is_substantive(label)


@pytest.mark.parametrize("label", ANSWERS_THAT_START_LIKE_REFUSALS)
def test_an_answer_that_starts_like_a_refusal_survives(label):
    assert is_substantive(label), (
        f"{label!r} is an answer, not a refusal. Matching resemblance rather "
        "than the whole label is what deleted a barrier chosen by four people.")


def test_trailing_punctuation_and_case_do_not_decide_it():
    """q2 ships "I prefer not to share" and q6 "I prefer not to share." — same
    refusal, different house style. Equality must not turn on the full stop."""
    for variant in ("I prefer not to share", "I prefer not to share.",
                    "  i prefer not to share  ", "I PREFER NOT TO SHARE!",
                    "I prefer not to share…", "I don’t know."):
        assert not is_substantive(variant), variant


def test_the_live_vocabulary_holds_no_refusal_this_filter_misses(vocabulary):
    """The pinned set, checked against the build actually being served."""
    dropped = {en for _q, _o, en, _nl in vocabulary if not is_substantive(en)}
    dropped |= {nl for _q, _o, _en, nl in vocabulary if not is_substantive(nl)}
    assert dropped <= REFUSALS, (
        f"filter removes labels this test does not sanction: {sorted(dropped - REFUSALS)}")
    unknown = {en for _q, _o, en, _nl in vocabulary
               if en in REFUSALS and is_substantive(en)}
    assert not unknown, (
        f"refusal labels the filter no longer catches — they will rank as "
        f"resident needs: {sorted(unknown)}. Add them to NON_SUBSTANTIVE.")


def test_english_and_dutch_agree_on_every_option(vocabulary):
    """A label reworded in one language only would otherwise be dropped from the
    figure and kept in the CSV, or vice versa."""
    disagree = [(q, o, en, nl) for q, o, en, nl in vocabulary
                if is_substantive(en) != is_substantive(nl)]
    assert not disagree, f"EN/NL classification differs: {disagree}"


def test_the_barriers_card_and_the_needs_panel_publish_the_same_q8():
    """Two endpoints serve q8; only one applied the filter, so the dashboard was
    six bars and /api/panels/needs was seven. Whatever the rule, it is one rule."""
    s = login()
    dash = s.get(f"{API}/api/dashboard", params={"cohort": "all"}, timeout=20).json()
    needs = s.get(f"{API}/api/panels/needs", params={"cohort": "all"}, timeout=20).json()
    q8 = next(f for f in needs["figures"] if f["key"] == "q8")
    assert ({c["key"] for c in dash["barriers"]["cells"]}
            == {c["key"] for c in q8["cells"]})
    assert dash["barriers"]["denominator"] == q8["denominator"]


def test_no_barrier_option_is_dropped_from_the_barriers_card(vocabulary):
    """q8 asks for a REASON. Every option is a reason, so the card must show the
    whole vocabulary — the denominator counts people who chose one."""
    expected = {str(o) for q, o, _en, _nl in vocabulary if q == 8}
    s = login()
    dash = s.get(f"{API}/api/dashboard", params={"cohort": "all"}, timeout=20).json()
    assert {c["key"] for c in dash["barriers"]["cells"]} == expected
