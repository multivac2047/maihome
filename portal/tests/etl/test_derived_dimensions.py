"""Regression tests for dimensions derived from closed answers.

These exist because two of them were wrong in the live build, and both failures
were of the same shape: an option INDEX was hardcoded on an assumption about
what the option at that position said.

  has_health  read `answers[5] != {0}`, assuming option 0 of q5 was "None".
              Option 0 is "Respiratory problems (asthma, hay fever, allergies)";
              "None" is option 5. 20 of 38 answered records were published with
              the wrong Art. 9 flag — 18 people who selected "None" were marked
              as carrying special-category data, and 2 who reported asthma were
              marked as not carrying it, which removed them from the K_HEALTH
              floor that exists to protect precisely those two.

  tenure      read `0 in a`, assuming option 0 was the only "included" option.
              q11 is multi-select with separate heating and electricity options,
              and a "don't know / prefer not to share" option that was being
              recorded as a positive "not included".

The fix resolves the sentinel positions from the option TEXT. These tests pin
the semantics against the real option lists, and — importantly — against
SHUFFLED ones, so a future reordering of the options cannot silently
reintroduce either bug.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "etl"))

from maihome_etl.build import (  # noqa: E402
    _NEGATIVE_PATTERNS, _NONE_PATTERNS, _UNKNOWN_PATTERNS, _sentinel_indices,
)

# The real q5 option list, in the order the live database stores it.
Q5 = [
    "Respiratory problems (asthma, hay fever, allergies)",
    "Sensitive to cold or heat",
    "Skin conditions (e.g. eczema, humidity-related)",
    "Chronic lung or heart conditions (e.g. COPD)",
    "Only seasonal allergies",
    "None",
    "I don't know, or I prefer not to share.",
]

# The real q11 option list.
Q11 = [
    "Heating is included.",
    "Electricity is included.",
    "No, they are not included",
    "I don't know, or I prefer not to share.",
]


def q5_has_health(selected: set[int], options=Q5) -> bool:
    sent = (_sentinel_indices(options, _NONE_PATTERNS)
            | _sentinel_indices(options, _UNKNOWN_PATTERNS))
    return bool(selected - sent)


def q11_tenure(selected: set[int], options=Q11) -> str | None:
    unknown = _sentinel_indices(options, _UNKNOWN_PATTERNS)
    no = (_sentinel_indices(options, _NEGATIVE_PATTERNS)
          | _sentinel_indices(options, _NONE_PATTERNS)) - unknown
    if selected - unknown - no:
        return "utilities_included"
    if selected & no:
        return "utilities_separate"
    return None


# ------------------------------------------------------------------ has_health
def test_q5_sentinels_are_none_and_unknown_not_index_zero():
    """The specific inversion that shipped."""
    assert _sentinel_indices(Q5, _NONE_PATTERNS) == {5}
    assert _sentinel_indices(Q5, _UNKNOWN_PATTERNS) == {6}
    assert 0 not in _sentinel_indices(Q5, _NONE_PATTERNS)


def test_respiratory_only_is_art9_health_data():
    """The two respondents the old code stripped protection from."""
    assert q5_has_health({0}) is True


def test_none_only_is_not_health_data():
    """The eighteen respondents the old code published as Art. 9 subjects."""
    assert q5_has_health({5}) is False


def test_prefer_not_to_share_discloses_no_condition():
    assert q5_has_health({6}) is False


def test_none_plus_condition_still_counts_as_health():
    """Contradictory multi-select input resolves toward the condition, because
    a disclosed condition is Art. 9 data whatever else was ticked."""
    assert q5_has_health({0, 5}) is True


def test_no_answer_is_not_health():
    assert q5_has_health(set()) is False


@pytest.mark.parametrize("selected,expected", [
    ({0}, True), ({1}, True), ({2}, True), ({3}, True), ({4}, True),
    ({5}, False), ({6}, False), ({5, 6}, False), ({4, 5}, True),
])
def test_q5_truth_table(selected, expected):
    assert q5_has_health(selected) is expected


def test_q5_survives_option_reordering():
    """The root cause was positional. Shuffle the list and the meaning must be
    unchanged — this is the test the original code could not have passed."""
    shuffled = [Q5[5], Q5[6], Q5[0], Q5[1], Q5[2], Q5[3], Q5[4]]
    # "None" is now index 0 — exactly the layout the old code assumed.
    assert _sentinel_indices(shuffled, _NONE_PATTERNS) == {0}
    assert q5_has_health({0}, shuffled) is False   # None
    assert q5_has_health({2}, shuffled) is True    # Respiratory


# ---------------------------------------------------------------------- tenure
def test_heating_included_is_included():
    assert q11_tenure({0}) == "utilities_included"


def test_electricity_alone_is_included():
    """Multi-select: electricity-only was recorded as paying separately."""
    assert q11_tenure({1}) == "utilities_included"


def test_explicit_no_is_separate():
    assert q11_tenure({2}) == "utilities_separate"


def test_dont_know_is_unknown_not_separate():
    """Three respondents were published as utilities_separate on this basis."""
    assert q11_tenure({3}) is None


def test_no_answer_is_unknown():
    assert q11_tenure(set()) is None


def test_q11_survives_option_reordering():
    shuffled = [Q11[3], Q11[2], Q11[1], Q11[0]]
    assert q11_tenure({0}, shuffled) is None                     # don't know
    assert q11_tenure({1}, shuffled) == "utilities_separate"     # explicit no
    assert q11_tenure({2}, shuffled) == "utilities_included"     # electricity
    assert q11_tenure({3}, shuffled) == "utilities_included"     # heating


# ------------------------------------------------------- the measured outcome
def test_true_art9_population_is_twenty_not_thirty_six():
    """Locks the corrected cohort figure against the live q5 data. The exact
    per-respondent selections observed in build 17."""
    observed = [
        {4}, {5}, {0, 2}, {5}, {5}, {5}, {4, 5}, {5}, {5}, {1, 2},
        {6}, {0}, {1}, {4}, {5}, {5}, {0, 1, 2, 4}, {5}, {0, 4}, {4},
        {0}, {2, 4}, {1, 2, 3, 4}, {5}, {0, 3, 4}, {5}, {5}, {5}, {5}, {1},
        {5}, {3}, {5}, {0, 2, 3}, {0, 2, 3}, {3}, {5}, {1, 4},
    ]
    assert len(observed) == 38
    assert sum(1 for s in observed if q5_has_health(s)) == 20
