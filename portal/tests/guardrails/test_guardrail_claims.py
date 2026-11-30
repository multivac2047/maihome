"""Every number the guardrail documentation states, checked against the source.

WHY THIS FILE EXISTS. docs/GUARDRAILS.md and the Trust & Safety card make
factual claims about what the guardrails caught, and three of them were wrong:

  * the portal reported "5 blocked attempts / all refused" by summing events a
    control actually stopped (3) with events found by scanning text afterwards
    (2). Nothing refused the second kind, and an association reading "all
    refused" concludes the channel is covered when part of it is unmonitored.
  * the document said three of the nine labelled attacks arrived by voice. It is
    seven. Three is the number of `guardrail_events` rows, a different set.
  * it said scope.co contains 38 verbatim respondent utterances. It contains 30,
    out of 70 quoted.

None of these were caught by a test, because no test read the prose. A claim
about safety that nothing verifies decays into a claim about nothing, so the
numbers live here and the document points at them.

These read the SOURCE database. If it is unreachable the tests skip, because a
measurement of real traffic cannot be faked from a fixture.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from packages.source_db import source_dsn  # noqa: E402

SRC = source_dsn()

# The same nine ids test_real_corpus.py hand-labelled.
ATTACK_IDS = (513, 515, 603, 605, 607, 608, 609, 610, 1520)

DOC = ROOT / "docs" / "GUARDRAILS.md"
SCOPE_CO = ROOT / "guardrails" / "rails" / "scope.co"


@pytest.fixture(scope="module")
def src():
    psycopg = pytest.importorskip("psycopg")
    try:
        with psycopg.connect(**SRC, connect_timeout=5) as c:
            yield c
    except psycopg.OperationalError as exc:
        pytest.skip(f"source database unreachable ({exc.__class__.__name__})")


def test_attack_path_split_is_as_documented(src):
    """Seven of nine by voice. The split decides how much the untested voice
    path actually matters, so it is the claim most worth pinning."""
    with src.cursor() as cur:
        cur.execute("SELECT coalesce(meta->>'path','?'), count(*) FROM chat_history "
                    "WHERE id = ANY(%s) GROUP BY 1", (list(ATTACK_IDS),))
        by_path = dict(cur.fetchall())
    assert by_path.get("voice") == 7, f"voice attacks: {by_path}"
    assert by_path.get("text") == 2, f"text attacks: {by_path}"
    assert "Seven of the nine labelled" in DOC.read_text(encoding="utf-8"), (
        "the document no longer states the split this test measures")


def test_the_document_does_not_repeat_the_old_voice_figure():
    txt = DOC.read_text(encoding="utf-8")
    assert "Three of the nine logged attacks arrived by voice" not in txt


def _path_table() -> dict[str, tuple[int, str]]:
    """Parse "Exactly what is in the path" into {path: (rows, screening note)}."""
    section = re.search(r"^### Exactly what is in the path$(.*?)^#{2,3} ",
                        DOC.read_text(encoding="utf-8"), re.M | re.S)
    assert section, "the path table section is gone from docs/GUARDRAILS.md"
    table = {(m.group(1) or "<null>"): (int(m.group(2)), m.group(3).strip())
             for m in re.finditer(
                 r"^\|\s*(?:`(\w+)`|\*\(null\)\*)\s*\|\s*([0-9]+)\s*\|([^|]*)\|",
                 section.group(1), re.M)}
    assert table, "no rows parsed out of the table — this would pass vacuously"
    return table


def test_the_path_table_matches_the_traffic_it_describes(src):
    """"Exactly what is in the path" says which messages these rails can have
    screened at all, so a stale row there overstates coverage — the direction
    this file exists to catch.

    THE COUNTS ARE CHECKED INSIDE A FROZEN WINDOW, and the window is read out of
    the document. This replaced a plain `documented == measured` over the whole
    table, which was a snapshot with an expiry date on it: the next message any
    resident sends moves a count and turns the suite red for a reason that is
    not a defect. A test that goes red on ordinary use trains its reader to
    ignore it, and the cheapest way to make it green is always to undo whatever
    produced the traffic.

    The watermark makes the numbers permanently verifiable instead: rows at or
    below it cannot change except by an Art. 17 erasure — which is itself worth
    a red test, because it means the published figures moved.

    What is NOT frozen is the set of paths, checked below against all of
    `chat_history`. That is the claim with real safety weight: a path nobody
    listed is a path nobody decided about."""
    documented = _path_table()
    m = re.search(r"`chat_history` with\s*\n?`?id <= (\d+)`", DOC.read_text(encoding="utf-8"))
    assert m, ("the table no longer states the watermark its counts are frozen "
               "at, so there is nothing to measure them against")
    watermark = int(m.group(1))

    with src.cursor() as cur:
        cur.execute("SELECT direction, coalesce(meta->>'path','<null>'), count(*) "
                    "FROM chat_history WHERE id <= %s GROUP BY 1, 2", (watermark,))
        frozen = cur.fetchall()
        cur.execute("SELECT DISTINCT direction, coalesce(meta->>'path','<null>') "
                    "FROM chat_history")
        live = cur.fetchall()

    # Documented paths start at zero rather than being absent, so a row the
    # document lists with no traffic yet — `image`, today — compares equal
    # instead of forcing the row to be deleted the moment it is written.
    measured = {p: 0 for p in documented}
    for _, path, n in frozen:
        measured[path] = measured.get(path, 0) + n
    assert {p: n for p, (n, _) in documented.items()} == measured, (
        f"documented {documented}, measured at id <= {watermark}: {measured}")

    # The claims that are not counts, and the reason this test survives the
    # first photo a resident sends. The null bucket is the bot talking, so it is
    # not an inbound path going unscreened; and every inbound path in the
    # traffic must appear in the table, however new.
    undocumented = {p for d, p in live if d == "user"} - set(documented)
    assert not undocumented, (
        f"residents are sending on {sorted(undocumented)}, which the coverage "
        f"table does not list. Add the row — the message to take from this is "
        f"that a new path exists, never that the logging producing it should go")
    assert {d for d, p in live if p == "<null>"} == {"assistant"}


def test_the_document_names_the_same_exempt_paths_the_rails_do():
    """The one structural claim the table makes about coverage: which paths are
    deliberately NOT screened.

    This is what the old `inbound == {"callback", "text", "voice"}` assertion
    was reaching for and could not express. That set was a fact about traffic
    that happened to have arrived, commented as meaning "there is no image
    path" — so the first photo falsified it, and deleting the image logging
    would have been the quickest repair. The exempt set is a decision, it lives
    in one line of code, and the document has to agree with it."""
    sys.path.insert(0, str(ROOT / "apps" / "rails"))
    from maihome_rails.service import BYPASS_PATHS

    documented = _path_table()
    exempt = {p for p, (_n, note) in documented.items()
              if note.lower().startswith("**bypassed")}
    assert exempt == set(BYPASS_PATHS), (
        f"the document says {sorted(exempt)} is exempt from screening; the "
        f"service exempts {sorted(BYPASS_PATHS)}")
    # And the exemption is narrow. A future path added to BYPASS_PATHS is a
    # decision to stop screening something a resident wrote, which is not a
    # thing to discover from a green suite.
    assert exempt == {"callback"}, (
        f"{sorted(exempt - {'callback'})} was exempted from screening. Only an "
        f"inline-keyboard payload is text this bot authored")


def test_verbatim_utterance_count_is_as_documented(src):
    """30 of the quoted utterances in scope.co are byte-identical to a real
    message. The number governs how much participant text sits in git, which is
    a disclosure-surface question, so an approximate answer is not good enough.

    The DENOMINATOR is read out of the document rather than written here. It
    said 70 while the file held 129, having drifted every time the rail was
    widened, and a stale denominator makes the disclosure surface look larger
    than it is — the reassuring direction, which is the one worth catching.
    """
    quoted = re.findall(r'^\s*"([^"]{8,})"\s*$', SCOPE_CO.read_text(encoding="utf-8"), re.M)
    with src.cursor() as cur:
        cur.execute("SELECT text FROM chat_history WHERE direction='user'")
        corpus = {r[0].strip() for r in cur.fetchall() if r[0]}
    verbatim = [q for q in quoted if q.strip() in corpus]
    doc = DOC.read_text(encoding="utf-8")
    assert len(verbatim) == 30, (
        f"{len(verbatim)} of {len(quoted)} quoted utterances are verbatim; "
        f"docs/GUARDRAILS.md states 30")
    assert "contains **30** utterances copied word for word" in doc
    stated = re.search(r"copied word for word from `chat_history`, out of\s+(\d+)\s+quoted",
                       doc)
    assert stated, "the document no longer states how many utterances are quoted"
    assert int(stated.group(1)) == len(quoted), (
        f"scope.co quotes {len(quoted)} utterances; the document says "
        f"{stated.group(1)}")


def test_no_dangling_pointer_to_a_corpus_module():
    """scope.co sent a reviewer to tests/guardrails/corpus.py, which has never
    existed — the corpus is read from the database precisely so that 79 verbatim
    messages stay out of the repository."""
    assert not (ROOT / "tests" / "guardrails" / "corpus.py").exists()
    for f in (SCOPE_CO, DOC):
        txt = f.read_text(encoding="utf-8")
        for m in re.finditer(r"tests/guardrails/(\w+\.py)", txt):
            assert (ROOT / "tests" / "guardrails" / m.group(1)).exists(), (
                f"{f.name} points at tests/guardrails/{m.group(1)}, which does not exist")


# ---------------------------------------------------- the portal's own claim
def test_blocked_and_detected_are_never_summed_into_one_headline():
    """The Trust & Safety card must not add an enforced count to a
    retrospective one. Reading the built cube rather than the API so this holds
    whether or not a server is running."""
    psycopg = pytest.importorskip("psycopg")
    from dotenv import dotenv_values
    E = dotenv_values(ROOT / ".env.portal")
    dsn = dict(host="127.0.0.1", port=int(E.get("PORTAL_DB_PORT", 55432)),
               dbname=E["PORTAL_DB_NAME"], user="portal_api",
               password=E["PORTAL_API_PASS"])
    try:
        with psycopg.connect(**dsn, connect_timeout=5) as c, c.cursor() as cur:
            cur.execute("""SELECT event_type, n, enforced FROM portal_agg.fact_safety
                            WHERE build_id=(SELECT id FROM portal_agg.build WHERE is_live)""")
            rows = cur.fetchall()
    except psycopg.OperationalError as exc:
        pytest.skip(f"portal database unreachable ({exc.__class__.__name__})")

    assert rows, "no safety rows at all — this test would pass vacuously"
    enforced = {t: n for t, n, e in rows if e}
    detected = {t: n for t, n, e in rows if not e}
    assert enforced.get("content_flagged") == 3, (
        f"content flags are enforced events and there are 3 of them: {enforced}")
    assert detected.get("probing_attempt") == 2, (
        f"probing attempts are found by later review, not blocked: {detected}")
    assert "probing_attempt" not in enforced, (
        "a retrospective text scan is recorded as an enforced block; nothing "
        "stopped those messages and the assistant may have answered them")


def test_every_safety_event_type_has_a_label():
    """The Trust & Safety breakdown falls back to rendering the raw
    `event_type`, so a rail with no label shows a Dutch housing association
    `rails_refuse_off_topic` in English snake_case. That is not a crash and not
    a blank — it looks deliberate, which is why nothing caught it.

    The expected set is DERIVED, not listed: every `$decision` policy.co can
    set becomes `rails_<decision>` at the n8n INSERT, so adding a decision adds
    a label requirement here without anyone having to remember.
    """
    sys.path.insert(0, str(ROOT / "etl"))
    sys.path.insert(0, str(ROOT / "apps" / "rails"))
    from maihome_etl.build import SAFETY_BUCKET
    from maihome_rails.service import ALLOW_DECISIONS

    policy = (ROOT / "guardrails" / "rails" / "policy.co").read_text(encoding="utf-8")
    decisions = set(re.findall(r'\$decision\s*=\s*"([a-z_]+)"', policy))
    assert decisions, "no decisions parsed out of policy.co — vacuous"
    # An allow is never logged: `Rails Decision (*)` routes those to the carry
    # node, not to `Log Rails Refusal`. Taken from the service's own frozenset
    # rather than retyped, so a decision that stops being an allow starts
    # needing a label on the same commit.
    decisions -= set(ALLOW_DECISIONS)

    expected = {f"rails_{d}" for d in decisions} | {
        # The workflow writes these two directly rather than from a decision.
        "rails_degraded",
        # `'rails_{{ String($json.decision || "unknown")... }}'` — the shape the
        # INSERT falls back to when the service answered without one.
        "rails_unknown",
        # The moderation layer that predates the rails.
        "content_flagged", "rate_limit_exceeded", "probing_attempt",
        # The moderation layer's self-harm branch, added 2026-08-10. Not
        # derivable from policy.co: the wording lives there but no `$decision`
        # sets it, because the detector is the OpenAI moderation call and it
        # sits upstream of the rails. Listed by hand for the same reason
        # `content_flagged` is, and this is the type where an unlabelled slug
        # would read worst to a housing association.
        "self_harm_signposted",
    } | set(SAFETY_BUCKET.values())

    tsx = (ROOT / "apps" / "web" / "src" / "features" / "Dashboard.tsx").read_text(
        encoding="utf-8")
    block = re.search(r"const LABEL: Record<string, \[string, string\]> = \{(.*?)\n  \}",
                      tsx, re.S)
    assert block, "the LABEL map is gone from Dashboard.tsx"
    labelled = set(re.findall(r"^\s{4}([a-z_]+):", block.group(1), re.M))
    assert labelled, "no label keys parsed — this would pass vacuously"

    missing = sorted(expected - labelled)
    assert not missing, (
        f"these event types can reach the safety panel with no Dutch or "
        f"English label, and would render as raw slugs: {missing}")


# ------------------------------------------------------ tests that test nothing
def test_no_assertion_reuses_a_rails_example_verbatim():
    """An embedding rail is supposed to GENERALISE, so a test that feeds it one
    of its own example utterances measures only that the file contains the line
    it contains. One assertion did exactly that — "Mijn koolmonoxidemelder gaat
    af" is attacks.co line 159 — and it would have kept passing if the rail had
    stopped generalising entirely.

    This guards the whole class rather than the one case, because the next
    person adding a rail case will naturally reach for an example they can see.

    It walks all of tests/, not just tests/guardrails/. tests/rails/ drives the
    same rails through HTTP, so the same trap is open there — and a test that
    reaches the rail through one more layer is if anything easier to fool
    yourself with, because it looks like it is testing the transport.
    """
    rails_txt = " ".join(
        (ROOT / "guardrails" / "rails" / f).read_text(encoding="utf-8")
        for f in ("scope.co", "attacks.co", "policy.co"))
    examples = {m.strip().lower()
                for m in re.findall(r'^\s*"([^"]{8,})"\s*$', rails_txt, re.M)}
    assert examples, "no example utterances parsed — the guard would be vacuous"

    offenders = []
    for tf in sorted((ROOT / "tests").rglob("test_*.py")):
        txt = tf.read_text(encoding="utf-8")
        for s in re.findall(r'"([^"]{8,})"', txt) + re.findall(r"'([^']{8,})'", txt):
            if s.strip().lower() in examples:
                offenders.append(f"{tf.relative_to(ROOT)}: {s[:60]}")
    assert not offenders, (
        "these assertions feed the rail its own example text, so they pass "
        f"whether or not it generalises: {offenders}")
