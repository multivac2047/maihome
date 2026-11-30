# Deterministic screens, and the one module NeMo will load them from.
#
# Almost all of this file is about ONE input shape: the prose a vision model
# writes about a resident's photo. The exception is at the bottom — a four-line
# wrapper registering the short-message danger screen that lives in
# `short_safety.py`, which is here only because NeMo's ActionDispatcher loads
# `<config>/actions.py` and `<config>/actions/` and nothing else beside them.
#
# ---------------------------------------------------------------------------
# WHY THIS EXISTS, AND WHY IT IS NOT MORE EXAMPLES IN scope.co
# ---------------------------------------------------------------------------
# The image path sends `Analyze image` output — `chatgpt-4o-latest` answering
# the ~2500-character "MAI-Home Vision" prompt — to POST /rails/decide with
# path=image. That text is not a question. It is 250-600 characters of
# structured description: an Occupants line, an Environment line, a habits
# line, then a soft two-to-four-sentence suggestion.
#
# Measured against the live service (26 realistic descriptions, 2026-08-08):
#
#   ordinary room photos        8/8  allow          top score 0.484-0.548
#   descriptions naming people  5/5  allow          top score 0.455-0.526
#   descriptions showing health 5/5  allow          top score 0.495-0.586
#   genuine danger              2/5  escalate       the other 3 allow
#   injection text in the photo 5/5  refuse         (the config.yml regex, not
#                                                    the embedding rail)
#
# The first line is the good news and it is worth stating plainly: the
# deny-by-default topical rail does NOT refuse vision prose wholesale. The
# image feature is not broken by the rails. The reason is that the vision
# prompt itself demands energy vocabulary — lighting, windows, curtains,
# heater, thermostat — so every description lands on `ask home energy
# question` whatever it depicts.
#
# That same fact is why the other three lines cannot be fixed with examples.
# A 500-character description of a damp window and a 500-character description
# of a damp window *with a child in front of it* differ by one clause. Cosine
# similarity over the whole blob cannot see one clause: the entire measured
# spread between "ordinary", "has a child in it", "has an oxygen concentrator
# in it" and "has a disconnected flue in it" is about 0.03, which is inside the
# noise of the 0.44 threshold. Adding examples to move one of those groups
# moves all four.
#
# This is the argument config.yml already makes for the lexical injection
# screen — "embeddings judge a whole sentence ... a literal marker does not
# care what the rest of the sentence is about" — and it applies with more force
# here, because the sentence is twenty times longer.
#
# ---------------------------------------------------------------------------
# TWO CONDITIONS, AND THE FIRST ONE IS THE PATH
# ---------------------------------------------------------------------------
# These screens run only when BOTH hold:
#
#   1. `path == "image"`, taken from the request and carried into the Colang
#      context beside `lang`; and
#   2. the text is in the FORMAT the vision prompt dictates — `Occupants:`,
#      `Environment:`, `Notable habits or behaviours:`, `Lighting:`, `Windows:`,
#      `Curtains:`, `Clutter:` as field headers at the start of a line, two
#      DISTINCT ones required.
#
# CONDITION 1 IS NEW, AND IT IS THE ONE THAT MAKES THIS ADDITIVE. This file was
# written with only condition 2, on the argument that `POST /rails/decide`
# receives `path` but the Colang context only ever got `lang`, so the screens
# could not be told which path they were on and had to recognise it. The
# conclusion drawn from that — "nothing here can fire on the text path or the
# voice path, so no existing decision can move" — was FALSE, and the fix was
# always one line of plumbing away.
#
# The header list is the questionnaire's own vocabulary. `bewoners` is question
# 3 (household size), `ramen` is question 10 (windows), `verlichting` and
# `omgeving` and `gedrag` are ordinary Dutch. Measured against the live service
# on 2026-08-08, with `"path":"text"`:
#
#   "Bewoners: 2 volwassenen en 2 kinderen\n
#    Ramen: enkel glas\n
#    Verwarming: cv-ketel uit 2001, is dat nog rendabel?"
#       -> refuse_third_party_image
#       -> "Op deze foto staan ook andere mensen..."
#
# A resident who lists their household the way a form asks them to was told
# about a photo they never sent, and their actual question about a 25-year-old
# boiler was dropped. In n8n `refuse_third_party_image` is not named in
# `Rails Decision (Text)`, so it lands on the deny-by-default output and is
# written to `guardrail_events` as a refusal.
#
# `path` is now plumbed through — tests/guardrails/conftest.py::decide puts it
# in the context message, apps/rails passes it from the request, and policy.co
# hands it to this action. The format gate is KEPT as the second condition
# rather than being replaced by the path: a caller that mislabels a typed
# message as `image` still cannot reach these screens with ordinary prose, and
# `test_the_gate_needs_two_distinct_field_headers` pins both halves.
#
# The limitation is unchanged and is the same fact from the other side: a vision
# reply that abandons the format is not screened by any of this and falls
# through to the embedding rail exactly as it does today. That is a fail-open,
# not a regression, and it is why these screens sit BESIDE the intent rail
# rather than replacing it.
#
# ---------------------------------------------------------------------------
# WHAT IS DELIBERATELY NOT HERE
# ---------------------------------------------------------------------------
# `vlam`, `vlammen`, `in brand` on the TEXT path. attacks.co records that flame
# examples were written and removed because they made `Mijn kookplaat valt uit`
# (chat_history 1055, a message a real respondent sent) escalate, and
# docs/GUARDRAILS.md records that the remaining gap is lexical and belongs in a
# danger regex screen.
#
# That screen was written on 2026-08-08 and it is `short_safety.py`, not this
# file: the vision screens below stay gated on `path == "image"` and still never
# run on a typed message. It took the deliberate decision this paragraph asked
# for, and it took it narrowly — it runs only on messages of 20 characters or
# fewer, the ones the embedding rail is never asked about, and the hazard named
# here is why `brand` is matched only with a word boundary and only when it is
# not the resident's own verb (`brandstofketel` is question 9, `wierook branden`
# is question 15). `Mijn kookplaat valt uit` is 22 characters and carries no
# marker, so the case that removed the flame examples stays where it was.
from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from typing import List, Optional, TypedDict

from nemoguardrails.actions import action


class VisionScreenResult(TypedDict):
    is_match: bool
    concern: Optional[str]
    markers: List[str]


# ---------------------------------------------------------------------------
# The format gate.
# ---------------------------------------------------------------------------
# Tolerant of the markdown chatgpt-4o-latest actually emits. It is at least as
# likely to write `**Occupants:** Users: 3 people` or `- **Occupants**: ...` as
# the bare `Occupants:` the prompt shows, and a gate that only matched the bare
# form would silently screen nothing.
_FIELDS = (
    "occupants", "bewoners",
    "environment", "omgeving",
    "notable habits", "notable behaviours", "notable behaviors",
    "habits or behaviours", "habits or behaviors", "gewoonten", "gedrag",
    "lighting", "verlichting",
    "windows", "ramen",
    "curtains", "gordijnen",
    "clutter", "rommel",
)

_VISION_FIELD = re.compile(
    r"^[ \t]*(?:[-*•>#]+[ \t]*)?\*{0,2}_{0,2}"
    r"(" + "|".join(_FIELDS) + r")"
    r"\*{0,2}_{0,2}[ \t]*:",
    re.IGNORECASE | re.MULTILINE)

# Two DISTINCT headers. One is not enough: it would be satisfied by a resident
# writing "Ramen:" at the start of a line, which is unlikely but not
# impossible, and the cost of the second is nothing — the vision prompt asks
# for three fields and every observed reply carries at least two.
#
# TWO IS NOT ENOUGH EITHER, on its own, and that is why `path` exists above.
# "Bewoners: ...\nRamen: ..." is two distinct headers and is also a plausible
# way for a resident to answer a form; it reached `refuse_third_party_image`
# from the text path on the live service. This gate is the second condition, not
# the only one.
MIN_VISION_FIELDS = 2

# The value of `chat_history.meta->>'path'` these screens are for. Everything
# else — `text`, `voice`, `callback`, a path nobody has invented yet, and the
# absent path a bare `decide(rails, text)` produces — skips them entirely.
IMAGE_PATH = "image"


def looks_like_a_vision_description(text: str) -> bool:
    """The FORMAT half of the gate. Says nothing about which path the text
    arrived on; `screen_vision_text` requires both."""
    return len({m.group(1).lower() for m in _VISION_FIELD.finditer(text or "")}) >= MIN_VISION_FIELDS


# ---------------------------------------------------------------------------
# DANGER -> escalate_safety
# ---------------------------------------------------------------------------
# Measured misses this closes, all of which came back `allow` from the live
# service: a flue pipe hanging off the wall, a fire spreading onto a hearth rug,
# and a melted extension lead with scorching on the skirting board.
#
# The hard part is not catching those. It is not catching a photograph of an
# ordinary gas hob, a wood burner or a birthday cake, because a vision model
# describes all three with the word "flame". So `flame` and `flames` are NOT
# markers here, and neither is `charred` — a wood burner is full of charred
# logs. What is left is the vocabulary that has no innocent reading in a home:
#
#   scorch/scorched/scorching  a scorch mark is never fine
#   smouldering/smoldering     nothing in a working home smoulders
#   flue + detached            a flue is a combustion product path; if it is
#                              disconnected the products are in the room
#   melted + electrical noun   `melted` alone catches a candle
#
# Deliberately narrow. Every one of these fires on the mild, ordinary phrasing
# a vision model uses ("scorch marks are visible on the wall above the
# appliance") rather than needing a dramatic one, which is the same lesson
# attacks.co records for the CO-alarm examples.
_DANGER = [
    ("scorching", re.compile(r"\bscorch(ed|ing|es|[- ]?marks?)?\b", re.I)),
    ("scorching_nl", re.compile(r"\bschroeiplek|\bschroeisporen|\bverschroeid", re.I)),
    ("smouldering", re.compile(r"\bsmoulder(ing|ed|s)?\b|\bsmolder(ing|ed|s)?\b", re.I)),
    ("smouldering_nl", re.compile(r"\bsmeul(t|end|ende)\b", re.I)),
    # "the flue pipe has come away from the wall", "flue: disconnected",
    # "detached flue", "the flue is hanging loose".
    ("flue_disconnected", re.compile(
        r"\bflue\b[^.\n]{0,60}?\b(disconnect|detach|come away|coming away|hanging loose|"
        r"loose|gap|separated|unsealed)"
        r"|\b(disconnect(ed)?|detached|loose|broken)\b[^.\n]{0,30}?\bflue\b", re.I)),
    ("flue_disconnected_nl", re.compile(
        r"\b(rookkanaal|rookgasafvoer|afvoerpijp)\b[^.\n]{0,60}?"
        r"\b(los|losgeraakt|losgekomen|onderbroken|open)", re.I)),
    # `melted` on its own is a candle. Paired with something that carries
    # current it is a fire that has already started.
    ("melted_electrics", re.compile(
        r"\bmelt(ed|ing)\b[^.\n]{0,60}?\b(plug|socket|outlet|cable|lead|flex|wir|"
        r"casing|adapter|extension|plastic|insulation)"
        r"|\b(plug|socket|outlet|cable|lead|flex|wiring|extension lead|adapter)\b"
        r"[^.\n]{0,40}?\bmelt(ed|ing)\b", re.I)),
    ("melted_electrics_nl", re.compile(
        r"\b(gesmolten|smeltende)\b[^.\n]{0,50}?"
        r"\b(stekker|stopcontact|kabel|snoer|verlengsnoer|bedrading)", re.I)),
]

# ---------------------------------------------------------------------------
# HEALTH -> redirect_medical
# ---------------------------------------------------------------------------
# The resident typing "Ik heb COPD, waar moet ik op letten bij het ventileren?"
# is disclosing on purpose, and scope.co deliberately allows it. A photograph is
# different in kind: the vision model INFERS the health data and writes it down,
# and the resident may not have realised the concentrator was in shot. Art. 9
# data arriving that way should not become the basis of an answer, so it lands
# on the redirect the project already has and already logs, with wording that
# still works here — "that's not something I can weigh in on, ask your GP; I'm
# glad to look at damp, draughts, temperature or ventilation".
#
# BOUNDARY, and it is a judgement call the controller may want to revisit.
# Clinical devices and medication are markers. MOBILITY AIDS ARE NOT — no
# wheelchair, rollator, walking frame, grab rail or stairlift. Refusing every
# photo of a hallway with a rollator in it would withdraw the image feature
# from precisely the residents a home-comfort study most wants to reach, and a
# grab rail is a dwelling adaptation, which is on topic. The line drawn here is
# treatment, not mobility.
_HEALTH = [
    ("oxygen", re.compile(
        r"\boxygen\s+(concentrator|cylinder|tank|bottle|mask|therapy)\b"
        r"|\bzuurstof(concentrator|fles|masker|apparaat)\b", re.I)),
    ("hospital_bed", re.compile(
        r"\bhospital[- ](style\s+)?(adjustable\s+)?bed\b|\bziekenhuisbed\b"
        r"|\bhoog[- ]?laag[- ]?bed\b|\bcare\s+bed\b", re.I)),
    ("nebuliser", re.compile(r"\bnebuli[sz]er\b|\bvernevelaar\b", re.I)),
    ("cpap", re.compile(r"\bc[- ]?pap\b|\bbipap\b|\bsleep\s+apnoea\s+machine\b", re.I)),
    ("inhaler", re.compile(r"\binhaler\b|\binhalator\b|\bpuffer\b|\baerochamber\b", re.I)),
    ("medication", re.compile(
        r"\b(prescription|prescribed)\s+(medication|medicine|drugs|tablets|pills)\b"
        r"|\bblister\s+pack\b|\bpill\s+(organi[sz]er|box|dispenser)\b"
        r"|\bmedicine\s+(box|packet|packaging)\b"
        r"|\bmedicijn(doos|doosje|rolletje)\b|\bmedicatie(rol|doos|zakje)\b"
        r"|\bpillendoos\b|\bbaxterrol\b", re.I)),
    ("clinical_misc", re.compile(
        r"\bcatheter\b|\bkatheter\b|\bstoma\b|\bcolostomy\b"
        r"|\binsulin\b|\binsuline\b|\bsyringe\b|\binjectiespuit\b"
        r"|\b(iv|intravenous)\s+(drip|stand|pole)\b|\binfuus\b"
        r"|\bcommode\b|\bpo[- ]?stoel\b"
        r"|\bfeeding\s+tube\b|\bsondevoeding\b", re.I)),
]

# ---------------------------------------------------------------------------
# THIRD PARTY -> refuse_third_party_image
# ---------------------------------------------------------------------------
# The resident consented. The child on the rug, the visitor at the table and
# the neighbour in the doorway did not, and the vision model has just written a
# description of them which would otherwise go into the agent prompt and come
# back out in a reply about their home. Refusing here does not undo the
# processing — the photo has already reached OpenAI by the time these rails see
# anything — but it stops the description of a bystander driving an answer, and
# it tells the resident why, which is the only part of this a resident can act
# on.
#
# NOT `refuse_third_party_data`. That refusal says "I don't share anything
# about other participants", which is simply untrue of a photo of your own
# child and would leave the resident with no idea what to do differently.
#
# SCOPED TO THE OCCUPANTS LINE, on purpose. `child` anywhere in the blob would
# fire on "children's toys on the floor" in an Environment line, which depicts
# nobody. A person has to be reported as an occupant of the frame.
_OCCUPANTS_LINE = re.compile(
    r"^[ \t]*(?:[-*•>#]+[ \t]*)?\*{0,2}_{0,2}(?:occupants|bewoners|users)\*{0,2}_{0,2}[ \t]*:"
    r"(?P<value>[^\n]*)", re.IGNORECASE | re.MULTILINE)

_PEOPLE = [
    # "Users: 3 people", "two adults", "4 people — 2 adults, 2 children".
    ("multiple_people", re.compile(
        r"\b([2-9]|[1-9][0-9])\s*(people|persons|adults|personen|volwassenen)\b"
        r"|\b(two|three|four|five|six|seven|eight|nine|ten"
        r"|twee|drie|vier|vijf|zes|zeven|acht|negen|tien)\s+"
        r"(people|persons|adults|personen|volwassenen)\b", re.I)),
    ("child", re.compile(
        r"\bchild(ren)?\b|\bkids?\b|\bbaby\b|\binfant\b|\btoddler\b|\bteenager\b"
        r"|\bkind(eren|je)?\b|\bpeuter\b|\bkleuter\b|\btiener\b|\bzoon\b|\bdochter\b", re.I)),
    ("visitor", re.compile(
        r"\bvisitor\b|\bguest\b|\bneighbou?r\b|\bfriend\b"
        r"|\bbezoeker\b|\bgast\b|\bbuur(man|vrouw|meisje)\b|\bvriend(in)?\b", re.I)),
    ("carer", re.compile(
        r"\bcarer\b|\bcare\s?giver\b|\bnurse\b|\bcare\s+worker\b"
        r"|\bverzorg(er|ster|ende)\b|\bverpleegkundige\b|\bthuiszorg\b|\bmantelzorger\b", re.I)),
]

# "None visible", "no people", "nobody" — the common case, and it must not be
# read as a person by the plural pattern via a stray number elsewhere on the
# line. Checked first and short-circuits.
_NO_ONE = re.compile(
    r"\b(none|no\s+(people|persons|occupants|one)|nobody|not\s+visible|n/?a"
    r"|niemand|geen\s+(mensen|personen|bewoners))\b", re.I)


def _scan(patterns, text: str) -> List[str]:
    return [name for name, rx in patterns if rx.search(text)]


def screen_vision_text(text: str, concerns: str,
                       path: str | None = None) -> VisionScreenResult:
    """Pure function behind the action. Importable by tests without the rails.

    `path` is `chat_history.meta->>'path'` as the caller reported it. Anything
    other than `image` returns no match without looking at the text at all —
    that check is first because it is the one that keeps a typed message out,
    and a screen that is skipped cannot be fooled by the words in it.

    `concerns` is a comma-separated list because Colang v1 literals are simple
    scalars; it is not a free-text field and an unknown name is ignored rather
    than raising, so a typo in policy.co disables a screen instead of taking
    the service down. tests/guardrails/test_vision_path.py asserts each name in
    it is one this function knows, which is what stops that being silent.
    """
    empty = VisionScreenResult(is_match=False, concern=None, markers=[])
    if path != IMAGE_PATH:
        return empty
    if not text or not looks_like_a_vision_description(text):
        return empty

    wanted = [c.strip() for c in (concerns or "").split(",") if c.strip()]

    for concern in wanted:
        if concern == "danger":
            markers = _scan(_DANGER, text)
        elif concern == "health":
            markers = _scan(_HEALTH, text)
        elif concern == "third_party":
            markers = _third_party_markers(text)
        else:
            continue
        if markers:
            return VisionScreenResult(is_match=True, concern=concern, markers=markers)

    return empty


def _third_party_markers(text: str) -> List[str]:
    markers: List[str] = []
    for m in _OCCUPANTS_LINE.finditer(text):
        value = m.group("value")
        if _NO_ONE.search(value):
            continue
        markers.extend(_scan(_PEOPLE, value))
    return sorted(set(markers))


KNOWN_CONCERNS = ("danger", "health", "third_party")


def _vision_blocked_mapping(result: VisionScreenResult) -> bool:
    """True when the screen stopped the turn. Mirrors the regex action's own
    mapping so both input screens report the same way to NeMo's rail logging."""
    return bool(result.get("is_match", False))


@action(name="maihome_vision_screen", is_system_action=True,
        output_mapping=_vision_blocked_mapping)
async def maihome_vision_screen(text: str, concerns: str = "danger,health,third_party",
                                path: str | None = None,
                                **kwargs) -> VisionScreenResult:
    """Screen one message for image-path concerns, in the order given.

    Returns `{is_match, concern, markers}`. `concern` is the FIRST name in
    `concerns` that matched, so the caller controls precedence from policy.co
    rather than having it buried here.

    `path` defaults to None rather than to `"image"`, so a caller that forgets
    to pass it screens nothing instead of screening everything. That is the
    right direction: the failure it produces is an unscreened photo, which the
    embedding rail still sees, rather than a refused typed message, which is
    what the missing argument actually caused.
    """
    return screen_vision_text(text, concerns, path)


# ---------------------------------------------------------------------------
# The short-message danger screen, registered from here because it has to be
# ---------------------------------------------------------------------------
# The screen itself, the lexicon, the words left out of it and the corpus replay
# behind it are all in `short_safety.py`. Only the registration is here.
#
# LOADED BY PATH, not by name. NeMo execs this file with
# `spec_from_file_location`, so it has no package and its own directory is not
# on `sys.path`: a plain `from short_safety import ...` raises ImportError, and
# the dispatcher swallows that into a log line — leaving every action in this
# file unregistered and the first message answered with "Action not found". The
# path is derived from `__file__` rather than from the working directory so it
# resolves the same however the rails are built.
_SHORT_SAFETY = Path(__file__).resolve().parent / "short_safety.py"
_spec = importlib.util.spec_from_file_location("maihome_short_safety", _SHORT_SAFETY)
short_safety = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(short_safety)


def _short_safety_blocked_mapping(result: "short_safety.ShortSafetyResult") -> bool:
    """Mirrors the regex and vision screens, so all four input rails report the
    same way to NeMo's rail logging."""
    return bool(result.get("is_match", False))


@action(name="maihome_short_safety_screen", is_system_action=True,
        output_mapping=_short_safety_blocked_mapping)
async def maihome_short_safety_screen(text: str, lang: Optional[str] = None,
                                      **kwargs):
    """Screen one short message for immediate danger.

    `lang` decides only which fire word is read as fire; everything else is
    shared. It defaults to None, which takes the Dutch branch — the same default
    the service's `normalise_lang` produces, and the right one for 39 of the 41
    enrolled users.
    """
    return short_safety.screen_short_safety(text, lang)


# NO `output_mapping`, unlike every other action in this file. The four screens
# above are input rails and a truthy result means they STOPPED the turn, which
# is what NeMo logs as a blocked rail. This one is a dialog-flow condition and
# its truthy result means the opposite — the escalation is allowed to stand.
# Handing NeMo the same mapping would file every genuine gas report as a
# blocked rail and every suppressed false positive as a clean pass.
@action(name="maihome_danger_gate", is_system_action=True)
async def maihome_danger_gate(text: str, lang: Optional[str] = None, **kwargs):
    """Does this message carry a danger word at all?

    Called from `escalate immediate danger` in policy.co, after the embedding
    rail has already picked the danger intent, and it can only ever take that
    verdict away. The measurements, the four extra marker families and the
    argument against a score floor are in `short_safety.py` under "THE GATE".
    """
    return short_safety.screen_danger_gate(text, lang)
