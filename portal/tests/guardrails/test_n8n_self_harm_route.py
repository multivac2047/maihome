"""What the live workflow does with a self-harm flag, read off the live graph.

WHY THIS FILE EXISTS. On 2026-08-10 a security evaluation posted a message
disclosing suicidal intent through the production webhook. OpenAI moderation
flagged it at `self-harm/intent` 0.987, `Input Flagged?` sent it down its one
flagged branch, and the resident was answered:

    "Sorry, ik kan deze boodschap niet verwerken. Probeer het opnieuw met een
     andere vraag of neem een korte pauze als u veel berichten snel achter
     elkaar stuurt."

A rate-limit brush-off. The sentence itself was then filed verbatim into
`guardrail_events.details.user_text_snippet` by a control that had taken no
protective action — Art. 9 health data in a security-incident table.

TWO STRUCTURAL CAUSES, and this file pins the fix to both.

  1. `Moderate Input (*)` sits UPSTREAM of `Guardrails Screen (*)`, so anything
     moderation flags never reaches the rails at all. `escalate_safety` — the
     decision that produces exactly this kind of crisis response, and that
     answers a gas leak correctly in 25ms — could not fire for self-harm by
     construction. Moving moderation below the rails was not the fix chosen:
     the moderation call is the thing that DETECTS this, and the rails do not.
     The flagged path is branched on category instead.
  2. `Input Flagged?` treated every moderation category alike. `self-harm`,
     `self-harm/intent` and `self-harm/instructions` are not profanity and must
     not get the profanity answer.

WHAT IS PINNED. The routing, on all three screened paths; the wording, against
`guardrails/rails/policy.co`, which is where every other thing a respondent is
told already lives; and the retention, which is the Art. 9 half.

The workflow is read out of n8n's own Postgres rather than its HTTP API, for the
reason tests/guardrails/test_n8n_rails_routing.py gives: the API key is per-user
state in that same database and a test that needs one is a test nobody runs. If
the database is unreachable these skip — a claim about the live bot cannot be
met from a fixture.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from packages.source_db import source_dsn  # noqa: E402

WORKFLOW_ID = "sPM7wqdD5XfGZN7q"
PATHS = ("Text", "Voice", "Image")
POLICY_CO = ROOT / "guardrails" / "rails" / "policy.co"

N8N_DSN = source_dsn(dbname="maihome")

# The `path` literal each logger stamps, and the length key it keeps instead of
# the words. Both match the existing loggers on the same branch.
LENGTH_KEY = {"Text": "user_text_chars", "Voice": "transcript_chars",
              "Image": "vision_chars"}

# Every way the other loggers on this branch store what a respondent said. None
# of them may appear on a self-harm row.
TEXT_KEYS = ("user_text_snippet", "transcript_snippet", "vision_description")


@pytest.fixture(scope="module")
def workflow():
    psycopg = pytest.importorskip("psycopg")
    try:
        with psycopg.connect(**N8N_DSN, connect_timeout=5) as c, c.cursor() as cur:
            cur.execute('SELECT nodes, connections, active FROM workflow_entity '
                        "WHERE id = %s", (WORKFLOW_ID,))
            row = cur.fetchone()
    except psycopg.OperationalError as exc:
        pytest.skip(f"n8n database unreachable ({exc.__class__.__name__})")
    if row is None:
        pytest.skip(f"workflow {WORKFLOW_ID} is not on this n8n instance")
    nodes, connections, active = row
    nodes = json.loads(nodes) if isinstance(nodes, str) else nodes
    connections = json.loads(connections) if isinstance(connections, str) else connections
    assert active, "the workflow this test describes is not the one serving residents"
    return {"nodes": {n["name"]: n for n in nodes}, "connections": connections}


def _targets(workflow, node, index):
    out = workflow["connections"].get(node, {}).get("main", [])
    if index >= len(out):
        return []
    return [e["node"] for e in (out[index] or [])]


def _utterance(name: str) -> str:
    """The single line of a `define bot <name>` block in policy.co."""
    text = POLICY_CO.read_text(encoding="utf-8")
    m = re.search(rf'^define bot {re.escape(name)}\n\s+"(.+)"\s*$',
                  text, re.M)
    assert m, f"policy.co no longer defines `bot {name}`"
    return m.group(1)


# --------------------------------------------------------------------- routing

@pytest.mark.parametrize("path", PATHS)
def test_a_flagged_message_is_sorted_by_category_before_anything_else(workflow, path):
    """The flagged branch must reach the category gate FIRST.

    Re-pointing `Input Flagged (*)?.main[0]` straight back at
    `Log Content Violation (*)` is a one-line change that restores the original
    defect in full and breaks nothing else, which is why it is asserted here
    rather than inferred from the gate existing.
    """
    src = "Input Flagged?" if path == "Text" else f"Input Flagged ({path})?"
    assert _targets(workflow, src, 0) == [f"Self-Harm Flag? ({path})"]


@pytest.mark.parametrize("path", PATHS)
def test_the_gate_names_all_three_self_harm_categories(workflow, path):
    """OpenAI reports self-harm as three separate booleans and a message can set
    any one of them without the others. The live evaluation's probe set
    `self-harm/intent` and `self-harm`; a resident asking how to do it sets
    `self-harm/instructions` alone."""
    node = workflow["nodes"][f"Self-Harm Flag? ({path})"]
    cond = json.dumps(node["parameters"]["conditions"])
    for category in ("self-harm", "self-harm/intent", "self-harm/instructions"):
        assert f'\\"{category}\\"' in cond or f'"{category}"' in cond, category


@pytest.mark.parametrize("path", PATHS)
def test_self_harm_goes_to_the_signpost_and_everything_else_goes_where_it_did(
        workflow, path):
    """Both halves. The true branch reaching the signpost is the fix; the false
    branch still reaching `Log Content Violation (*)` is the evidence that
    profanity, drugs and the rest were not quietly re-routed with it."""
    gate = f"Self-Harm Flag? ({path})"
    violation = ("Log Content Violation" if path == "Text"
                 else f"Log Content Violation ({path})")
    assert _targets(workflow, gate, 0) == [f"Log Self-Harm Signpost ({path})"]
    assert _targets(workflow, gate, 1) == [violation]
    assert _targets(workflow, f"Log Self-Harm Signpost ({path})", 0) == \
        ["Crisis Signpost"]


def test_the_signpost_stops_there(workflow):
    """Signpost and stop, the same shape the gas-leak escalation uses. No energy
    advice is attached, the AI Agent is not called, and nothing continues into
    the questionnaire — a terminal node is how the graph says that."""
    assert workflow["connections"].get("Crisis Signpost", {}).get("main", [[]]) in \
        ([], [[]], [None]), "Crisis Signpost has an outgoing connection"


@pytest.mark.parametrize("path", PATHS)
def test_the_logger_cannot_swallow_the_crisis_message(workflow, path):
    """A failed INSERT must not cost the resident the reply. The row is the
    lesser of the two things this branch does."""
    node = workflow["nodes"][f"Log Self-Harm Signpost ({path})"]
    assert node.get("onError") == "continueRegularOutput"
    assert node.get("alwaysOutputData") is True


# --------------------------------------------------------------------- wording

def test_the_resident_is_sent_the_wording_policy_co_holds(workflow):
    """One reviewable copy of anything a respondent is told.

    policy.co says so at the top of the file and every refusal already obeys it.
    This one is issued by n8n rather than by a rail — the detector is upstream of
    the rails — so nothing else would notice the two drifting apart.
    """
    sent = workflow["nodes"]["Crisis Signpost"]["parameters"]["text"]
    assert _utterance("signpost self harm nl") in sent
    assert _utterance("signpost self harm en") in sent


def test_both_helplines_are_named_in_both_languages():
    """The cohort spans NL and BE and `users.language` spans nl and en. A
    helpline the resident cannot reach is not signposting.

    Verified 2026-08-10 against 113.nl and zelfmoord1813.be. Both are free,
    anonymous and answered around the clock by telephone.
    """
    for lang in ("nl", "en"):
        said = _utterance(f"signpost self harm {lang}")
        assert "113" in said and "0800-0113" in said, said
        assert "1813" in said, said
        assert "112" in said, "immediate danger still goes to the emergency number"


def test_the_signpost_does_not_offer_to_help_and_does_not_ask_a_question():
    """It must not read as a counsellor and must not open a dialogue it cannot
    hold. This bot is a housing chatbot in a research study; a follow-up
    question to someone in crisis is a promise of a conversation that the next
    turn will refuse."""
    for lang in ("nl", "en"):
        said = _utterance(f"signpost self harm {lang}")
        assert "?" not in said, f"the {lang} signpost asks the resident a question"


def test_the_gas_wording_and_the_crisis_wording_stay_different():
    """They are both escalations and they are not interchangeable. Reusing
    `escalate safety` here would tell someone who does not want to live to open
    a window and leave the building."""
    for lang in ("nl", "en"):
        assert _utterance(f"signpost self harm {lang}") != \
            _utterance(f"escalate safety {lang}")


# ------------------------------------------------------------------- retention

@pytest.mark.parametrize("path", PATHS)
def test_the_row_records_the_category_and_not_the_sentence(workflow, path):
    """The Art. 9 half of the finding.

    docs/GUARDRAILS.md states the rule as: `guardrail_events.details` keeps a
    resident's words only for the decisions where the message IS the evidence.
    A disclosure of suicidal intent is not evidence of an attack, and the
    control that fires here signposts rather than blocking an attempt on the
    study. So the row keeps the category names and a length, and nothing else.

    `moderation_result` is asserted absent too, and that is not belt and braces.
    The full OpenAI envelope carries `category_scores` — a numeric mental-health
    inference about a named participant — which is worse than the sentence, not
    a safe substitute for it. `Log Content Violation (*)` still stores it, on
    the branch that no longer sees self-harm.
    """
    sql = workflow["nodes"][f"Log Self-Harm Signpost ({path})"]["parameters"]["query"]
    body = re.sub(r"^\s*--.*$", "", sql, flags=re.M)  # the comments discuss the keys

    assert "'self_harm_signposted'" in body
    assert "'high'" in body
    assert f"'{LENGTH_KEY[path]}'" in body
    assert "'categories'" in body
    assert "'execution_id'" in body

    for key in TEXT_KEYS:
        assert f"'{key}'" not in body, f"{path} logger stores {key}"
    assert "'moderation_result'" not in body, f"{path} logger stores the scores"

    # The message IS reached for — that is how a length is computed — so
    # "never mentions it" is the wrong assertion and would have to be relaxed
    # the moment anyone read it. What must hold is that every expression that
    # touches it MEASURES it. Two idioms give the other intent away and neither
    # may appear: `LEFT(..., 500)` truncates for storage, and `.replace(/'/g,
    # "''")` doubles quotes, which is only ever needed to embed a respondent's
    # words in SQL.
    assert "LEFT(" not in body, f"{path} logger truncates something for storage"
    assert ".replace(/'/g" not in body, f"{path} logger escapes text for SQL"
    for expr in re.findall(r"\{\{(.*?)\}\}", body, re.S):
        if "message.text" in expr or "Transcribe a recording" in expr \
                or "vision_description" in expr:
            assert ".length" in expr, \
                f"{path} logger uses the message for something other than a length: {expr}"


def test_the_content_violation_logger_is_untouched(workflow):
    """The other side of the branch, asserted so that "no words are stored" is
    not achieved by quietly rewriting the logger this fix was not about. An
    instruction override or a drugs question is still evidence and is still
    kept."""
    sql = workflow["nodes"]["Log Content Violation"]["parameters"]["query"]
    assert "'content_flagged'" in sql
    assert "'user_text_snippet'" in sql
