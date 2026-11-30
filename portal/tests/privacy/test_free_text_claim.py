"""The portal's promise about conversation text, and the scope it is true in.

WHY THIS FILE EXISTS. Two places in the API told a reader that conversation
text is not stored:

    main.py       "Conversation text is never stored or displayed."
    panels.py     "no conversation text is stored or shown"

Both were unscoped absolutes and both were false. The messages ARE stored, in
three places, and this module measures all three so that the claim can never
quietly drift back to the absolute while the corpus that falsifies it is still
sitting on the same host:

  * `maihome_data.chat_history` holds every message. The ETL's own free-text
    selection reads verbatim utterances out of it, classifies them and discards
    the text (`build.py`, "S4/S5 — free text"), but the source rows stay.
  * `guardrail_events.details` carries the resident's own words. The three live
    rows each hold a `transcript_snippet`, written by the n8n moderation layer.
    The rails loggers in workflow `sPM7wqdD5XfGZN7q` add `user_text_snippet` /
    `transcript_snippet` too — up to 500 characters — but since 2026-08-09 only
    for the four adversarial and hazard decisions, where the message is the
    evidence the row exists for. An off-topic refusal, a redirect and an
    unrecognised decision keep a length and no text (`docs/GUARDRAILS.md`
    § What the safety log keeps of a message). So the store is smaller than it
    was and it is not empty, which is what (4) below measures.
  * `guardrails/rails/scope.co` quotes utterances word for word into a tracked
    file, which `test_guardrail_claims.py` counts.

WHAT IS TRUE is the scoped version: nothing this portal publishes is a
participant's words, and the cube has no field that could carry them — which is
`test_no_leakage.py::test_no_identifier_columns_exist`, where `text`, `message`
and `answer` are all forbidden column names. So the fix was to scope the
sentence, not to weaken it, and the tests below pin the scope from both ends:
the copy must stay scoped (1-3), and the corpus it now points at must still be
there (4). If (4) ever goes empty the claim could honestly be widened again —
but nobody should widen it on memory.
"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api"))
sys.path.insert(0, str(ROOT / "etl"))

from packages.source_db import source_dsn  # noqa: E402

# The wordings that were wrong, in both languages and in both files. Matched
# case-insensitively against copy the reader actually receives.
RETIRED = (
    "never stored or displayed",
    "nooit opgeslagen of getoond",
    "is stored or shown",
    "niet opgeslagen of getoond",
)

# A scoping phrase has to bind the promise to something — the published cube,
# this portal, a page a reader can open. Bare "published" is not on the list on
# purpose: "conversation text is never published or stored" would satisfy it
# while making the same unscoped claim again.
SCOPED = ("published data", "published in this portal", "published here",
          "on any page",
          "gepubliceerde gegevens", "in dit portaal", "hier wordt",
          "op enige pagina")


def _unscoped(text: str) -> list[str]:
    low = text.lower()
    return [p for p in RETIRED if p in low]


def _has_scope(text: str) -> bool:
    low = text.lower()
    return any(p in low for p in SCOPED)


# ------------------------------------------------------------------------- 1
def test_the_concerns_figure_note_is_scoped():
    """`concerns_figure` is pure, so this asserts the real served string."""
    from maihome_api.panels import concerns_figure

    # `labels` maps cell key -> (en, nl) and falls back to the key. The note is
    # a constant of the figure, so nothing here needs a real codebook.
    fig = concerns_figure(rows=[("mould", "asserted_defect", 7)],
                          labels={}, denom=40)
    for lang, note in (("en", fig.note_en), ("nl", fig.note_nl)):
        assert not _unscoped(note), (
            f"concerns note ({lang}) claims conversation text is not stored: "
            f"{_unscoped(note)}. It is — see this module's docstring. Scope the "
            f"claim to what this portal publishes.")
        assert _has_scope(note), (
            f"concerns note ({lang}) has no scope: {note!r}")


# ------------------------------------------------------------------------- 2
def test_the_methodology_copy_is_scoped():
    """Read out of `methodology`'s own source.

    The strings are built inside the endpoint from live counts, so there is no
    constant to import and no way to evaluate them without a database. Reading
    the function rather than the file means a move or a rename fails loudly
    instead of silently passing over an empty search.
    """
    from maihome_api.main import methodology

    src = inspect.getsource(methodology)
    assert "free_text_policy_en" in src and "free_text_policy_nl" in src, (
        "the free-text policy copy has left methodology(); this test no longer "
        "guards it. Point it at wherever the copy moved.")
    # Comment lines are dropped before matching: the comment above this copy
    # quotes the retired sentence in order to explain why it was retired, and a
    # note nobody is served must not read as the claim itself.
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    found = _unscoped(code)
    assert not found, (
        f"methodology() states an unscoped absolute about conversation text: "
        f"{found}. See this module's docstring for the three stores that "
        f"falsify it.")


# ------------------------------------------------------------------------- 3
def test_the_served_methodology_payload_is_scoped():
    """The strongest form: what a logged-in reader is actually sent."""
    sys.path.insert(0, str(ROOT / "tests" / "api"))
    from _live import API, login  # noqa: E402

    s = login()
    r = s.get(f"{API}/api/meta/methodology", timeout=10)
    assert r.status_code == 200, r.text
    body = r.json()
    for key in ("free_text_policy_en", "free_text_policy_nl",
                "not_collected_en", "not_collected_nl"):
        text = body[key]
        assert not _unscoped(text), (
            f"{key} as served: {_unscoped(text)} in {text!r}")
        assert _has_scope(text), f"{key} as served has no scope: {text!r}"


# ------------------------------------------------------------------------- 4
def test_the_stores_the_claim_no_longer_denies_still_hold_text():
    """Non-vacuity. Measured, not asserted from memory.

    Skips only when the source database is unreachable, which is the same
    condition every other source-touching test here skips on.
    """
    psycopg = pytest.importorskip("psycopg")
    try:
        conn = psycopg.connect(**source_dsn(), connect_timeout=5)
    except psycopg.OperationalError as e:
        pytest.skip(f"source database unreachable: {e}")

    with conn, conn.cursor() as cur:
        # The ETL's own predicate, copied from build.py so the two stay
        # comparable: genuine utterances, not button telemetry or slash
        # commands or the '[image]' placeholder.
        cur.execute("""SELECT count(*) FROM chat_history
                        WHERE direction='user'
                          AND text NOT LIKE '[button]%' AND text NOT LIKE '/%'
                          AND text <> '[image]'""")
        free_text = cur.fetchone()[0]

        cur.execute("""SELECT count(*) FROM guardrail_events
                        WHERE details ? 'transcript_snippet'
                           OR details ? 'user_text_snippet'""")
        snippets = cur.fetchone()[0]

    assert free_text > 0, (
        "chat_history holds no free text. If that is real and permanent the "
        "portal's claim could be widened — but check the other two stores and "
        "the retention policy first, and change the copy deliberately.")
    assert snippets > 0, (
        "no guardrail_events row carries a resident's words. The moderation "
        "layer writes transcript_snippet and the rails loggers write "
        "user_text_snippet for the four adversarial/hazard decisions; if this "
        "is zero, check whether the rails stopped LOGGING rather than stopped "
        "storing text, and whether the three 2026-04-26 moderation rows are "
        "still present.")

    quoted = (ROOT / "guardrails" / "rails" / "scope.co").read_text("utf-8")
    assert '"' in quoted, "scope.co quotes nothing; check the path"
