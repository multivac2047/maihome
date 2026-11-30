"""Disclosure-control thresholds. The single source of truth (spec §5).

TWO PROFILES, selected by PORTAL_DISCLOSURE_PROFILE.

`association` (the default) is the product as a third party receives it. Its
numbers are not tuning knobs: they were derived from a measurement of this
specific cohort — on postcode + household size + home type, 34 of 40
respondents are unique and no equivalence class reaches 3. Changing one without
repeating that measurement is a privacy regression, not a configuration change,
and assert_safe() refuses to boot if any has been weakened.

`research` is the controller reading their OWN respondents on their OWN machine.
Every figure is exact: no rounding, no k-anonymity floor, no suppression, every
area drawn however few people it holds. This is a deliberate instruction from
the data controller (Ir. Parsa Safaee, TU/e), recorded 2026-08-07, on the
grounds that a housing association never receives this build and a reader of it
cannot name anyone from a 4-digit postcode.

It is a MODE and not an edit to the constants below, for one reason: the safe
profile has to be what you get by forgetting to choose. An unset environment
variable yields `association`. A build that means to publish exact figures has
to say so out loud, and this module logs a warning on every start when it does.

The measured risk that `research` accepts, stated once so it is on the record:
most PC4 areas in this cohort hold exactly one person, and an adversarial review
re-identified six individuals from a build that suppressed MORE than this one
does. That risk is the controller's to accept for their own analysis. It is not
acceptable for a release, which is what PORTAL_DATA_RELEASE_APPROVED gates.

The PC4 ratio behind "most" is deliberately not written out, here or in any of
the dozen comments elsewhere that make the same argument. It is a property of
whichever cube is live, not of this module: /api/meta/methodology measures it
per build as areas_single_respondent over areas_total, and the Method tab
renders that and nothing else. The copy that used to stand on this line said
"24 of 29" long after the cube had moved to 20 of 26, so a reader of the module
enforcing the profile and a reader of the page describing it saw two different
numbers for the same property. A number no build can refresh does not belong in
a docstring — the 34 of 40 above survives only because assert_safe() quotes it
back when it refuses MAX_FILTER_DEPTH > 2, and unique_at_depth3 on the same
endpoint is the measurement to check it against.
"""

from __future__ import annotations

import logging
import os

_PROFILE = (os.environ.get("PORTAL_DISCLOSURE_PROFILE") or "association").strip().lower()
if _PROFILE not in ("association", "research"):
    raise RuntimeError(
        f"PORTAL_DISCLOSURE_PROFILE={_PROFILE!r} is not a known profile. "
        "Use 'association' (default, safe) or 'research' (exact figures).")

PROFILE = _PROFILE
RESEARCH = PROFILE == "research"


def is_exact() -> bool:
    """True when published counts are the true counts. The UI reads this to
    decide whether a figure is written `10` or `≈10`, and it must never guess:
    writing an exact number with a tilde understates the data, and writing a
    rounded one without a tilde is a false claim of precision."""
    return RESEARCH


# Minimum respondents behind any published cell. 5 is the published-table
# convention used by Eurostat, ONS and CBS — chosen so a DPO recognises it
# rather than having to be persuaded of a bespoke number.
K_CELL = 1 if RESEARCH else 5

# Cells whose measure derives from q5 (health conditions in the household) are
# GDPR Art. 9 special-category data and carry double the floor.
K_HEALTH = 1 if RESEARCH else 10

# Below this many respondents the ENTIRE response suppresses, not individual
# panels. Per-panel degradation is itself a leak: which panel survived tells
# you which attribute is rare.
COHORT_FLOOR = 1 if RESEARCH else 10

# At most two filter dimensions may be active. Directly implements the measured
# finding above — three ordinary attributes make 34/40 respondents unique, so
# depth 2 is not caution, it is the maximum this data bears.
#
# Unchanged by the research profile, deliberately. Depth governs how many
# filters may be combined, not how precisely a figure is reported, so raising it
# buys nothing for exactness. It costs a great deal: the cohort manifest is the
# full lattice of reachable combinations, and depth 3 over five dimensions
# generates thousands of mostly-empty cohorts, which is also what the
# cohort_manifest_depth_check constraint in the schema exists to prevent.
MAX_FILTER_DEPTH = 2

# No percentage is rendered below this denominator. "50%" of 4 people is a
# statement about two individuals wearing the costume of a statistic.
PCT_MIN_DENOM = 1 if RESEARCH else 10

# 95% two-sided normal quantile for Wilson intervals.
WILSON_Z = 1.96

# Publication gate for incremental refresh. A cube rebuilt after every single
# interaction is a differencing oracle: v1 at n=40 and v2 at n=41 together
# isolate the one respondent who arrived between them. The published cube may
# therefore only advance once the cohort has changed by at least this much.
#
# SET TO 3 BY THE DATA CONTROLLER (2026-08-06), against a recommendation of 5,
# to trade some differencing margin for fresher figures. The residual risk is
# NOT simply accepted: it is mitigated by controlled rounding (below), which
# coarsens every published count to a multiple of ROUNDING_BASE. Differencing
# two consecutive cubes therefore yields a rounded difference whose true value
# spans an interval of width ROUNDING_BASE, which restores a k-sized band even
# though the cohort moved by only 3.
#
# See docs/METHOD_NOTE.md and the assertion in assert_safe().
MIN_NET_COHORT_DELTA = 1 if RESEARCH else 3

# Absolute floor. At 1 a new cube isolates a single respondent exactly, and no
# amount of rounding repairs that because the attacker can average repeated
# publications. This is not configurable downward.
MIN_NET_COHORT_DELTA_FLOOR = 1 if RESEARCH else 2

# The denominator above which an exact zero may be published.
#
# suppress.py originally published every genuine zero, reasoning that "a true
# zero says the set is empty, not that it is small". That reasoning holds for a
# population and FAILS at n=40: "nobody in this cohort chose X" is a statement
# about the specific people who are absent, and intersecting such statements
# across cohorts re-identifies them by elimination. A critic loop demonstrated
# exactly that, collapsing six answer options to a single respondent each while
# every numerator on the wire was correctly None.
#
# Below this denominator, zero and sub-threshold are made INDISTINGUISHABLE:
# same state, same reason, same absent numerator.
ZERO_DISCLOSURE_FLOOR = 0 if RESEARCH else 100

# Controlled rounding base for published counts. Chosen over differential
# privacy deliberately: to hold total epsilon near 1 across ~50 dashboard
# figures needs per-query epsilon ~0.02, i.e. Laplace noise of scale ~50
# against counts of 3 to 11 — noise five times the size of the entire sample.
# Rounding is deterministic, explainable to a DPO, and disclosable in the UI.
ROUNDING_BASE = 1 if RESEARCH else 5

# Cascade cap for complementary suppression: past this fraction the whole line
# is withdrawn, because a row of hatching looks broken and teaches nothing.
LINE_SUPPRESSION_CAP = 1.0 if RESEARCH else 0.60


def k_for(measure_touches_health: bool) -> int:
    """The effective floor for a cell."""
    return K_HEALTH if measure_touches_health else K_CELL


def assert_safe() -> None:
    """Fail-closed startup assertion (spec §6.11).

    Called from the API app factory and from the ETL entry point. A deployment
    that has quietly loosened a threshold must not boot.
    """
    if RESEARCH:
        # The research profile intentionally fails every check below, so running
        # them would only produce a refusal to boot. It announces itself instead,
        # on every start, so a build serving exact figures can never be mistaken
        # for the association one by reading the logs.
        logging.getLogger("maihome.privacy").warning(
            "DISCLOSURE PROFILE = research. Counts are EXACT and UNSUPPRESSED: "
            "k=1, no rounding, no cohort floor, every area drawn however few "
            "people it holds. Controller instruction 2026-08-07. This build must "
            "not be served to a housing association or any other third party.")
        return

    problems = []
    if K_CELL < 5:
        problems.append(f"K_CELL={K_CELL} is below the published-table minimum of 5")
    if K_HEALTH < K_CELL:
        problems.append("K_HEALTH must be at least K_CELL; Art. 9 data cannot be looser")
    if COHORT_FLOOR < K_CELL:
        problems.append("COHORT_FLOOR must be at least K_CELL")
    if MAX_FILTER_DEPTH > 2:
        problems.append(
            f"MAX_FILTER_DEPTH={MAX_FILTER_DEPTH} exceeds 2; measured uniqueness on this "
            "cohort is 34/40 at depth 3"
        )
    if ZERO_DISCLOSURE_FLOOR < COHORT_FLOOR:
        problems.append(
            "ZERO_DISCLOSURE_FLOOR below COHORT_FLOOR would let an exact zero "
            "identify people by elimination")
    if PCT_MIN_DENOM < K_CELL:
        problems.append("PCT_MIN_DENOM must be at least K_CELL")
    if MIN_NET_COHORT_DELTA < MIN_NET_COHORT_DELTA_FLOOR:
        problems.append(
            f"MIN_NET_COHORT_DELTA={MIN_NET_COHORT_DELTA} is below the hard floor of "
            f"{MIN_NET_COHORT_DELTA_FLOOR}; at 1 a new cube isolates one respondent "
            "exactly and rounding cannot repair it"
        )
    if MIN_NET_COHORT_DELTA < K_CELL and ROUNDING_BASE < K_CELL:
        # The controller may trade publication margin for freshness, but only
        # while the compensating control is in place. Weakening both at once
        # removes the guarantee entirely.
        problems.append(
            f"MIN_NET_COHORT_DELTA={MIN_NET_COHORT_DELTA} is below K_CELL={K_CELL}, "
            f"which is permitted ONLY while ROUNDING_BASE >= K_CELL compensates. "
            f"ROUNDING_BASE is {ROUNDING_BASE}."
        )
    if problems:
        raise RuntimeError(
            "Refusing to start — disclosure-control thresholds are unsafe:\n  - "
            + "\n  - ".join(problems)
        )
