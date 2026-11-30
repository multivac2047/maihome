"""Button telemetry parser — THE canonical answer path (spec §0.4, §7 S2).

Why this exists instead of reading `answers.answer`:

`answers.answer` stores localised label TEXT, and those labels have drifted from
`questions.options`/`options_nl`. Measured exact-match rates against the option
lists: q17 3/36, q14 10/36, q13 13/38, q6 25/65, q8 21/36. A naive
`JOIN ON answer = option` therefore silently discards 40-92% of responses on the
four most decision-relevant questions and then reports percentages of the
remainder as if they were the whole.

`chat_history` contains the bot's own button telemetry, which encodes POSITIONAL
option indices rather than text:

    [button] msopt_<qidx>_<optidx>   multi_select selection
    [button] msdone_<qidx>           multi_select completion
    [button] answer_<qidx>_<optidx>  single choice
    [button] consent_yes | lang_nl | lang_en

Indices are immutable against label edits, so they survive the drift.

Verified when this was written: q_num == qidx + 1 (the observed msdone_ qidx set
{4,5,7,8,9,10,11,12,14,15} is exactly the multi_select q_num set
{5,6,8,9,10,11,12,13,15,16} minus one), and button-derived option cardinality
matches `questions.options` length for every question.

qidx == 32 also appears in answer_ payloads. It is the CONSENT prompt, not a
question, and is excluded by the q_num range filter below.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

# Telemetry coverage, established by enumerating every qidx that actually
# occurs: {2..16} plus 32. With q_num = qidx + 1 that is q3..q17 — fifteen
# questions, NOT sixteen.
#
# The mapping direction was confirmed by cross-checking question_type: qidx 4
# emits msopt_ (multi_select) and q5 is multi_select while q4 is 'choice', so
# q_num = qidx + 1 and not q_num = qidx.
#
# Excluded, each for a different reason:
#   q1   free-text postcode — no buttons exist
#   q2   country — added later (2026-04-19) and has ZERO button telemetry.
#        It must come from the label path, which is safe precisely here:
#        q2 matches its option list 40/40. See Q_LABEL_SOURCED.
#   32   the consent prompt, which is not a question at all.
Q_NUM_MIN = 3
Q_NUM_MAX = 17

# Questions with no telemetry, which must fall back to `answers.answer`.
# Adding to this set requires re-measuring that question's label-match rate —
# the fallback is only sound where the drift is zero.
Q_LABEL_SOURCED = frozenset({2})

CONSENT_QIDX = 32

_MSOPT = re.compile(r"^\[button\]\s*msopt_(\d+)_(\d+)\s*$")
_MSDONE = re.compile(r"^\[button\]\s*msdone_(\d+)\s*$")
_ANSWER = re.compile(r"^\[button\]\s*answer_(\d+)_(\d+)\s*$")
_CONSENT = re.compile(r"^\[button\]\s*consent_(\w+)\s*$")
_LANG = re.compile(r"^\[button\]\s*lang_(\w+)\s*$")


@dataclass(frozen=True)
class ButtonEvent:
    user_id: int
    kind: str          # 'select' | 'done' | 'choice' | 'consent' | 'lang'
    q_num: int | None
    opt_idx: int | None
    value: str | None
    created_at: object


def parse(text: str, user_id: int, created_at=None) -> ButtonEvent | None:
    """Parse one chat_history row. Returns None for free text, slash commands,
    assistant turns, and any button we do not recognise.

    Unrecognised buttons return None rather than raising: an unknown control
    added to the bot later must not crash the ETL, and reconcile.py reports the
    unparsed remainder so it cannot pass unnoticed either.
    """
    if not text or not text.startswith("[button]"):
        return None

    if (m := _MSOPT.match(text)):
        qidx, optidx = int(m.group(1)), int(m.group(2))
        return ButtonEvent(user_id, "select", qidx + 1, optidx, None, created_at)

    if (m := _MSDONE.match(text)):
        return ButtonEvent(user_id, "done", int(m.group(1)) + 1, None, None, created_at)

    if (m := _ANSWER.match(text)):
        qidx, optidx = int(m.group(1)), int(m.group(2))
        return ButtonEvent(user_id, "choice", qidx + 1, optidx, None, created_at)

    if (m := _CONSENT.match(text)):
        return ButtonEvent(user_id, "consent", None, None, m.group(1), created_at)

    if (m := _LANG.match(text)):
        return ButtonEvent(user_id, "lang", None, None, m.group(1), created_at)

    return None


def is_question_event(ev: ButtonEvent) -> bool:
    """True only for events that describe an answer to a real question."""
    return (
        ev.kind in ("select", "choice")
        and ev.q_num is not None
        and Q_NUM_MIN <= ev.q_num <= Q_NUM_MAX
    )


def fold(events: list[ButtonEvent]) -> dict[int, dict[int, set[int]]]:
    """Collapse an event stream into {user_id: {q_num: {opt_idx, ...}}}.

    Multi-select semantics are TOGGLE, not append: the bot re-emits msopt_ for
    the same option when the user deselects it. Folding therefore XORs rather
    than unions, so a select/deselect pair leaves no trace. Events must be
    supplied in chronological order for this to be correct.

    Single choice is last-write-wins: a user who changes their mind re-answers,
    and only the final selection counts.
    """
    out: dict[int, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    for ev in events:
        if not is_question_event(ev):
            continue
        bucket = out[ev.user_id][ev.q_num]
        if ev.kind == "select":
            bucket.symmetric_difference_update({ev.opt_idx})
        else:  # 'choice'
            bucket.clear()
            bucket.add(ev.opt_idx)
    # Drop questions left empty by a full deselect, then drop users left with
    # nothing at all. An empty shell would otherwise inflate the respondent
    # count for a question the user did not in fact answer.
    cleaned = {
        u: kept
        for u, qs in out.items()
        if (kept := {q: s for q, s in qs.items() if s})
    }
    return cleaned


EXTRACT_SQL = """
SELECT user_id, text, created_at
  FROM chat_history
 WHERE direction = 'user'
   AND text LIKE '[button]%%'
   AND (%(since_id)s IS NULL OR id > %(since_id)s)
 ORDER BY created_at, id
"""

WATERMARK_SQL = "SELECT coalesce(max(id), 0) FROM chat_history"
