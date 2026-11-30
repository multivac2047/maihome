"""The two disclosure profiles.

`research` publishes exact, unsuppressed figures for the controller reading
their own respondents locally. `association` is the product a third party
receives. The tests that matter here are not that research is permissive, which
is trivially true, but that the permissive profile cannot be reached by
accident:

  * an unset environment variable yields `association`
  * an unrecognised value is a hard error, never a silent fall-through
  * `association` still refuses to boot on a weakened threshold
  * a research-built cube cannot be served by an association API

The last one is the real hazard. cohort_manifest.publishable is computed at
BUILD time, so a research cube carries "publishable" flags for sub-threshold
cohorts that no amount of runtime strictness can undo.
"""
from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

RUN = [sys.executable, "-c"]


def _in_env(profile: str | None, snippet: str) -> subprocess.CompletedProcess:
    """Import thresholds in a FRESH interpreter. The profile is read at import
    time, so monkeypatching os.environ in-process would not re-derive it."""
    import os
    env = dict(os.environ)
    env.pop("PORTAL_DISCLOSURE_PROFILE", None)
    if profile is not None:
        env["PORTAL_DISCLOSURE_PROFILE"] = profile
    env["PYTHONPATH"] = str(ROOT)
    return subprocess.run(RUN + [snippet], capture_output=True, text=True, env=env)


def test_unset_environment_is_the_safe_profile():
    """The single most important property: forgetting to choose gives you the
    profile that suppresses."""
    r = _in_env(None, "from packages.privacy.thresholds import PROFILE, K_CELL;"
                      "print(PROFILE, K_CELL)")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "association 5"


def test_empty_string_is_also_the_safe_profile():
    r = _in_env("", "from packages.privacy.thresholds import PROFILE; print(PROFILE)")
    assert r.stdout.strip() == "association"


@pytest.mark.parametrize("bad", ["exact", "off", "none", "reseach", "RESEARCH_"])
def test_an_unknown_profile_is_a_hard_error(bad):
    """Never a silent fall-through in either direction. A typo that quietly
    selected `research` would publish exact figures; one that quietly selected
    `association` would hide the controller's own data from them."""
    r = _in_env(bad, "import packages.privacy.thresholds")
    assert r.returncode != 0
    assert "not a known profile" in r.stderr


def test_case_and_whitespace_are_tolerated():
    r = _in_env("  Research \n", "from packages.privacy.thresholds import PROFILE;"
                                 "print(PROFILE)")
    assert r.stdout.strip() == "research"


def test_research_is_exact_and_unsuppressed():
    r = _in_env("research",
                "from packages.privacy.thresholds import "
                "K_CELL, K_HEALTH, COHORT_FLOOR, ROUNDING_BASE, "
                "ZERO_DISCLOSURE_FLOOR, PCT_MIN_DENOM, is_exact;"
                "print(K_CELL, K_HEALTH, COHORT_FLOOR, ROUNDING_BASE,"
                "ZERO_DISCLOSURE_FLOOR, PCT_MIN_DENOM, is_exact())")
    assert r.stdout.strip() == "1 1 1 1 0 1 True"


def test_association_is_not_exact():
    r = _in_env("association",
                "from packages.privacy.thresholds import is_exact, ROUNDING_BASE;"
                "print(is_exact(), ROUNDING_BASE)")
    assert r.stdout.strip() == "False 5"


def test_filter_depth_is_two_in_both_profiles():
    """Depth governs how many filters combine, not how precisely a figure is
    reported, so the research profile gains nothing by raising it and would
    generate thousands of empty cohorts. It also violates the schema's
    cohort_manifest_depth_check, which is how this was caught."""
    for p in (None, "research"):
        r = _in_env(p, "from packages.privacy.thresholds import MAX_FILTER_DEPTH;"
                       "print(MAX_FILTER_DEPTH)")
        assert r.stdout.strip() == "2"


def test_association_still_refuses_a_weakened_threshold():
    """assert_safe() must not have been turned into a no-op for everyone by the
    research early return."""
    r = _in_env("association",
                "import packages.privacy.thresholds as t;"
                "t.K_CELL = 2;"
                "t.assert_safe()")
    assert r.returncode != 0
    assert "below the published-table minimum" in r.stderr


def test_research_boots_and_warns_rather_than_refusing():
    r = _in_env("research",
                "import logging, sys;"
                "logging.basicConfig(stream=sys.stderr);"
                "import packages.privacy.thresholds as t;"
                "t.assert_safe();"
                "print('booted')")
    assert r.returncode == 0
    assert "booted" in r.stdout
    assert "DISCLOSURE PROFILE = research" in r.stderr, (
        "a build serving exact figures must announce itself in the log")


# Herentals holds five people and Kerkrade one, which is the real shape of this
# cohort: most of its postcode areas hold exactly one person. The third area
# stands for the rest of the placed cohort, and it is not padding — without a
# realistic margin the complement rule fires on the five as well ("5 of 6"
# publishes the 1 as surely as naming them), and the test would then pass for
# a reason that has nothing to do with the profile.
_AREA_SNIPPET = """
import sys
sys.path.insert(0, {api!r})
from maihome_api.panels import places_payload
# Invented postcodes and counts. The property under test is the profile's
# suppression behaviour, which does not care whether the places are real --
# and real ones would put the study's own geography in a public repository.
vocab = [("be", "1000", "Alpha", 181.7, 375.7),
         ("be", "2000", "Beta", 228.2, 410.2),
         ("nl", "3000", "Gamma", 297.9, 413.8)]
counts = {{("be", "1000"): 5, ("be", "2000"): 31, ("nl", "3000"): 1}}
out = {{p["pc4"]: p["n"] for p in places_payload(vocab, counts, 37)}}
print(out["1000"], out["3000"])
"""


def test_association_withholds_single_person_areas():
    """The control that replaced the structural ban on a pc4 column.

    portal_agg now stores the four-digit postcode, so the protection has to live
    where the figure is published rather than in the absence of the field. An
    area holding one person must come back with no number at all under the
    association profile — not a rounded one, not a small one.

    See the note on FORBIDDEN_COLUMNS in test_no_leakage.py for why the ban was
    replaced rather than kept.
    """
    api = str(ROOT / "apps" / "api")
    r = _in_env("association", _AREA_SNIPPET.format(api=api))
    assert r.returncode == 0, r.stderr
    published, single = r.stdout.split()
    assert single == "None", (
        f"a one-person postcode area published n={single} under the association "
        f"profile; most areas in this cohort hold exactly one person")
    assert published == "5", f"a five-person area should still publish: {published}"


def test_research_publishes_single_person_areas_exactly():
    """The other direction, so the test above cannot pass by suppressing
    everything. The controller reading their own respondents sees every area."""
    api = str(ROOT / "apps" / "api")
    r = _in_env("research", _AREA_SNIPPET.format(api=api))
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["5", "1"]


# Every question figure carries this caption, so it is the sentence a reader is
# most likely to take as the portal's own account of what its numbers mean. It
# used to be generated unconditionally and told a research build "counts are
# rounded to the nearest 1, groups smaller than 1 are withheld" — vacuous in the
# first clause and false in the second — while /api/meta/methodology told the
# same reader on the same page that nothing is rounded and nothing is withheld.
_NOTE_SNIPPET = """
import sys
sys.path.insert(0, {api!r})
from maihome_api.panels import counts_note
from packages.privacy.thresholds import K_CELL, K_HEALTH
for k in (K_CELL, K_HEALTH):
    print("|".join(counts_note(k)))
"""


def test_research_figure_note_claims_no_rounding_and_no_withholding():
    api = str(ROOT / "apps" / "api")
    r = _in_env("research", _NOTE_SNIPPET.format(api=api))
    assert r.returncode == 0, r.stderr
    for line in r.stdout.strip().splitlines():
        assert "rounded to the nearest" not in line, line
        assert "afgerond op veelvouden" not in line, line
        assert "smaller than" not in line and "kleiner dan" not in line, line
        assert "true count of people" in line and "werkelijk aantal personen" in line
        assert "No group is withheld" in line, line


def test_association_figure_note_still_states_both_controls():
    """The other direction. A note that went quiet under the association profile
    would be a disclosure control the reader is no longer told about."""
    api = str(ROOT / "apps" / "api")
    r = _in_env("association", _NOTE_SNIPPET.format(api=api))
    assert r.returncode == 0, r.stderr
    cell, health = r.stdout.strip().splitlines()
    assert "rounded to the nearest 5" in cell and "Groups smaller than 5" in cell
    assert "rounded to the nearest 5" in health and "Groups smaller than 10" in health


def test_the_note_reads_rounding_and_k_from_different_constants():
    """Under the association profile ROUNDING_BASE and K_CELL are both 5, which
    is how the rounding clause got away with interpolating K_CELL for a whole
    build. Force them apart so the coincidence cannot hide it again."""
    api = str(ROOT / "apps" / "api")
    r = _in_env("association", f"""
import sys
sys.path.insert(0, {api!r})
import packages.privacy.thresholds as t
t.ROUNDING_BASE = 20          # panels binds by value on import, so set it first
from maihome_api.panels import counts_note
print(counts_note(10)[0])
""")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == ("Counts are rounded to the nearest 20. "
                                "Groups smaller than 10 are withheld.")


def test_research_warning_names_the_consequence():
    """The log line is the only thing standing between a research build and
    someone assuming it is the association one, so it has to say what it does."""
    r = _in_env("research",
                "import logging, sys;"
                "logging.basicConfig(stream=sys.stderr);"
                "import packages.privacy.thresholds as t; t.assert_safe()")
    for phrase in ("EXACT", "k=1", "no rounding", "must not be served"):
        assert phrase in r.stderr, f"warning does not mention {phrase!r}"
