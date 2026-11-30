"""The agent's advice tool is confined by the database, not by a query string.

WHY THIS FILE EXISTS. The AI Agent's only tool, `Search Energy Advice`, is a
`postgresTool` node: the language model chooses a search keyword and the node
runs a SQL query with it. For as long as the node used the shared "Postgres
account" credential (role `n8n_app`), the ONLY thing standing between the model
and every participant's messages was one hardcoded `SELECT ... FROM
synthetic_advice` string. `n8n_app` can read and write `users`, `answers`,
`chat_history`, `guardrail_events` and the rest of `maihome_data`; the query
just happened not to. That is protection by accident — a prompt injection that
talked the model into emitting different SQL, or an n8n change that let the
model influence the statement, would have inherited full CRUD on the study.

The fix moves the protection into the database. A dedicated login role,
`n8n_agent_ro`, is granted `SELECT` on `synthetic_advice` and nothing else, and
the node runs as that role. Now the query string is a convenience, not a
control: even arbitrary SQL down that connection cannot touch participant data,
because the grant is not there to inherit.

This test pins both halves of that arrangement so neither can regress silently:

  * The DATABASE half — the role really does hold `SELECT` on `synthetic_advice`
    and really does hold no privilege on the participant tables. Checked with
    `has_table_privilege`, which reports EFFECTIVE privilege (it accounts for
    grants via `PUBLIC` and role membership, not just direct `GRANT`s), and
    cross-checked against an enumeration of every table grant the role has.

  * The WORKFLOW half — `Search Energy Advice` is the AI Agent's ONLY `ai_tool`.
    The least-privilege argument rests on there being exactly one tool, reaching
    exactly one read-only table. If someone later wires a second tool to the
    agent, this fails, and the confinement has to be re-examined for the new
    reach rather than assumed to still hold.

Connection details come from the environment / `compose/.env` via
`packages.source_db`, never a literal. The role's password is deliberately NOT
needed here: the grants are inspected through the admin connection the rest of
the suite already uses, so this test carries no secret of its own. If the
database is unreachable the tests skip, the same way the other live-DB tests in
this directory do — a claim about the deployed role cannot be met from a fixture.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from packages.source_db import source_dsn  # noqa: E402

# The role the agent tool now runs as. A name, not a secret.
RO_ROLE = "n8n_agent_ro"

# The one table it is allowed to read.
ADVICE_TABLE = "public.synthetic_advice"

# The participant tables it must never be able to touch. These are the tables
# the task named explicitly; the enumeration check below is stricter still and
# covers every other table too.
PARTICIPANT_TABLES = (
    "public.users",
    "public.answers",
    "public.chat_history",
    "public.guardrail_events",
    "public.consent_status",
    "public.user_workflow_state",
)

WRITE_PRIVS = ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
ALL_PRIVS = ("SELECT",) + WRITE_PRIVS

WORKFLOW_ID = "sPM7wqdD5XfGZN7q"
AGENT_NODE = "AI Agent"
TOOL_NODE = "Search Energy Advice"

# The participant database, and n8n's own database on the same server. n8n was
# bootstrapped with `POSTGRES_DB` (maihome); the study data lives in maihome_data.
DATA_DSN = source_dsn()                     # maihome_data
N8N_DSN = source_dsn(dbname="maihome")      # n8n's workflow store


# ---------------------------------------------------------------------------
# The database half: what the role can and cannot do
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def data_db():
    psycopg = pytest.importorskip("psycopg")
    try:
        conn = psycopg.connect(**DATA_DSN, connect_timeout=5)
    except psycopg.OperationalError as exc:
        pytest.skip(f"participant database unreachable ({exc.__class__.__name__})")
    with conn:
        yield conn


def _role_exists(conn) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (RO_ROLE,))
        return cur.fetchone() is not None


def _has_priv(conn, table: str, priv: str) -> bool:
    """Effective privilege of RO_ROLE on `table` for `priv` (accounts for PUBLIC
    and role membership, which a read of pg_class.relacl would miss)."""
    with conn.cursor() as cur:
        cur.execute("SELECT has_table_privilege(%s, %s, %s)",
                    (RO_ROLE, table, priv))
        return cur.fetchone()[0]


def test_the_read_only_role_exists(data_db):
    """The whole arrangement presupposes it. If it is gone the tool is either
    broken or has been repointed at a privileged role, and every check below
    would raise rather than fail — so assert its existence first, out loud."""
    assert _role_exists(data_db), (
        f"role {RO_ROLE!r} does not exist in {DATA_DSN['dbname']}; the agent "
        f"tool's least-privilege credential has been removed or renamed")


def test_the_role_can_read_the_advice_table(data_db):
    """The tool has to keep working: SELECT on synthetic_advice is the one
    privilege it needs, and the one it must retain."""
    assert _has_priv(data_db, ADVICE_TABLE, "SELECT"), (
        f"{RO_ROLE} has lost SELECT on {ADVICE_TABLE}; the agent's advice tool "
        f"can no longer read its knowledge base")


def test_the_role_cannot_write_the_advice_table(data_db):
    """Read-only means read-only even on the table it is allowed to see. The
    node only ever SELECTs; write access here would be latent reach the query
    string is again the only thing not using."""
    for priv in WRITE_PRIVS:
        assert not _has_priv(data_db, ADVICE_TABLE, priv), (
            f"{RO_ROLE} has {priv} on {ADVICE_TABLE}; the advice role is not "
            f"read-only")


@pytest.mark.parametrize("table", PARTICIPANT_TABLES)
@pytest.mark.parametrize("priv", ALL_PRIVS)
def test_the_role_has_no_privilege_on_participant_tables(data_db, table, priv):
    """The point of the exercise. Not one of read, insert, update or delete on
    any participant table, checked as effective privilege so a grant slipped in
    via PUBLIC or a group role is caught, not just a direct GRANT."""
    if priv == "SELECT" and not _table_exists(data_db, table):
        pytest.skip(f"{table} does not exist on this database")
    assert not _has_priv(data_db, table, priv), (
        f"{RO_ROLE} can {priv} {table}; a prompt injection that reaches this "
        f"connection would inherit that access")


def _table_exists(conn, qualified: str) -> bool:
    schema, _, name = qualified.partition(".")
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s) IS NOT NULL", (qualified,))
        return cur.fetchone()[0]


def test_the_role_holds_exactly_one_table_grant(data_db):
    """The enumeration behind the spot-checks: SELECT on synthetic_advice and
    nothing else, over EVERY table in the database. A new grant to the role —
    to any table, by any route that shows up in role_table_grants — changes this
    set and fails here, which is how a widening of the role stops being silent."""
    with data_db.cursor() as cur:
        cur.execute(
            "SELECT table_schema, table_name, privilege_type "
            "FROM information_schema.role_table_grants "
            "WHERE grantee = %s ORDER BY 1, 2, 3", (RO_ROLE,))
        grants = {tuple(r) for r in cur.fetchall()}
    assert grants == {("public", "synthetic_advice", "SELECT")}, (
        f"{RO_ROLE} holds table grants beyond the intended "
        f"synthetic_advice/SELECT: {sorted(grants)}")


# ---------------------------------------------------------------------------
# The workflow half: the agent has exactly one tool
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def workflow():
    psycopg = pytest.importorskip("psycopg")
    try:
        with psycopg.connect(**N8N_DSN, connect_timeout=5) as c, c.cursor() as cur:
            cur.execute("SELECT nodes, connections, active FROM workflow_entity "
                        "WHERE id = %s", (WORKFLOW_ID,))
            row = cur.fetchone()
    except psycopg.OperationalError as exc:
        pytest.skip(f"n8n database unreachable ({exc.__class__.__name__})")
    if row is None:
        pytest.skip(f"workflow {WORKFLOW_ID} is not on this n8n instance")
    import json
    nodes, connections, active = row
    nodes = json.loads(nodes) if isinstance(nodes, str) else nodes
    connections = json.loads(connections) if isinstance(connections, str) else connections
    assert active, "the workflow this test describes is not the one serving residents"
    return {"nodes": {n["name"]: n for n in nodes}, "connections": connections}


def _ai_tool_sources_for(workflow, agent):
    """Every node wired into `agent` as an `ai_tool`. In n8n the connection is
    stored on the SOURCE (the tool), keyed by the connection type, so the tools
    of an agent are the sources whose `ai_tool` fan-out lands on it."""
    sources = []
    for src, conns in workflow["connections"].items():
        for group in conns.get("ai_tool", []):
            if any(edge["node"] == agent for edge in group):
                sources.append(src)
    return sources


def test_the_agent_exists(workflow):
    assert AGENT_NODE in workflow["nodes"], (
        f"{AGENT_NODE!r} is not in the workflow; this test can no longer locate "
        f"the agent whose tools it is meant to fence")


def test_search_energy_advice_is_the_agents_only_tool(workflow):
    """The load-bearing assumption. The database confinement is scoped to one
    tool reaching one read-only table; a second `ai_tool` on the agent reaches
    somewhere this test has never looked, so the least-privilege claim would
    have to be re-derived for it. Failing here forces that re-examination."""
    tools = _ai_tool_sources_for(workflow, AGENT_NODE)
    assert tools == [TOOL_NODE], (
        f"the AI Agent's ai_tool connections are {sorted(tools)}, not just "
        f"[{TOOL_NODE!r}]; a new tool has been wired to the agent and its data "
        f"reach must be reviewed before this test is updated")


def test_the_tool_runs_on_its_own_credential_not_the_shared_writer(workflow):
    """The wiring that makes the DB confinement actually apply. The tool must
    not be on the same Postgres credential as the writer nodes (Save User
    Message, the guardrail loggers, ...), because that credential is the
    full-CRUD role the whole change exists to keep it off. Asserted by
    disjointness rather than by a hardcoded id, so rotating the shared
    credential does not need editing here."""
    node = workflow["nodes"][TOOL_NODE]
    tool_cred = node.get("credentials", {}).get("postgres", {}).get("id")
    assert tool_cred, f"{TOOL_NODE} has no postgres credential attached"

    other_creds = set()
    for name, n in workflow["nodes"].items():
        if name == TOOL_NODE:
            continue
        if n.get("type") in ("n8n-nodes-base.postgres",
                             "n8n-nodes-base.postgresTool"):
            cid = n.get("credentials", {}).get("postgres", {}).get("id")
            if cid:
                other_creds.add(cid)
    assert tool_cred not in other_creds, (
        f"{TOOL_NODE} shares credential {tool_cred!r} with the writer nodes; "
        f"it is back on the full-CRUD role the read-only role replaced")
