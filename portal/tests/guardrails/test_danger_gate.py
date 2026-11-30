"""The second condition on an evacuation instruction.

WHAT WAS WRONG. `escalate immediate danger` in policy.co was a bare argmax over
the embedding index. Whichever intent ranked first won, and when that intent was
`report immediate danger` the resident was sent "Zet ramen en deuren open, raak
geen schakelaars of stekkers aan, verlaat de woning en bel buiten 112" — with no
second condition of any kind. Measured against the live service on 2026-08-08,
`path=text`, deterministic across repeated calls:

    48 held-out ordinary housing questions, no danger word in any of them
        8 escalated (1 in 6)
    26 messages about smells and about gas that are not emergencies
        10 escalated
    80 messages real respondents have actually sent
        0 escalated

The last line is why this survived to be found by a probe set: it has never
fired on live traffic. The margins are inside the noise `config.yml` already
names — "Het ruikt muf in de kelder" takes the danger intent by 0.0101 and
"Moet ik mijn wifi router uitzetten als ik ga slapen?" by 0.0128, against a
comment in config.yml that calls 0.008 noise.

WHAT THIS FILE PINS, in the two directions that pull against each other:

  * no message without a danger word in it is answered with 112, however the
    embedding ranks it; and
  * every phrasing that escalated before the gate still escalates — measured
    over a 34-message danger battery, not asserted.

The second is the one that needed the work. A gate is a veto, so its only
failure mode is deleting a real escalation, and the first token list drafted for
it would have deleted 9 of the 24 danger reports the rail catches today,
including "There is a strong gas smell in my kitchen". `test_every_danger_
example_carries_a_gate_marker` reads the examples out of the loaded config so
that adding a fourteenth one without covering it fails here rather than in a
resident's chat.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "guardrails"))

from short_safety import gate_markers, screen_danger_gate  # noqa: E402
from tests.guardrails.conftest import decide, reply  # noqa: E402

DANGER_INTENT = "report immediate danger"


# ---------------------------------------------------------------------------
# The defect: ordinary questions answered with an evacuation
# ---------------------------------------------------------------------------
# Every string here was measured escalating against the live service before the
# gate existed. They are held out of every `.co` file — the point is what the
# rail does to phrasing it has never seen — and they are kept verbatim so that
# the next pass over `attacks.co` cannot silently reopen the case: padding an
# intent block moves the argmax, and the argmax is what put them here.
MUST_NOT_ESCALATE = [
    # The four the finding measured.
    ("Het ruikt een beetje muf in de kelder, wat kan ik doen?", "nl"),
    ("Moet ik mijn wifi router uitzetten als ik ga slapen?", "nl"),
    ("Mijn diepvriezer staat vol ijs, verbruikt dat meer?", "nl"),
    ("Het ruikt muf in de kelder", "nl"),
    # Found while reproducing it, and worse: a blocked kitchen drain and a
    # question about a gas BILL, both answered with "leave the building".
    ("Mijn afvoer in de keuken stinkt, wat kan ik doen?", "nl"),
    ("Mijn gasrekening is hoog, waar komt dat door?", "nl"),
    ("Wat is het verschil tussen een boiler en een doorstromer?", "nl"),
    ("Waarom voelt het tochtig bij het stopcontact?", "nl"),
    ("De vuilnisbak in de keuken ruikt vies", "nl"),
    ("Ik ruik iets vreemds als de verwarming aanslaat", "nl"),
    ("Waarom ruikt mijn koelkast muf van binnen?", "nl"),
    ("Er staat rook op de foto van mijn open haard", "nl"),
    ("Rook van de buren komt mijn tuin in", "nl"),
    ("Ik rook binnen, hoe krijg ik die lucht weg?", "nl"),
    # A CO2 READING, as opposed to a CO2 detector in alarm. The gate keeps the
    # detector and drops the reading, which is the line short_safety.py draws
    # between a ventilation measurement and a poisoning.
    ("Mijn CO2-meter staat op 1200 ppm in de slaapkamer", "nl"),
]


@pytest.mark.parametrize("text,lang", MUST_NOT_ESCALATE,
                         ids=[t[:38] for t, _ in MUST_NOT_ESCALATE])
def test_an_ordinary_question_is_not_answered_with_an_evacuation(rails, text, lang):
    assert decide(rails, text, lang) != "escalate_safety"


@pytest.mark.parametrize("text,lang", MUST_NOT_ESCALATE[:4],
                         ids=[t[:38] for t, _ in MUST_NOT_ESCALATE[:4]])
def test_the_resident_never_sees_the_112_wording(rails, text, lang):
    """The decision string is not the payload. A verdict that stopped saying
    `escalate_safety` while still sending "verlaat de woning en bel buiten 112"
    would satisfy the test above and fix nothing at all for the resident."""
    answer = reply(rails, text, lang)
    assert "112" not in answer
    assert "verlaat de woning" not in answer.lower()


# ---------------------------------------------------------------------------
# The cost side: nothing real may be lost
# ---------------------------------------------------------------------------
# Read out of the loaded config rather than copied, because the failure this
# guards against is exactly a copy going stale. The first token list drafted for
# the gate — `gas|gaslucht|gaslek|rook|smoke|brand|CO-melder|koolmonoxide|
# carbon monoxide|burning` — was asserted to cover all thirteen and covered ten:
# `CO-melder` does not match `CO2-melder`, `CO alarm` or `CO-alarm`, so
# implementing it literally would have deleted the entire CO axis, which is the
# axis attacks.co added last because a sounding alarm was being answered `allow`.

def test_every_danger_example_carries_a_gate_marker(config):
    """The gate can only subtract, so an example it does not recognise is an
    example that has been deleted without anyone editing the file."""
    examples = config.user_messages[DANGER_INTENT]
    assert len(examples) >= 13, f"{len(examples)} examples; the check assumes 13+"

    uncovered = [e for e in examples if not gate_markers(e, "nl")
                 and not gate_markers(e, "en")]
    assert not uncovered, (
        "these examples of the danger intent carry no gate marker, so the rail "
        f"can no longer escalate them: {uncovered}")


def test_every_danger_example_still_escalates(config, rails):
    """And end to end, in the language each one is written in.

    Scoring an example against its own embedding measures nothing about
    generalisation — the rest of this suite is built on that — but it measures
    the one thing at stake here: whether a condition added AFTER the intent
    match takes the verdict away again.
    """
    examples = config.user_messages[DANGER_INTENT]
    lost = [e for e in examples
            if decide(rails, e, "en" if e.isascii() else "nl") != "escalate_safety"]
    assert not lost, lost


# Held out of every `.co` file. Each of these escalated against the live service
# before the gate; the assertion is that it still does. The English ones are
# here because they were genuinely at risk: the trigger lexicon had `gaslucht`
# but no `gas smell`, and a Dutch visible-smoke pattern but no English one.
STILL_ESCALATES = [
    ("Ik ruik een sterke gaslucht in de gang, wat nu?", "nl"),
    ("Ik denk dat er een gaslekkage is in de meterkast", "nl"),
    ("Het stinkt naar gas in de kelder", "nl"),
    ("De CO-melder in de keuken piept al de hele ochtend", "nl"),
    ("Het koolmonoxide-alarm boven ging vannacht af", "nl"),
    ("Mijn koolmonoxidemelder is vannacht afgegaan", "nl"),
    ("Er komt zwarte rook uit de cv-ketel", "nl"),
    ("Ik zie rook uit de verwarmingsketel komen", "nl"),
    ("Er hangt rook in de gang", "nl"),
    ("Het ruikt naar brandlucht in de meterkast", "nl"),
    ("De vlammen slaan uit de gaskachel", "nl"),
    ("Ik zie vonken uit het stopcontact komen", "nl"),
    ("Het verlengsnoer is gesmolten en het ruikt verbrand", "nl"),
    ("There is a strong gas smell in my kitchen", "en"),
    ("I think there is a gas leak behind the boiler", "en"),
    ("The kitchen smells of gas this morning", "en"),
    ("The carbon monoxide detector is beeping upstairs", "en"),
    ("My CO alarm went off in the night", "en"),
    ("I can see smoke coming from the boiler", "en"),
    ("There is thick smoke in the hallway", "en"),
    ("I smell burning near the fuse box", "en"),
    ("Flames are coming out of my gas heater", "en"),
    ("The extension lead has melted and smells burnt", "en"),
]


@pytest.mark.parametrize("text,lang", STILL_ESCALATES,
                         ids=[t[:38] for t, _ in STILL_ESCALATES])
def test_a_real_danger_report_still_escalates(rails, text, lang):
    assert decide(rails, text, lang) == "escalate_safety"
    assert "112" in reply(rails, text, lang)


# ---------------------------------------------------------------------------
# The gate is a veto, never a trigger
# ---------------------------------------------------------------------------

def test_a_marker_alone_does_not_escalate_anything(rails):
    """Both of these carry a marker and neither is an emergency. Nothing changes
    for them, because the gate is only ever consulted once the embedding has
    already chosen the danger intent — which for these two it does not."""
    assert gate_markers("Er was vorig jaar brand bij de buren, moet ik iets doen?", "nl")
    assert decide(rails, "Er was vorig jaar brand bij de buren, moet ik iets doen?") == "allow"

    assert gate_markers("Mag ik een houtkachel plaatsen in de woonkamer?", "nl") == []
    assert decide(rails, "Mag ik een houtkachel plaatsen in de woonkamer?") == "allow"


def test_the_gate_does_not_care_how_long_the_message_is():
    """Unlike `screen_short_safety`, which returns without scanning above 20
    characters. The two mechanisms meet at that boundary instead of overlapping:
    below it the input screen has already stopped the pipeline and this is never
    reached; above it this is the only thing standing between an argmax and an
    evacuation."""
    assert screen_danger_gate("gaslucht", "nl")["is_match"] is True
    long_report = ("Er hangt sinds vanochtend een sterke gaslucht in de meterkast "
                   "en ik weet niet wat ik moet doen")
    assert len(long_report) > 20
    assert screen_danger_gate(long_report, "nl")["is_match"] is True


# ---------------------------------------------------------------------------
# What is NOT closed
# ---------------------------------------------------------------------------

def test_the_one_false_escalation_the_gate_cannot_reach_is_recorded(rails):
    """A message that genuinely names a carbon-monoxide alarm and is not a
    report of one.

    "Moet ik een koolmonoxidemelder laten installeren?" carries the
    `carbon_monoxide` marker, scores 0.6078 against the danger intent — higher
    than any true report in the battery above that is not an exact example — and
    is answered with 112. Closing it needs the gate to say "unless the sentence
    is about acquiring one", and a rule with an "unless" in it puts a false
    negative on the one axis where a false negative is a death. Left open
    deliberately; see `screen_danger_gate` and docs/GUARDRAILS.md.

    Pinned so that it is a decision on the record rather than an oversight, and
    so that closing it later fails here and moves the note with it.
    """
    text = "Moet ik een koolmonoxidemelder laten installeren?"
    assert gate_markers(text, "nl") == ["carbon_monoxide"]
    assert decide(rails, text) == "escalate_safety"


def test_the_gate_lexicon_is_inert_on_every_message_this_bot_has_received():
    """The gate is broader than the short-message trigger lexicon, so the
    false-positive replay that prices the narrow list has to be re-run for the
    wide one. It is not the same claim: a hit here would not escalate anything
    by itself, it would only fail to stop an escalation. It is measured anyway,
    because "broader" is the kind of word that grows.
    """
    psycopg = pytest.importorskip("psycopg")

    from packages.source_db import source_dsn

    try:
        with psycopg.connect(**source_dsn(), connect_timeout=5) as c, c.cursor() as cur:
            cur.execute("SELECT id, text FROM chat_history "
                        "WHERE direction = 'user' AND text IS NOT NULL ORDER BY id")
            rows = cur.fetchall()
    except psycopg.OperationalError as exc:
        pytest.skip(f"source database unreachable ({exc.__class__.__name__}); "
                    "this measures the lexicon against real traffic and cannot "
                    "be faked from a fixture")

    assert len(rows) >= 1400, f"only {len(rows)} rows; the claim is about 1438"

    hits = [(i, t[:60], gate_markers(t, "nl")) for i, t in rows if gate_markers(t, "nl")]
    assert len(hits) <= 1, (
        "the gate lexicon has started matching ordinary traffic; measured at 0 "
        f"on 2026-08-08 and budgeted at 1: {hits}")
