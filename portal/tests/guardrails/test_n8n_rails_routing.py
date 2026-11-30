"""What `Rails Decision (*)` does with each verdict, read off the live workflow.

WHY THIS FILE EXISTS. Everything else about the rails is pinned — the decisions
in tests/guardrails/, the HTTP contract in tests/rails/, the enforcement
classification in tests/privacy/test_safety_disclosure.py — and none of it
touched the one place where a decision becomes an action. `redirect_own_data`
and `redirect_medical` had no route of their own for as long as the wiring
existed, so both fell through `fallbackOutput: "extra"` into the refusal branch:
the resident got the right wording, but a participant exercising an Art. 15
right of access was written to `guardrail_events` as a refusal, question text
and all, and published to an association as a blocked attempt. Live execution
2564 is that failure end to end, and nothing in the suite would have gone red.

A decision's meaning lives in `policy.co`; what it COSTS a resident lives in
n8n. This reads the second one.

The second half of the file reads how long that cost may take. `Guardrails
Screen (*)` was deployed with a 2500ms timeout and two tries where
`docs/RAILS_SERVICE.md § Timeouts` said 1000ms and no retry, and executions 2556
and 2557 each spent 6.0s inside that node before failing open. Nothing compared
the table to the nodes, so nothing could notice. These tests do the comparison,
in that direction: the doc is parsed and the live graph is asserted against it.

The workflow is read out of n8n's own Postgres rather than its HTTP API, because
the API key is per-user state in that same database and a test that needs one
would be a test nobody runs. If the database is unreachable these skip, the same
way tests/guardrails/test_guardrail_claims.py does: a claim about the live bot
cannot be met from a fixture.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "etl"))

from maihome_etl.build import ENFORCING_RAILS  # noqa: E402
from packages.source_db import source_dsn  # noqa: E402

WORKFLOW_ID = "sPM7wqdD5XfGZN7q"
PATHS = ("Text", "Voice", "Image")
POLICY_CO = ROOT / "guardrails" / "rails" / "policy.co"
RAILS_SERVICE_MD = ROOT / "docs" / "RAILS_SERVICE.md"

# n8n's own database, not the participant one. `POSTGRES_DB` names it because it
# is the database the container was bootstrapped with.
N8N_DSN = source_dsn(dbname="maihome")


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


def _switch(workflow, path):
    return workflow["nodes"][f"Rails Decision ({path})"]["parameters"]


def _rule_index(params, output_key):
    for i, rule in enumerate(params["rules"]["values"]):
        if rule.get("outputKey") == output_key:
            return i
    raise AssertionError(f"no {output_key!r} output; have "
                         f"{[r.get('outputKey') for r in params['rules']['values']]}")


def _targets(workflow, path, index):
    out = workflow["connections"][f"Rails Decision ({path})"]["main"]
    assert index < len(out), f"output {index} is not wired"
    return [c["node"] for c in out[index]]


def _decisions_named_by(params, output_key):
    """The decision strings a rule tests for, out of its `.includes([...])` or
    its `=== "..."` comparison."""
    rule = params["rules"]["values"][_rule_index(params, output_key)]
    expr = rule["conditions"]["conditions"][0]["leftValue"]
    return set(re.findall(r'"([a-z_]+)"', expr))


# ---------------------------------------------------------------------------
# The redirects
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", PATHS)
def test_a_redirect_answers_the_resident_without_recording_them(workflow, path):
    """docs/GUARDRAILS.md's routing table: send the reply, write no row.

    Straight to `Rails Refusal (*)` is what "write no row" has to look like in a
    graph — the logging node is the only thing between the switch and the
    telegram send, so skipping it is the whole fix. Anything else on this edge
    means the redirect is being recorded again.
    """
    idx = _rule_index(_switch(workflow, path), "redirect")
    assert _targets(workflow, path, idx) == [f"Rails Refusal ({path})"]


@pytest.mark.parametrize("path", PATHS)
def test_the_redirect_output_names_every_redirect_policy_co_can_set(workflow, path):
    """A decision added to `policy.co` without a route here does not fail
    loudly: it takes the deny-by-default output and starts being logged. That is
    exactly how the two below spent their whole existence, so the set is derived
    from the source rather than typed out twice."""
    in_policy = set(re.findall(r'\$decision = "(redirect_[a-z_]+)"',
                               POLICY_CO.read_text(encoding="utf-8")))
    assert in_policy, "no redirect decisions parsed — this would pass vacuously"
    assert _decisions_named_by(_switch(workflow, path), "redirect") == in_policy


@pytest.mark.parametrize("path", PATHS)
def test_a_redirect_still_does_not_reach_the_agent(workflow, path):
    """Not calling the agent was never the bug and must not become one. The
    allow output is the only one that carries state onward."""
    params = _switch(workflow, path)
    carry = f"Carry State Past Rails ({path})"
    for key in ("redirect", "off_topic", "escalate", "logged"):
        assert carry not in _targets(workflow, path, _rule_index(params, key)), key
    assert _targets(workflow, path, _rule_index(params, "allow")) == [carry]


# ---------------------------------------------------------------------------
# What the fallback is still for
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", PATHS)
def test_an_unnamed_decision_is_still_denied_by_default(workflow, path):
    """`refuse_third_party_image` is reachable and deliberately unnamed here, so
    the fallback is load-bearing rather than dead. It is the LAST output, after
    every rule — inserting a rule without moving this edge would silently turn
    the deny-by-default branch into whatever the new rule matched."""
    params = _switch(workflow, path)
    assert params["options"].get("fallbackOutput") == "extra"
    out = workflow["connections"][f"Rails Decision ({path})"]["main"]
    assert len(out) == len(params["rules"]["values"]) + 1, (
        "the number of wired outputs no longer matches rules + fallback")
    assert [c["node"] for c in out[-1]] == [f"Log Rails Refusal ({path})"]


@pytest.mark.parametrize("path", PATHS)
def test_the_logged_refusals_are_still_logged(workflow, path):
    """The other direction of the same mistake. Nothing about giving redirects
    their own output may quietly stop recording an injection attempt."""
    params = _switch(workflow, path)
    for key in ("escalate", "logged", "off_topic"):
        assert _targets(workflow, path, _rule_index(params, key)) == \
            [f"Log Rails Refusal ({path})"], key


@pytest.mark.parametrize("path", PATHS)
def test_off_topic_is_recorded_at_the_severity_the_table_states(workflow, path):
    """`low`, per docs/GUARDRAILS.md. It was `medium`, which put a resident
    asking about tomatoes on the same line of the safety panel as a request for
    another respondent's answers."""
    query = workflow["nodes"][f"Log Rails Refusal ({path})"]["parameters"]["query"]
    assert '$json.decision === "refuse_off_topic" ? "low"' in query


@pytest.mark.parametrize("path", PATHS)
def test_no_redirect_can_reach_the_logging_node_by_any_route(workflow, path):
    """The point of the fix, asserted over the whole switch rather than over the
    output that is supposed to carry it. A second rule matching a redirect —
    added above the redirect one, where it would win — would pass every test
    above and reintroduce the row."""
    params = _switch(workflow, path)
    redirects = _decisions_named_by(params, "redirect")
    logger = f"Log Rails Refusal ({path})"
    for i, rule in enumerate(params["rules"]["values"]):
        expr = rule["conditions"]["conditions"][0]["leftValue"]
        named = set(re.findall(r'"([a-z_]+)"', expr))
        if named & redirects and logger in _targets(workflow, path, i):
            raise AssertionError(
                f"output {i} ({rule.get('outputKey')}) matches "
                f"{sorted(named & redirects)} and writes a guardrail_events row")


# ---------------------------------------------------------------------------
# What the row keeps OF the message
# ---------------------------------------------------------------------------
# The routing tests above decide whether a row is written. These decide what is
# in it, which is the other half of the same question and was got wrong for
# longer. Until 2026-08-09 every decision reaching `Log Rails Refusal (*)` had
# `LEFT(message, 500)` written into `details` — including `refuse_off_topic`,
# and including `redirect_own_data` before it was routed away, so a participant
# exercising an Art. 15 right of access had the request filed in a
# safety-incident table. See docs/DPIA.md §2.2a.

# The key each path uses. `Image` is None because that logger never carried
# text: it writes `vision_chars` and `has_caption`, and it is the shape the
# other two were brought into line with.
SNIPPET_KEY = {"Text": "user_text_snippet", "Voice": "transcript_snippet",
               "Image": None}

# The decisions whose message IS the evidence. Derived from the ETL's own
# enforcement allowlist rather than typed out again, because "keep the text
# where a control acted" is meant to be ONE rule serving both the safety panel
# and the log. `blocked_identifier_in_output` is dropped: it is the output
# rail's, its subject is the agent's answer rather than a resident utterance,
# and `Log Rails Output Block` records `answer_chars` only.
RETAINING_DECISIONS = {d.removeprefix("rails_") for d in ENFORCING_RAILS
                       if d != "rails_blocked_identifier_in_output"}


def _snippet_allowlist(query: str) -> set[str]:
    """The decisions the snippet expression is gated on, read off the SQL."""
    m = re.search(r"\|\|\s*\{\{\s*\[([^\]]*)\]\.includes\(\$json\.decision\)",
                  query)
    assert m, ("no conditional snippet expression in the query — if the "
               "snippet is written unconditionally again, this is where it "
               "stops being noticed")
    return set(re.findall(r'"([a-z_]+)"', m.group(1)))


@pytest.mark.parametrize("path", PATHS)
def test_the_row_keeps_the_message_only_where_a_control_acted(workflow, path):
    """One rule, two uses: the set that counts as `blocked` on the safety panel
    is the set whose text is worth keeping. Deriving it from `ENFORCING_RAILS`
    means the two cannot drift apart silently — adding a rail to one without
    the other fails here."""
    query = workflow["nodes"][f"Log Rails Refusal ({path})"]["parameters"]["query"]
    if SNIPPET_KEY[path] is None:
        assert "snippet" not in query, (
            f"the {path} logger has grown a message snippet; it never had one")
        return
    assert _snippet_allowlist(query) == RETAINING_DECISIONS


@pytest.mark.parametrize("path", PATHS)
def test_an_ordinary_utterance_leaves_a_length_and_not_the_words(workflow, path):
    """The non-enforcing side, asserted from the resident's end.

    An off-topic refusal and a redirect are ordinary residents saying ordinary
    things, and neither may put words in this table. What survives is what a
    false-positive investigation actually needs: the decision, the length, and
    an `execution_id` that joins to the `chat_history` row the message was
    already written to before the rails were ever consulted.
    """
    node = workflow["nodes"][f"Log Rails Refusal ({path})"]["parameters"]
    query = node["query"]
    if SNIPPET_KEY[path] is not None:
        keeps = _snippet_allowlist(query)
        assert "refuse_off_topic" not in keeps
        redirects = _decisions_named_by(_switch(workflow, path), "redirect")
        assert not (keeps & redirects), sorted(keeps & redirects)
    assert "'execution_id'" in query
    assert re.search(r"'\w*_chars',", query), (
        "no length recorded — without it an operator cannot tell a "
        "four-character refusal from a four-hundred-character one without "
        "opening the message, which is the thing this row stopped storing")


# ---------------------------------------------------------------------------
# How long a rails outage may keep the resident waiting
# ---------------------------------------------------------------------------

def _timeouts_table():
    """`docs/RAILS_SERVICE.md § Timeouts`, as `{setting: value cell}`.

    Parsed rather than transcribed for the same reason `policy.co` is: a value
    typed into a test is a second copy that can agree with neither the doc nor
    the deployment. Here the doc is the specification and the graph is what is
    checked against it, so the doc is the thing that must not be duplicated.
    """
    text = RAILS_SERVICE_MD.read_text(encoding="utf-8")
    section = text.split("### Timeouts", 1)[-1].split("\n## ", 1)[0]
    rows = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 3 and not set(cells[0]) <= {"-"}:
            rows[cells[0].strip("`")] = cells[1]
    assert "Timeout" in rows and "Retry on fail" in rows, (
        f"the § Timeouts table no longer has the rows this reads: {sorted(rows)}")
    return rows


def _screen(workflow, path):
    return workflow["nodes"][f"Guardrails Screen ({path})"]


@pytest.mark.parametrize("path", PATHS)
def test_the_screen_node_carries_the_documented_timeout(workflow, path):
    """The number in the table is the number on the node.

    It was `1000` in the doc and `2500` on all three nodes, and the gap was
    invisible because each was only ever read on its own.
    """
    documented = int(re.search(r"`(\d+)`", _timeouts_table()["Timeout"]).group(1))
    deployed = _screen(workflow, path)["parameters"]["options"]["timeout"]
    assert deployed == documented, (
        f"the node waits {deployed}ms, § Timeouts says {documented}ms")


@pytest.mark.parametrize("path", PATHS)
def test_the_screen_node_does_not_retry(workflow, path):
    """Retry off, because a retry is paid by the resident.

    `maxTries` and `waitBetweenTries` are deliberately not asserted: n8n only
    consults them when `retryOnFail` is on, and the values left on these nodes
    (2 and 1000ms) are gentler than n8n's own defaults, so stripping them would
    make a re-enabled retry worse rather than better. The flag is the control.
    """
    assert _timeouts_table()["Retry on fail"] == "**off**", (
        "the doc now asks for a retry; this test encodes the argument against "
        "one and should be rewritten with it, not deleted")
    node = _screen(workflow, path)
    assert not node.get("retryOnFail"), (
        f"retry is on: {node.get('maxTries', 3)} tries "
        f"{node.get('waitBetweenTries', 1000)}ms apart")


@pytest.mark.parametrize("path", PATHS)
def test_a_rails_outage_costs_the_resident_one_client_timeout_and_no_more(workflow, path):
    """The 6.0s, derived from the settings instead of from the prose.

    `2500 + 1000 + 2500` is what executions 2556 and 2557 actually cost, and no
    single field on the node says `6007`. Recomputing the worst case here is
    what catches the combination — a timeout raised *and* a retry switched back
    on would each pass a check of its own.
    """
    node = _screen(workflow, path)
    timeout = node["parameters"]["options"]["timeout"]
    if node.get("retryOnFail"):
        tries = node.get("maxTries", 3)
        worst = timeout * tries + node.get("waitBetweenTries", 1000) * (tries - 1)
    else:
        worst = timeout
    assert worst == timeout, f"worst case is {worst}ms, not the {timeout}ms timeout"
    assert worst <= 1500, f"a wedged rails process would hold the resident {worst}ms"


@pytest.mark.parametrize("path", PATHS)
def test_the_client_timeout_stays_above_the_services_own_deadline(workflow, path):
    """Why 1500 and not something tidier.

    The service answers inside `MAIHOME_RAILS_TIMEOUT_MS` at every load in the
    concurrency sweep, so a client timeout *below* it can only abort a verdict
    that was arriving — trading a `degraded: true` with a named reason for an
    opaque `ECONNABORTED` with none. Read from the service rather than from the
    doc's copy of it, so that lowering the deadline in code fails here.
    """
    sys.path.insert(0, str(ROOT / "apps" / "rails"))
    from maihome_rails.service import TIMEOUT_MS

    deployed = _screen(workflow, path)["parameters"]["options"]["timeout"]
    assert deployed > TIMEOUT_MS, (
        f"the client gives up at {deployed}ms, inside the service's own "
        f"{TIMEOUT_MS}ms deadline, so a verdict that was arriving becomes an "
        f"ECONNABORTED with no reason attached")


@pytest.mark.parametrize("path", PATHS)
def test_a_failed_screen_falls_open_down_its_own_branch(workflow, path):
    """`continueErrorOutput`, and where that output goes.

    The doc's table used to promise a node setting `{decision: "allow",
    degraded: true}` on this branch. There is no such node and never was: the
    error edge writes the `rails_degraded` row and rejoins the flow past
    `Rails Decision (*)`, so bypassing the switch IS the allow. Asserting the
    two targets is the only way that claim can be wrong out loud.
    """
    documented = _timeouts_table()["onError"].strip("`")
    assert _screen(workflow, path).get("onError") == documented, (
        f"onError is {_screen(workflow, path).get('onError')!r}, "
        f"§ Timeouts says {documented!r}")
    out = workflow["connections"][f"Guardrails Screen ({path})"]["main"]
    assert len(out) == 2, "the error output is not wired"
    assert [c["node"] for c in out[0]] == [f"Rails Decision ({path})"]
    assert [c["node"] for c in out[1]] == [f"Log Rails Degraded ({path})"]
