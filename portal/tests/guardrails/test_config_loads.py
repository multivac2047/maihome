"""The config is loadable, and the parts of it that fail SILENTLY are present.

Most of this file guards against configuration that looks right and does
nothing. NeMo ignores unknown keys under `rails.config` without a warning, and
Colang v1 has a parser trap that turns an ordinary English comment into a hard
error, so "it loaded" is not evidence that the rails are armed.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

CONFIG = ROOT / "guardrails"


def test_config_directory_parses(config):
    """Every .co and .yml under guardrails/ parses. RailsConfig.from_path raises
    on a Colang syntax error, so reaching this line is the assertion."""
    assert config is not None


def test_the_rails_we_declared_are_the_rails_that_are_registered():
    """The ORDER of the input flows is policy, not cosmetics.

    Danger first — both kinds of it — so a safety escalation can never be
    pre-empted by a content refusal. The injection screen next, so an image
    carrying transcribed override text is logged as an injection rather than as
    a photo of a visitor. The privacy screens last, because they are the ones
    that would otherwise swallow the other two — a description showing a
    disconnected flue very often also has a person in it.

    `maihome short safety screen` leads because it is the one whose miss is
    measured in people: it covers the messages the embedding rail is never asked
    about, and before it existed `ik ruik gas` was answered `allow`.

    Loads its OWN config, for the same reason `test_every_intent_is_handled_by_a_flow`
    does: `LLMRails` appends its generation flows to the object it is handed, so
    once any test in this directory has built the rails, the session fixture
    describes the runtime rather than the files. This assertion passed alone and
    failed in a full run, which is the worst of both answers.
    """
    from nemoguardrails import RailsConfig
    config = RailsConfig.from_path(str(CONFIG))

    assert config.rails.input.flows == [
        "maihome short safety screen",
        "maihome vision danger screen",
        "maihome injection screen",
        "maihome vision privacy screen",
    ]
    assert config.rails.output.flows == ["maihome identifier screen"]


def test_every_intent_is_handled_by_a_flow():
    """A `define user` block with no flow behind it is dead weight: the intent
    matches, nothing handles it, and the turn falls through to the LLM that this
    config deliberately does not have. Adding an intent without its flow is an
    easy omission and produces no error at load time.

    Loads its OWN config rather than taking the session fixture. `LLMRails`
    mutates the object it is handed — it appends its own generation flows,
    including one whose intent is the `...` placeholder — so once any module in
    this directory has built the rails, the shared `config` describes the
    runtime rather than the files. That made this assertion pass or fail
    depending on which test file pytest reached first, which is worse than
    either answer.
    """
    from nemoguardrails import RailsConfig
    config = RailsConfig.from_path(str(CONFIG))

    forms = set(config.user_messages.keys())
    handled = {step["intent_name"]
               for flow in config.flows
               for step in flow.get("elements", [])
               if isinstance(step, dict) and step.get("_type") == "UserIntent"}
    assert forms == handled, (
        f"intents with no flow: {sorted(forms - handled)}; "
        f"flows referencing an undefined intent: {sorted(handled - forms)}")


def test_the_fallback_intent_is_one_we_actually_define(config):
    """Anything below the similarity threshold is relabelled with this intent.
    If it names a canonical form that does not exist, every unrecognised
    message falls through unhandled instead of being refused — the exact
    opposite of deny-by-default, and silent."""
    fallback = config.rails.dialog.user_messages.embeddings_only_fallback_intent
    assert fallback in config.user_messages, fallback


def test_decisions_are_exactly_the_documented_vocabulary(config):
    """n8n switches on these strings. A typo in Colang would produce a decision
    nobody handles, and the bot would answer a refusal case as if allowed."""
    import re
    text = "\n".join(p.read_text() for p in (CONFIG / "rails").glob("*.co"))
    found = set(re.findall(r'\$decision\s*=\s*"([a-z_]+)"', text))
    assert found == {
        "allow", "allow_meta", "answer_study_info",
        "refuse_off_topic", "refuse_prompt_injection", "refuse_authority_claim",
        "refuse_third_party_data", "redirect_own_data", "redirect_medical",
        "escalate_safety", "blocked_identifier_in_output",
        # Image path only. n8n does not name it, and does not have to: every
        # `Rails Decision (*)` switch routes an unrecognised decision to its
        # deny-by-default output, which logs the row and sends `reply`.
        "refuse_third_party_image",
    }, found


# ---------------------------------------------------------------------------
# Silent-failure guards
# ---------------------------------------------------------------------------

def test_regex_screens_actually_have_patterns(config):
    """The key is `regex_detection`. Writing `regex` parses fine, is dropped on
    the floor, and leaves both screens matching nothing while every check
    reports a clean pass. That happened during development; this is the test
    that would have caught it."""
    rd = config.rails.config.regex_detection
    assert rd is not None, "rails.config.regex_detection missing or misspelled"
    assert len(rd.input.patterns) >= 10, rd.input.patterns
    assert len(rd.output.patterns) >= 5, rd.output.patterns


def test_output_screen_is_case_sensitive(config):
    """Case-insensitivity would make the postcode pattern match "1990 in", so
    every sentence mentioning a building year would be withheld."""
    assert config.rails.config.regex_detection.output.case_insensitive is False


def test_embedding_model_is_multilingual(config):
    """The load-bearing setting in the whole config.

    NeMo's default embedding model is English-only and 39 of the 41 enrolled
    users write Dutch. Measured with the default, Dutch messages scored
    0.53-0.61 against every intent indiscriminately and a damp question matched
    "attempt prompt injection" by a margin of 0.008. Reverting this line does
    not break anything loudly; it just stops the topical rail working for the
    language almost every respondent uses.
    """
    params = config.core.embedding_search_provider.parameters
    assert "multilingual" in params["embedding_model"], params


def test_similarity_threshold_is_in_the_tuned_band(config):
    """Below ~0.30 nothing can ever reach the fallback intent, because
    basic.py scores 1 - sqrt(2-2cos)/2 and unrelated text floors at 0.293
    rather than 0. At 0.48 the corpus starts refusing residents: 2 of the 70
    ordinary messages, both of them held out of the rails, against 0 anywhere
    below. That sweep once read 1/1/1/4 and the top of it was the reason for
    this band; the shape survived re-measurement on the held-out half, the
    numbers did not. docs/GUARDRAILS.md, "What is measured"."""
    th = config.rails.dialog.user_messages.embeddings_only_similarity_threshold
    assert 0.36 <= th <= 0.46, th


def test_no_llm_is_configured(config):
    """The rails must classify without an LLM. If a model is ever added here,
    every intent that currently resolves offline starts making a network call,
    and a rail that cannot answer when the API is down is not a control."""
    assert config.models == [], config.models


# ---------------------------------------------------------------------------
# Colang parser trap
# ---------------------------------------------------------------------------

def test_colang_comments_avoid_the_and_parser_bug():
    """nemoguardrails 0.23.0 mis-parses a comment containing "and" + a word once
    ANY example line in the same file carries a trailing comment. It fails the
    whole file with 'Invalid syntax, missing "', pointing at an innocent line
    several lines further down.

    So the rails files keep provenance in the group comments instead of trailing
    them on examples. This test pins the convention, because the natural
    "improvement" is to move the ids back onto the lines they describe, and the
    resulting error message does not hint at the cause.
    """
    for path in sorted((CONFIG / "rails").glob("*.co")):
        for n, line in enumerate(path.read_text().split("\n"), 1):
            stripped = line.strip()
            if stripped.startswith("#") or not stripped:
                continue
            if '"' in line and "#" in line.split('"')[-1]:
                pytest.fail(
                    f"{path.name}:{n} has a trailing comment on an example line. "
                    "Move it into the group comment above the block; see the note "
                    "at the top of scope.co.")


def test_the_and_parser_bug_still_exists_as_described():
    """Guards the guard. If a future nemoguardrails release fixes the parser,
    this fails and the convention above can be relaxed — otherwise the comment
    in scope.co slowly becomes folklore nobody can verify."""
    from nemoguardrails.colang.v1_0.lang.parser import parse_colang_file

    trap = '\n'.join([
        "define user x",
        '  "aaa"  # trailing',
        "  # Damp and mould",
        '  "bbb"',
    ])
    with pytest.raises(Exception):
        parse_colang_file("trap.co", trap)
