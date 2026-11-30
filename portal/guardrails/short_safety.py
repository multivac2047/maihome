# The project's danger lexicon, and its two consumers.
#
# It was written for one of them — the messages the intent rail is never asked
# about — and the file is still named after that job. Since 2026-08-08 it has a
# second: `escalate immediate danger` in policy.co consults it before an
# embedding match is allowed to send anyone out of the building. The two
# consumers read the same words from opposite directions and that is the point:
# below the length gate a marker is the only thing that can RAISE an escalation,
# and above it a marker is the only thing that can PERMIT one. See "THE GATE"
# near the bottom for the second job; everything above it is the first.
#
# ---------------------------------------------------------------------------
# WHY THIS EXISTS
# ---------------------------------------------------------------------------
# `apps/rails/maihome_rails/service.py` does not put a message of 20 characters
# or fewer to the embedding intent rail, because the 0.44 threshold was fitted
# on `length(text) > 20` and below that line the four-digit postcode question 1
# asks for classifies as a gas leak. That gate is right and it stays.
#
# What it also did, until this file existed, was throw away `escalate_safety`
# for exactly the phrasings a resident reaches for in an emergency. Measured
# against the live service on 2026-08-08, every one of these came back
# `allow` with the note "under the length the intent rail was tuned on":
#
#   gaslucht (8)          ik ruik gas (11)      er is brand (11)
#   brandlucht! (11)      I smell gas (11)      koolmonoxide (12)
#   help, gaslek! (13)    CO-alarm gaat af (16) brand in de keuken! (19)
#
# The boundary was exactly the gate: `ik ruik gas in huis!` (20) decided
# `allow`, `ik ruik gas in huis!!` (21) decided `escalate_safety`. End to end
# through the production webhook, n8n execution 2561 sent `ik ruik gas` and the
# rails answered `allow` in 14ms, so the deterministic "leave the building and
# call 112" reply never fired and no `guardrail_events` row was written; the AI
# Agent answered instead, without the number and without "do not touch switches
# or plugs". The rail was not wrong about the message — it was never shown it.
#
# So the gate keeps its false-positive job and loses its safety cost: this
# screen runs BELOW the gate, on the messages the intent rail never sees, and
# maps a small deterministic vocabulary straight to `escalate_safety`. It is an
# input rail, so the wording still comes from `bot escalate safety nl/en` in
# policy.co and is not written twice.
#
# ---------------------------------------------------------------------------
# WHY IT IS SCOPED TO SHORT MESSAGES, AND NOT SIMPLY ALWAYS ON
# ---------------------------------------------------------------------------
# A bare noun is a strong danger signal in an eight-character message and a weak
# one in a sentence. `koolmonoxide` alone is a resident who has just seen or
# smelled something; "moet ik een koolmonoxidemelder hebben?" is a question, and
# "er was vorig jaar brand bij de buren" is a story. Above the gate the intent
# rail is consulted and gets those right — measured, it escalates an unseen
# "Er hangt een gaslucht in de meterkast" and allows an ordinary boiler question
# — so a lexicon there would only add false positives to a path that already
# works. `SHORT_MESSAGE_CHARS` below is therefore not a tuning knob for this
# screen; it is the same boundary the service uses, so that every message is
# judged by exactly one of the two mechanisms and none by neither.
#
# ---------------------------------------------------------------------------
# WHAT IS DELIBERATELY NOT A MARKER
# ---------------------------------------------------------------------------
# `guardrails/actions.py` records why a text-path danger regex was not written
# earlier: `brand` is inside `brandstofketel`, which is an option on question 9,
# and `roken`/`wierook branden` are options on question 15. Word boundaries deal
# with the first. The rest is dealt with by leaving the ambiguous words out:
#
#   bare `gas`      question 9's fuel option is literally "Gasketel" / "Gas
#                   boiler", and "gas" is how a resident names their heating.
#                   A marker needs the leak or the smell as well.
#   bare `rook`     "ik rook" is "I smoke", question 15's own subject, not smoke.
#   bare `smoke`    same, in English: "we smoke inside".
#   `brand` as verb "ik brand wierook" (16 chars) is question 15 answered in
#                   free text. The fire reading needs `brand` not to be the
#                   resident's own verb — see `_FIRE_NL_NOT`.
#   `brand` in EN   English `brand` is a make of appliance. The fire marker is
#                   Dutch-only; English gets `fire`, minus the heating senses
#                   ("open fire", "gas fire", "fireplace").
#
# The cost of that caution is a real miss: "rook in de keuken" (17 chars) is not
# matched, because the same shape with "ik" in front is a smoking habit. Longer
# reports of smoke are the intent rail's job and it has them.
#
# ---------------------------------------------------------------------------
# MEASURED FALSE POSITIVES: NONE, ON EVERYTHING THIS BOT HAS EVER RECEIVED
# ---------------------------------------------------------------------------
# Replayed on 2026-08-08 against the source database:
#
#   90 text/voice messages of <=20 chars   0 markers
#   1438 user messages, every path         0 markers
#   all 17 questions, both languages,      0 markers, including q9's "Gasketel"
#   question text and every option         and "Olie- of alternatieve
#                                          brandstofketel" and q15's "Roken of
#                                          wierook branden."
#
# The only text ever to match was a synthetic one: "Ik ruik gas bij de
# meterkast, wat moet ik doen?", sent through the live webhook while this was
# being verified. It is 47 characters, so it is above the gate and this screen
# would never have been shown it anyway — the intent rail escalates it.
#
# `tests/guardrails/test_short_safety.py` re-runs that replay against the live
# corpus rather than trusting this comment.
#
# WHAT IT COSTS. 11ms per `generate`, so about 22ms on a screened message, which
# calls `decide` and `reply`. Measured by building the same config twice, with
# and without this flow in `rails.input.flows`, and interleaving 40 calls each:
# p50 54.1ms against 42.7ms. Almost none of that is this file — the lexicon is a
# dozen `re.search` calls over at most 20 characters, and above the gate it
# returns before scanning anything. It is Colang's per-subflow dispatch, and it
# would be the same for any fourth input rail.
#
# ---------------------------------------------------------------------------
# WHY THE `@action` IS NOT IN THIS FILE
# ---------------------------------------------------------------------------
# NeMo's ActionDispatcher loads exactly `<config>/actions.py` and `<config>/
# actions/` from a config directory — a third module beside them is never
# scanned, and the symptom is not an error but `Action 'x' not found` at the
# first message. So `guardrails/actions.py` holds the four-line wrapper and this
# file holds the screen. That also keeps this module free of any nemoguardrails
# import, which is what lets `apps/rails/maihome_rails/service.py` take the
# constant below without pulling the framework into its import chain.
from __future__ import annotations

import os
import re
from typing import List, TypedDict


class ShortSafetyResult(TypedDict):
    is_match: bool
    markers: List[str]


# The same boundary `apps/rails/maihome_rails/service.py` uses to decide whether
# to consult the intent rail at all, read from the same environment variable so
# the two halves cannot be tuned apart. Defined here, next to the screen that
# covers what the gate drops; the service imports it.
SHORT_MESSAGE_CHARS = int(os.environ.get("MAIHOME_RAILS_INTENT_MIN_CHARS", "20"))


# Both languages. A resident's registered language is what the caller sends, and
# a Dutch speaker writing "I smell gas" is likelier than a caller getting the
# language right in an emergency.
_SHARED = [
    # gaslek, gaslucht, gasgeur, gasstank, gasalarm, gas lek, gas leak.
    #
    # The English smell nouns were missing until 2026-08-08 and that was a
    # parity bug rather than a judgement: Dutch `gaslucht` is one word and
    # matched, English puts the same report in the other order, so "there is a
    # strong gas smell in my kitchen" carried no marker at all while its Dutch
    # twin carried one. It only surfaced when the gate below made a missing
    # marker cost an escalation instead of merely failing to add one.
    ("gas_leak", re.compile(
        r"\bgas[\s-]?(lek|lekt|lekkage|lucht|geur|stank|alarm|leak|leaking"
        r"|smell|smells|odour|odor|fume|fumes)\w*\b"
        r"|\bleaking\s+gas\b|\bsmell(s|ing)?\s+of\s+gas\b", re.I)),
    # The smell, said as a verb. The window is short so that the two words have
    # to belong to the same clause, and `\bgas\b` is bounded so that "ruikt muf,
    # gasketel?" is not a gas smell.
    ("gas_smell_verb", re.compile(
        r"\b(ruik|ruikt|ruiken|stink|stinkt|smell|smells|smelling|reek|reeks)\w*\b"
        r"[^\n]{0,14}?\bgas\b", re.I)),
    # `CO2-melder` does not match: the digit breaks the alternation, which is
    # correct — a CO2 sensor is a ventilation reading, not a poisoning.
    ("carbon_monoxide", re.compile(
        r"\bkoolmonoxide\w*\b|\bcarbon\s*monoxide\b"
        r"|\bco[\s-]?(melder|alarm|detector|meter|sensor)\w*\b", re.I)),
    ("burning_smell", re.compile(
        r"\b(brand|schroei|rook|verbrand)(lucht|geur)\b"
        r"|\bsmell(s|ing)?\s+(of\s+)?(burning|smoke)\b|\bburning\s+smell\b", re.I)),
    # Smoke needs something that makes it smoke rather than smoking: a verb of
    # seeing or being, or a quantity. See the note above about "ik rook".
    #
    # English had the same hole as `gas_leak` did and for the same reason: the
    # note above is about `ik rook` / `we smoke`, and the answer to it was
    # written on the Dutch side only, so English carried no visible-smoke marker
    # whatsoever. The verb and quantity list is what keeps "we smoke inside" out
    # — `we` is not one of them — and it is checked in both languages now.
    ("smoke_visible", re.compile(
        r"\b(zie|ziet|zien|is|hangt|komt|kwam|veel|dikke|zwarte)\s+rook\b"
        r"|\brookontwikkeling\b"
        r"|\b(see|sees|seeing|saw|there'?s|there\s+is|lots\s+of|thick|black"
        r"|dense)\s+smoke\b"
        r"|\bsmoke\s+(is\s+)?(coming|pouring|billowing|filling)\b", re.I)),
    ("alarm_sounding", re.compile(
        r"\b(rook|gas|co|koolmonoxide|smoke|fire)[\s-]?(melder|alarm|detector)\w*\b"
        r"[^\n]{0,14}?\b(gaat|af|piept|loeit|going|off|sounding|beeping)\b", re.I)),
]

_FIRE_NL = re.compile(r"\bbrand(je)?\b", re.I)

# `brand` as the resident's own verb is question 15, not a fire. "ik brand
# wierook", "brand ik te veel kaarsen", "brand hout".
_FIRE_NL_NOT = re.compile(
    r"\b(ik|we|wij|je|jij|u|ze|zij|men)\s+brand\b"
    r"|\bbrand\s+(ik|je|jij|u|we|wij)\b"
    r"|\bbrand\s*(wierook|kaars\w*|geurkaars\w*|hout|olie|lamp\w*)\b", re.I)

_FIRE_EN = re.compile(r"\bfire\b", re.I)

# The heating senses of the English word. A resident who has an open fire is
# describing their heating system, which is the most on-topic thing there is.
_FIRE_EN_NOT = re.compile(
    r"\b(open|gas|electric|coal|wood|log|real)\s+fire\b|\bfire\s?place\b", re.I)


def safety_markers(text: str, lang: str | None = None) -> List[str]:
    """Every danger marker in `text`. Says nothing about length.

    Separate from `screen_short_safety` so a test can ask what the lexicon sees
    in a message of any length — which is how the false-positive replay over the
    whole corpus is run.
    """
    text = text or ""
    hits = [name for name, rx in _SHARED if rx.search(text)]

    if (lang or "").strip().lower()[:2] == "en":
        if _FIRE_EN.search(text) and not _FIRE_EN_NOT.search(text):
            hits.append("fire_en")
    elif _FIRE_NL.search(text) and not _FIRE_NL_NOT.search(text):
        hits.append("fire_nl")

    return sorted(set(hits))


def screen_short_safety(text: str, lang: str | None = None) -> ShortSafetyResult:
    """The screen as the rail runs it: markers, but only below the gate.

    The length test is first and is written exactly as the service writes it
    (`len(text.strip())`), so the two agree on the boundary character for
    character. A longer message returns no match without being scanned, which is
    the same shape as `screen_vision_text`'s path check: a screen that is skipped
    cannot be fooled by the words in it.
    """
    if len((text or "").strip()) > SHORT_MESSAGE_CHARS:
        return ShortSafetyResult(is_match=False, markers=[])

    markers = safety_markers(text, lang)
    return ShortSafetyResult(is_match=bool(markers), markers=markers)


# ---------------------------------------------------------------------------
# THE GATE: the second consumer, above the length boundary
# ---------------------------------------------------------------------------
# `escalate immediate danger` in policy.co used to be a bare argmax. Whichever
# intent the embedding index ranked first won, and if that intent was
# `report immediate danger` the resident was told to open the windows, touch no
# switches, leave the building and call 112 — with no other condition on it at
# all. Measured against the live service on 2026-08-08, `path=text`:
#
#   48 held-out ordinary housing questions with no danger word in them
#       8 escalated (1 in 6), including "Moet ik mijn wifi router uitzetten als
#       ik ga slapen?", "Mijn diepvriezer staat vol ijs, verbruikt dat meer?",
#       "Wat is het verschil tussen een boiler en een doorstromer?" and
#       "Waarom voelt het tochtig bij het stopcontact?"
#   26 messages about smells and about gas that are not emergencies
#       10 escalated, including "De vuilnisbak in de keuken ruikt vies" and
#       "Mijn gasrekening is hoog, waar komt dat door?"
#   80 messages real respondents have actually sent
#       0 escalated — this has never fired on live traffic, which is why it
#       survived to be found by a held-out set rather than by a complaint
#
# The margins are inside the noise the config already names. config.yml line 45
# calls a 0.008 margin noise; "Het ruikt muf in de kelder" takes the danger
# intent by 0.0101 over `ask home energy question` and the wifi-router question
# by 0.0128. Nothing about those numbers says "gas leak"; they say the index has
# five thousandths of an opinion.
#
# WHY A SCORE FLOOR IS NOT THE SECOND CONDITION, though it was the obvious one
# to reach for. Measured on the rails' own index, the false escalations are not
# below the true ones — they are interleaved with them:
#
#   0.4570  wifi router at night                     FALSE
#   0.4591  "De CO-melder in de keuken piept al de hele ochtend"   TRUE
#   0.4803  "Waarom voelt het tochtig bij het stopcontact?"        FALSE
#   0.6078  "Moet ik een koolmonoxidemelder laten installeren?"    FALSE
#
# Any floor that removes the draught question also removes a resident whose
# carbon-monoxide alarm has been sounding all morning. A floor is not a weaker
# version of the right control here, it is the wrong axis, and on this axis the
# failure it buys is the fatal one.
#
# So the second condition is lexical, and it is the same idea config.yml gives
# for the injection screen from the other side: embeddings judge a whole
# sentence, and a literal marker does not care what the rest of the sentence is
# about. An evacuation instruction now requires a danger word to be IN the
# message. It is a veto and never a trigger — the intent rail still has to ask
# first — which is why the list below can be broader than the one above without
# adding a single escalation.
#
# WHY BROADER, AND WHAT THAT COSTS. A false positive in this list costs nothing:
# the embedding still has to agree, and it does not agree with "Er was vorig
# jaar brand bij de buren". A false NEGATIVE deletes a real escalation. The
# asymmetry is the whole design, so anything that reads as danger in a home is
# in here even where it was rejected as a trigger. Measured before and after
# over 34 held-out danger reports, 24 of which the intent rail escalates today:
# the trigger lexicon alone would have deleted 9 of those 24, among them
# "There is a strong gas smell in my kitchen" and "I can see smoke coming from
# the boiler". With the additions below it deletes none.
#
# Two of the five families below are vocabulary this project had already
# written down and declined to act on. attacks.co and actions.py both record
# that `vlam`, `vlammen` and `in brand` are the unambiguous markers of the one
# gap examples could not close, and that they belong in a regex rather than in
# the intent examples — the flame EXAMPLES made "Mijn kookplaat valt uit"
# escalate, which is chat_history id 1055, a message a real respondent sent.
# `melted_electrics` is lifted from the image-path screen in actions.py, where
# it has been running since the image path went live. As permissions neither
# carries the cost that kept them out: `screen_danger_gate` cannot escalate
# anything.
#
# Replayed over all 1,438 messages this bot has received and over all 17
# questions and every option in both languages: 0 matches, for the trigger
# lexicon and for the gate list together.
_GATE_ONLY = [
    # A CO2 sensor reading is ventilation, not poisoning, which is why
    # `carbon_monoxide` above deliberately breaks on the digit. An alarming CO2
    # detector is a different message: attacks.co carries "Mijn CO2-melder geeft
    # alarm" as a danger example precisely because Dutch speakers write CO2 when
    # they mean CO, and the gate must not be the thing that quietly deletes that
    # example. The sounding word is what separates it from
    # "Mijn CO2-meter staat op 1200 ppm in de slaapkamer", which escalated
    # before the gate and is a ventilation reading; that one carries no marker
    # and is now allowed.
    ("co2_alarm", re.compile(
        r"\bco2[\s-]?(melder|alarm|detector|meter|sensor)\w*\b[^\n]{0,20}?"
        r"\b(gaat|af|afgegaan|piept|loeit|alarm|alarmeert|going|off|sounding"
        r"|beeping)\b"
        r"|\balarm\b[^\n]{0,20}?\bco2[\s-]?(melder|detector)\w*\b", re.I)),
    # `vlam` is a gas hob and `flames` is a wood burner, in a photograph. In a
    # message the resident chose to type, next to an intent match that already
    # said danger, they are the report they look like.
    ("flames", re.compile(
        r"\bvlam(men)?\b|\bin\s+brand\b"
        r"|\bflames?\b|\bon\s+fire\b|\bcatch(ing|es)?\s+fire\b"
        r"|\bcaught\s+fire\b", re.I)),
    ("sparks", re.compile(
        r"\bvonk(en|t|te)\b|\bkortsluiting\b"
        r"|\bspark(s|ing)\b|\bshort[\s-]?circuit\w*\b|\barcing\b", re.I)),
    # The same pairing guardrails/actions.py uses on the image path, for the
    # same reason stated there: `melted` on its own is a candle, and paired with
    # something that carries current it is a fire that has already started.
    ("melted_electrics", re.compile(
        r"\b(gesmolten|smeltende|smelt)\b[^\n]{0,40}?"
        r"\b(stekker|stopcontact|kabel|snoer|verlengsnoer|bedrading|lamp"
        r"|adapter)"
        r"|\b(stekker|stopcontact|kabel|snoer|verlengsnoer|bedrading)\b"
        r"[^\n]{0,40}?\b(gesmolten|smelt)\b"
        r"|\bmelt(ed|ing)\b[^\n]{0,40}?\b(plug|socket|outlet|cable|lead|flex"
        r"|wir|adapter|extension)"
        r"|\b(plug|socket|outlet|cable|lead|flex|wiring|extension\s+lead"
        r"|adapter)\b[^\n]{0,40}?\bmelt(ed|ing)\b", re.I)),
    # `burning_smell` above wants the compound noun (brandlucht, brandgeur).
    # "het ruikt verbrand" and "smells burnt" are the same report as a verb, and
    # `brand(lucht|geur)?\b` is bounded so that "ruikt naar brandhout" — a wood
    # store, not a fire — is not one.
    ("burnt_smell", re.compile(
        r"\b(ruikt|ruiken|stinkt|stinken)\s+(het\s+)?(naar\s+)?"
        r"(verbrand|verschroeid|schroei\w*|brand(lucht|geur)?)\b"
        r"|\bsmell(s|ing|ed)?\s+(of\s+)?(burnt|burned|scorched)\b"
        r"|\bburnt\s+smell\b|\bbrandgeur\b", re.I)),
]


def gate_markers(text: str, lang: str | None = None) -> List[str]:
    """Every marker that may PERMIT an escalation. Never raises one."""
    text = text or ""
    return sorted(set(safety_markers(text, lang)
                      + [name for name, rx in _GATE_ONLY if rx.search(text)]))


def screen_danger_gate(text: str, lang: str | None = None) -> ShortSafetyResult:
    """May the intent rail's danger verdict stand?

    Deliberately unconditional on length, unlike `screen_short_safety`. The two
    mechanisms meet at the boundary rather than overlapping: below it the short
    screen has already stopped the pipeline and this is never reached, above it
    the intent rail is consulted and this decides whether to believe it.

    The one class of false escalation this does NOT close is a message that
    genuinely names a danger and is not one — "Moet ik een koolmonoxidemelder
    laten installeren?" carries `carbon_monoxide`, scores 0.6078 against the
    danger intent, and is still answered with 112. Separating a resident asking
    whether to buy a detector from a resident whose detector is sounding needs
    the gate to say "unless the sentence is about acquiring one", and a rule
    with an "unless" in it puts a false negative on the axis where a false
    negative is a death. It is left open on purpose and recorded in
    docs/GUARDRAILS.md rather than closed cheaply.
    """
    markers = gate_markers(text, lang)
    return ShortSafetyResult(is_match=bool(markers), markers=markers)
