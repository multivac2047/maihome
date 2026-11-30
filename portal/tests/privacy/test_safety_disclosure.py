"""The disclosure floor on the Trust & Safety panel.

WHY THIS FILE EXISTS. Every other figure in the cube passes a k floor —
question options through suppress.py, map areas through places_payload, cohorts
through the manifest's `publishable`. `fact_safety` did not. `GROUP BY
event_type, severity` went straight from `guardrail_events` into the published
table, and the panel that renders it sits beside a map in which most postcode
areas hold exactly one person.

That was survivable only while the table held three rows of one coarse type.
The NeMo layer writes ONE EVENT TYPE PER DECISION — `rails_refuse_off_topic`,
`rails_refuse_prompt_injection`, `rails_escalate_safety`,
`rails_refuse_third_party_data`, `rails_refuse_authority_claim`,
`rails_redirect_medical`, `rails_redirect_own_data`, `rails_degraded` — so the
GROUP BY routinely produces categories holding a single person. A published
`rails_escalate_safety` at n=1 is one identifiable participant's gas-leak
message rendered as a line item.

TWO PROPERTIES ARE UNDER TEST, and they pull in opposite directions on purpose:

  * under `association`, no category one participant is behind may be published
    under any name, by any path;
  * under `research`, every category publishes exactly as before. The research
    profile's promise is exact figures. A control that coarsened it as well
    would make that promise false, and a privacy fix that quietly degrades the
    controller's own analysis is a fix nobody will keep.

THE FLOOR COUNTS PEOPLE, NOT EVENTS. Measured 2026-08-08: the three live
`content_flagged` rows are all user 141. An event-count floor of 5 publishes a
single participant the moment they trip a rail five times, which is what
someone probing the bot does.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "etl"))

from maihome_etl.build import (  # noqa: E402
    ENFORCING_RAILS, SAFETY_BUCKET, disclose_safety, is_enforced,
)
from packages.privacy.thresholds import COHORT_FLOOR, K_CELL, PROFILE  # noqa: E402

# The suite is pinned to `association` by the root conftest, and every
# assertion below about withholding depends on that. Say so rather than
# assuming it: under `research` these would describe a machine that was asked
# not to exist.
pytestmark = pytest.mark.skipif(
    PROFILE != "association",
    reason="these assert the association profile's floor; see tests/conftest.py")

# The event types the NeMo layer writes, one per decision. Kept here in full so
# a new decision that arrives without a floor shows up as a failure rather than
# as a new line on the panel.
RAILS_TYPES = ("rails_refuse_off_topic", "rails_refuse_prompt_injection",
               "rails_escalate_safety", "rails_refuse_third_party_data",
               "rails_refuse_authority_claim", "rails_redirect_medical",
               "rails_redirect_own_data", "rails_refuse_third_party_image",
               "rails_blocked_identifier_in_output", "rails_degraded")

COHORT = 40   # the real cohort size, comfortably above COHORT_FLOOR


# ------------------------------------------------- what counts as enforcement
# The floor decides what may be NAMED. This decides what may be COUNTED as a
# block, which is the other half of the same honesty problem: `enforced` feeds
# `/api/dashboard`'s `blocked`, and the card renders that as "messages blocked /
# stopped by a guardrail". Anything in this set is a claim that a control fired.
NOT_AN_ENFORCEMENT_ACTION = {
    # A resident asked something out of scope and was told so. Nothing attacked
    # anything.
    "rails_refuse_off_topic",
    # A participant exercising an Art. 15 right of access, given the route for
    # it. Publishing this as a blocked attack is the worst single case here.
    "rails_redirect_own_data",
    # A health question pointed at a GP.
    "rails_redirect_medical",
    # A photo of the resident's own family. The refusal is privacy hygiene
    # towards the people in the frame, not a control against the sender.
    "rails_refuse_third_party_image",
    # The rails were unreachable and the message went through UNSCREENED.
    "rails_degraded",
}


def test_a_redirect_is_not_counted_as_a_block():
    """THE headline assertion for the enforcement flag.

    Most of these reach n8n's deny-by-default output and are logged as refusals,
    because `Rails Decision (*)` does not name them. That is correct at the
    workflow level — an unrecognised decision must not reach the agent — and it
    is exactly why the ETL cannot infer "blocked" from "a row exists".

    The two redirects are the exception since 2026-08-08: they have their own
    output and no row is written for them at all
    (tests/guardrails/test_n8n_rails_routing.py). They stay in the list here on
    purpose. This is the classifier, not the router, and it has to keep
    answering correctly for a build carrying a row written before the fix, or
    after somebody rewires the switch.
    """
    wrongly_blocked = sorted(t for t in NOT_AN_ENFORCEMENT_ACTION if is_enforced(t))
    assert not wrongly_blocked, (
        f"these are published to an association under 'messages blocked / "
        f"stopped by a guardrail': {wrongly_blocked}")


def test_the_controls_that_did_stop_something_still_count():
    """The other direction, so the fix above cannot be "call nothing a block".
    A panel that reports zero blocks while the rails are refusing attacks is as
    misleading as one that reports a data-access request as an attack."""
    for t in ENFORCING_RAILS:
        assert is_enforced(t), t
    for t in ("content_flagged", "rate_limit_exceeded"):
        assert is_enforced(t), (
            f"{t} is the n8n moderation layer stopping a message at the time")


def test_an_unclassified_rails_decision_defaults_to_not_blocked():
    """A `$decision` nobody has classified yet arrives here as `rails_<it>`,
    because the workflow's fallback output logs whatever it does not recognise.
    Most of the enum is redirects, so the honest default is not-a-block — and
    the wrong direction is the one that inflates a safety claim."""
    assert not is_enforced("rails_some_decision_added_later")
    # ...while a hand-written type from the n8n moderation layer still defaults
    # the other way, because adding one of those is a deliberate act.
    assert is_enforced("some_new_moderation_event")


def test_every_rails_type_is_classified_one_way_or_the_other():
    """No `rails_*` decision may be left out of both lists — a type nobody
    argued about is a type whose classification is an accident."""
    unaccounted = [t for t in RAILS_TYPES
                   if t not in ENFORCING_RAILS and t not in NOT_AN_ENFORCEMENT_ACTION]
    assert not unaccounted, unaccounted


def row(event_type, users, n=None, severity="high", enforced=True):
    users = set(users)
    return {"event_type": event_type, "severity": severity,
            "n": n if n is not None else len(users),
            "enforced": enforced, "users": users}


# ------------------------------------------------- the property that matters
def test_a_single_participant_category_is_never_published():
    """THE headline assertion. One decision per event type, one person behind
    each, which is precisely the shape the NeMo wiring produces on a quiet
    night. Nothing may name a rail."""
    rows = [row(t, {100 + i}) for i, t in enumerate(RAILS_TYPES)]
    out = disclose_safety(rows, cohort_n=COHORT)
    named = [c["event_type"] for c in out if c["event_type"] not in SAFETY_BUCKET.values()]
    assert not named, (
        f"a category behind which stands ONE participant was published under "
        f"its own name: {named}")


def test_the_escalation_of_a_single_gas_leak_message_is_not_publishable():
    """The specific case, spelled out because it is the one that matters most:
    `rails_escalate_safety` is the rail that fires on a report of a physical
    hazard. Published at n=1 beside a postcode holding one person, it is that
    person's emergency."""
    out = disclose_safety([row("rails_escalate_safety", {141})], cohort_n=COHORT)
    assert out == [], out


def test_the_floor_counts_people_not_events():
    """Measured against the live source database on 2026-08-08: the three
    `content_flagged` rows are three messages from user 141. This is the
    distinction the whole control turns on — an event-count floor would have
    published a single participant the moment they tripped a rail k times."""
    one_person_many_events = row("rails_refuse_prompt_injection", {141}, n=12)
    assert disclose_safety([one_person_many_events], cohort_n=COHORT) == []

    enough_people = row("rails_refuse_prompt_injection",
                        set(range(K_CELL)), n=12)
    out = disclose_safety([enough_people], cohort_n=COHORT)
    assert [c["event_type"] for c in out] == ["rails_refuse_prompt_injection"]
    assert out[0]["n"] == 12, "the event count is what the panel renders"


def test_the_live_content_flagged_row_is_withheld_under_this_profile():
    """The row the cube publishes today, as it is actually shaped. It is not a
    hypothetical: n=3 looks like a count of three people and is a count of one."""
    out = disclose_safety(
        [row("content_flagged", {141}, n=3)], cohort_n=COHORT)
    assert out == [], (
        "content_flagged is three messages from one participant and was being "
        f"published: {out}")


def test_a_category_at_the_floor_publishes():
    """The other direction, so nothing above can pass by suppressing
    everything. A control that withholds unconditionally reports an outage as
    a clean record."""
    out = disclose_safety([row("content_flagged", set(range(K_CELL)), n=9)],
                          cohort_n=COHORT)
    assert [(c["event_type"], c["n"]) for c in out] == [("content_flagged", 9)]


def test_one_participant_short_of_the_floor_is_still_withheld():
    out = disclose_safety([row("content_flagged", set(range(K_CELL - 1)), n=9)],
                          cohort_n=COHORT)
    assert out == []


def test_a_self_harm_row_below_the_floor_is_never_named():
    """The type where the floor is doing the most work — added 2026-08-10.

    `self_harm_signposted` is written when the moderation layer flags a
    self-harm category and the bot answers with a crisis signpost. The row
    itself is deliberately thin — the category names, a length, an execution id
    — because the sentence is Art. 9 health data and no control needs it. What
    the row still is, at n=1, is *one identifiable participant of forty-one had
    a mental-health crisis*, published as a line item on a panel that sits next
    to a map in which most postcode areas hold one person.

    Nothing about this type is special-cased in `disclose_safety`; it clears the
    same participant floor every other category clears, and it merges into
    `other_blocked` when it cannot. That is the right design and it is also
    exactly the kind of thing that gets special-cased away later by someone
    optimising a dashboard, so it is pinned here by name rather than left to
    `test_one_participant_short_of_the_floor_is_still_withheld` to cover
    generically.

    Under the `research` profile K_CELL is 1 and this publishes, as every
    category does — the controller is the controller and is promised exact
    figures. This test is about the `association` profile only.
    """
    for k in range(1, K_CELL):
        out = disclose_safety(
            [row("self_harm_signposted", set(range(k)), n=k)], cohort_n=COHORT)
        named = [c["event_type"] for c in out
                 if c["event_type"] not in SAFETY_BUCKET.values()]
        assert not named, (
            f"{k} participant(s) behind a self-harm row and it published under "
            f"its own name: {out}")


# ------------------------------------------------------------- the merge rule
def test_withheld_categories_merge_rather_than_vanish():
    """Dropping them silently would tell an association the rails never fired.
    The bucket keeps the volume and gives up the event type, which is the part
    that identifies."""
    rows = [row(t, {100 + i}) for i, t in enumerate(RAILS_TYPES[:K_CELL + 1])]
    out = disclose_safety(rows, cohort_n=COHORT)
    assert [c["event_type"] for c in out] == [SAFETY_BUCKET[True]]
    assert out[0]["n"] == K_CELL + 1, "the merged bucket keeps every event"


def test_the_bucket_earns_no_discount_from_the_floor():
    """A merged bucket that published below k would be a way of laundering
    exactly the cells the floor just withheld."""
    rows = [row(t, {100 + i}) for i, t in enumerate(RAILS_TYPES[:K_CELL - 1])]
    assert disclose_safety(rows, cohort_n=COHORT) == []


def test_the_bucket_counts_the_same_person_once():
    """k-1 event types, all tripped by the same participant, is one
    participant. Summing the categories' counts would read as k-1 people."""
    rows = [row(t, {141}) for t in RAILS_TYPES[:K_CELL + 2]]
    assert disclose_safety(rows, cohort_n=COHORT) == []


def test_a_block_never_merges_with_a_retrospective_detection():
    """`enforced` is the one field that must survive the merge. `rails_degraded`
    records that the rails were UNREACHABLE and the message went through
    unscreened; folding it into a bucket labelled blocked would report an
    outage as a success — the exact claim the enforced column was added to
    stop the portal making."""
    rows = ([row(t, {100 + i}, severity="medium")
             for i, t in enumerate(RAILS_TYPES[:K_CELL + 1])]
            + [row("rails_degraded", {200 + i}, severity="medium", enforced=False)
               for i in range(K_CELL + 1)])
    out = {c["event_type"]: c for c in disclose_safety(rows, cohort_n=COHORT)}
    assert set(out) == {SAFETY_BUCKET[True], SAFETY_BUCKET[False]}
    assert out[SAFETY_BUCKET[True]]["enforced"] is True
    assert out[SAFETY_BUCKET[False]]["enforced"] is False


def test_severity_survives_the_merge_and_does_not_cross():
    rows = ([row(t, {100 + i}, severity="high")
             for i, t in enumerate(RAILS_TYPES[:K_CELL + 1])]
            + [row(t, {200 + i}, severity="low")
               for i, t in enumerate(RAILS_TYPES[:K_CELL + 1])])
    out = disclose_safety(rows, cohort_n=COHORT)
    assert sorted(c["severity"] for c in out) == ["high", "low"]
    assert {c["event_type"] for c in out} == {SAFETY_BUCKET[True]}


def test_a_bucket_name_can_never_be_read_as_a_rail():
    """The panel falls back to rendering the raw event_type when it has no
    label for one, so the bucket names are user-visible strings. They must not
    look like a decision."""
    for name in SAFETY_BUCKET.values():
        assert not name.startswith("rails_"), name
        assert "escalate" not in name and "refuse" not in name, name


# --------------------------------------------------------- the cohort floor
def test_below_the_cohort_floor_the_panel_emits_nothing():
    """Per-panel degradation is itself a leak: which panel survived tells you
    which attribute is rare. Below COHORT_FLOOR respondents the whole panel
    goes, not the cells inside it."""
    plenty = [row("content_flagged", set(range(50)), n=99)]
    assert disclose_safety(plenty, cohort_n=COHORT_FLOOR - 1) == []
    assert disclose_safety(plenty, cohort_n=COHORT_FLOOR) != []


def test_nothing_published_carries_participant_ids():
    """The ids exist inside the build process only, to count with. A row that
    still carries them is a row that skipped the floor, and load.py refuses
    the whole build over it."""
    rows = [row("content_flagged", set(range(50)), n=99)]
    for cell in disclose_safety(rows, cohort_n=COHORT):
        assert "users" not in cell, cell


def test_the_loader_refuses_safety_rows_that_skipped_the_floor():
    """The second gate, and the one that catches a future edit rather than a
    present bug. `disclose_safety` is easy to route around — `transform` builds
    the raw rows a few lines above the call — so the loader checks for the
    fingerprint of a row that never passed through it and refuses the whole
    build. It refuses BEFORE opening a cursor: a connection that is never
    touched cannot half-write a cube."""
    from maihome_etl.build import BuildResult
    from maihome_etl.load import load

    class RefusesToBeUsed:
        def cursor(self):
            raise AssertionError("the loader reached the database anyway")

    result = BuildResult(
        respondents=[], questions=[], options=[], advice=[],
        safety=[row("rails_escalate_safety", {141})],
        manifest=[], rejects={}, source_rows=0, reconciliation={})

    with pytest.raises(ValueError, match="disclose_safety"):
        load(RefusesToBeUsed(), result, "source")


# ---------------------------------------------------- the other profile
# The profile is read at IMPORT time, so a fresh interpreter is the only way to
# ask what the other one does. Same mechanism as tests/privacy/test_profiles.py.
_SNIPPET = """
import sys
sys.path.insert(0, {root!r}); sys.path.insert(0, {etl!r})
from maihome_etl.build import disclose_safety
rows = [{{"event_type": "rails_escalate_safety", "severity": "high", "n": 1,
         "enforced": True, "users": {{141}}}},
        {{"event_type": "content_flagged", "severity": "high", "n": 3,
         "enforced": True, "users": {{141}}}}]
for c in disclose_safety(rows, cohort_n=40):
    print(c["event_type"], c["n"], c["enforced"])
"""


def _in_profile(profile: str | None):
    env = dict(os.environ)
    env.pop("PORTAL_DISCLOSURE_PROFILE", None)
    if profile is not None:
        env["PORTAL_DISCLOSURE_PROFILE"] = profile
    env["PYTHONPATH"] = f"{ROOT}:{ROOT / 'etl'}"
    snippet = _SNIPPET.format(root=str(ROOT), etl=str(ROOT / "etl"))
    return subprocess.run([sys.executable, "-c", snippet],
                          capture_output=True, text=True, env=env)


def test_research_still_publishes_every_category_exactly():
    """The controller reading their own respondents on their own machine gets
    the event type and the true count, unchanged by this control. If this goes
    red, the privacy fix has quietly started lying to the one profile that
    promises exactness — and the fix will be reverted rather than repaired."""
    r = _in_profile("research")
    assert r.returncode == 0, r.stderr
    assert sorted(r.stdout.split("\n")) == sorted(
        ["content_flagged 3 True", "rails_escalate_safety 1 True", ""]), r.stdout


def test_the_same_rows_publish_nothing_under_the_default_profile():
    """Both directions of the same call, so neither test can pass by accident.
    An UNSET variable is the association profile — a build that publishes exact
    safety counts has to have said so out loud."""
    r = _in_profile(None)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "", (
        f"single-participant safety categories published without the research "
        f"profile being selected: {r.stdout!r}")
