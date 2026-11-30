"""Button telemetry parser tests.

The fold cases below are transcribed from real sequences observed in
chat_history, with the stored `answers.answer` value recorded alongside as the
independent check. They are the evidence that multi-select is toggle semantics
rather than append.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "etl"))

from maihome_etl.buttons import (  # noqa: E402
    CONSENT_QIDX, Q_LABEL_SOURCED, Q_NUM_MAX, Q_NUM_MIN, ButtonEvent,
    fold, is_question_event, parse,
)


def ev(uid, text):
    return parse(text, uid, None)


# ------------------------------------------------------------------ parsing
@pytest.mark.parametrize("text,kind,q_num,opt", [
    ("[button] msopt_4_2",  "select", 5,  2),
    ("[button] msdone_4",   "done",   5,  None),
    ("[button] answer_2_0", "choice", 3,  0),
    ("[button] answer_16_4", "choice", 17, 4),
])
def test_parses_known_controls(text, kind, q_num, opt):
    e = parse(text, 1, None)
    assert (e.kind, e.q_num, e.opt_idx) == (kind, q_num, opt)


def test_qnum_is_qidx_plus_one():
    """Confirmed against question_type: qidx 4 emits msopt_ and q5 is the
    multi_select, while q4 is a single choice."""
    assert parse("[button] msopt_4_0", 1, None).q_num == 5


@pytest.mark.parametrize("text", [
    "hello I have a cold house", "/start", "", "[button] something_new",
])
def test_non_answers_return_none(text):
    assert parse(text, 1, None) is None


def test_unknown_button_does_not_raise():
    """A control added to the bot later must not crash the ETL. reconcile.py
    surfaces the unparsed remainder so it cannot pass unnoticed either."""
    assert parse("[button] brandnew_9_9", 1, None) is None


def test_consent_and_language_are_parsed_but_are_not_questions():
    c = parse("[button] consent_yes", 1, None)
    l = parse("[button] lang_nl", 1, None)
    assert c.kind == "consent" and not is_question_event(c)
    assert l.kind == "lang" and not is_question_event(l)


def test_consent_prompt_index_is_excluded():
    """qidx 32 appears in answer_ payloads for all 40 respondents. It is the
    consent prompt, not a question, and must never become q33."""
    e = parse(f"[button] answer_{CONSENT_QIDX}_1", 1, None)
    assert e.q_num == CONSENT_QIDX + 1
    assert not is_question_event(e), "the consent prompt leaked in as a question"


def test_telemetry_range_excludes_q1_and_q2():
    assert Q_NUM_MIN == 3 and Q_NUM_MAX == 17
    assert 2 in Q_LABEL_SOURCED
    assert not is_question_event(ButtonEvent(1, "choice", 2, 0, None, None))


# --------------------------------------------------------------------- fold
def seq(uid, qidx, opts):
    return [ev(uid, f"[button] msopt_{qidx}_{o}") for o in opts]


@pytest.mark.parametrize("opts,expected,stored", [
    ([5, 5],           set(),  "[]"),                 # user 22
    ([5, 4, 4, 5],     set(),  "[]"),                 # user 299
    ([6, 6, 6],        {6},    "one item"),           # user 161
    ([1, 1, 1],        {1},    "one item"),           # user 177
    ([0, 1, 0],        {1},    "one item"),           # user 191
    ([0, 0, 4],        {4},    "one item"),           # user 295
])
def test_multiselect_is_toggle_matching_real_sequences(opts, expected, stored):
    """Each case is a real chat_history sequence for q8 (qidx 7). `stored` is
    what answers.answer holds for that user — the independent confirmation."""
    folded = fold(seq(1, 7, opts))
    got = folded.get(1, {}).get(8, set())
    assert got == expected, f"{opts} -> {got}, expected {expected} (stored {stored})"


def test_full_deselect_drops_the_question_entirely():
    """A user who deselected everything made no selection. They must not be
    counted in that question's denominator — answers.answer stores [] for
    exactly these users."""
    assert fold(seq(1, 7, [3, 3])) == {}


def test_single_choice_is_last_write_wins():
    events = [ev(1, "[button] answer_2_0"), ev(1, "[button] answer_2_3")]
    assert fold(events)[1][3] == {3}


def test_choice_does_not_accumulate_like_multiselect():
    events = [ev(1, f"[button] answer_2_{i}") for i in (0, 1, 2)]
    assert len(fold(events)[1][3]) == 1


def test_users_are_kept_separate():
    events = seq(1, 4, [0]) + seq(2, 4, [1, 2])
    f = fold(events)
    assert f[1][5] == {0} and f[2][5] == {1, 2}


def test_done_events_do_not_create_answers():
    assert fold([ev(1, "[button] msdone_4")]) == {}


def test_order_matters_for_toggle():
    """Events must be supplied chronologically; the SQL orders by created_at,
    id for this reason."""
    assert fold(seq(1, 4, [2, 2, 2])) == {1: {5: {2}}}
