"""PRIV-06/07/09/19/25 — sweep the real portal database for anything that
should never have crossed from the source.

These run against the ACTUAL built cube rather than a fixture. A fixture proves
the transform is capable of being safe; only the real artefact proves it was.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "etl"))

from maihome_etl.nlp.codebook import all_device_codes, all_topic_codes  # noqa: E402
from packages.privacy.thresholds import COHORT_FLOOR, MAX_FILTER_DEPTH  # noqa: E402
from packages.source_db import source_dsn  # noqa: E402

E = dotenv_values(ROOT / ".env.portal")
DSN = dict(host=E.get("PORTAL_DB_HOST", "127.0.0.1"),
           port=int(E.get("PORTAL_DB_PORT", 55432)),
           dbname=E["PORTAL_DB_NAME"], user="portal_api",
           password=E["PORTAL_API_PASS"])
SRC = source_dsn()

FORBIDDEN_COLUMNS = {
    "telegram_id", "username", "chat_id", "user_id", "name", "email",
    "text", "message", "answer", "raw", "meta", "postcode",
}

# `pc4` used to be on that list and is deliberately no longer. The change is a
# controller decision, recorded 2026-08-07, and it is a change of MECHANISM
# rather than a relaxation, so it is worth being precise about what replaced it.
#
# The structural ban said: the cube must not contain the four-digit postcode.
# That made the portal unable to answer the only question a housing association
# actually asks — "what about the streets I own" — because the finest thing the
# cube could express was "the Antwerp region", which spans a province.
#
# What protects a respondent was never the column's absence. A PC4 is an area of
# a few thousand households that the study collected and consented to; what
# would identify someone is a PUBLISHED COUNT for an area holding one person,
# and most areas here hold exactly one. So the ban is replaced by two
# tests that assert the property directly rather than by proxy:
#
#   test_stored_pc4_never_carries_the_letters  — nothing finer than PC4 is stored
#   test_profiles.py::test_association_withholds_single_person_areas
#                                              — nothing sub-k is ever published
#
# A proxy test is worth keeping only while it is cheaper than the real one.
# These are not more expensive, and unlike the ban they keep holding if someone
# adds a second postcode column tomorrow.


@pytest.fixture(scope="module")
def conn():
    with psycopg.connect(**DSN) as c:
        yield c


def all_text_values(conn, exclude_tables: set[str] = frozenset()) -> list[tuple[str, str, str]]:
    """Every text-ish value in every portal_agg table. (table, column, value)."""
    out = []
    with conn.cursor() as cur:
        cur.execute("""SELECT table_name, column_name FROM information_schema.columns
                        WHERE table_schema='portal_agg'
                          AND data_type IN ('text','character varying')""")
        cols = cur.fetchall()
        for tbl, col in cols:
            if tbl in exclude_tables:
                continue
            cur.execute(f'SELECT DISTINCT "{col}" FROM portal_agg."{tbl}" '
                        f'WHERE "{col}" IS NOT NULL')
            out.extend((tbl, col, r[0]) for r in cur.fetchall())
    return out


# ------------------------------------------------------------------ PRIV-06
def test_no_identifier_columns_exist(conn):
    with conn.cursor() as cur:
        cur.execute("""SELECT table_name, column_name FROM information_schema.columns
                        WHERE table_schema='portal_agg'""")
        found = {c.lower() for _, c in cur.fetchall()}
    leaked = found & FORBIDDEN_COLUMNS
    assert not leaked, f"portal_agg exposes identifier columns: {leaked}"


def test_respondent_surrogates_are_small_integers(conn):
    """rid must be a per-build ordinal, not a source primary key. Source user
    ids run to 360; leaking them would let two cubes be joined per individual."""
    with conn.cursor() as cur:
        cur.execute("""SELECT min(rid), max(rid), count(*) FROM portal_agg.respondent_dim
                        WHERE build_id = (SELECT id FROM portal_agg.build WHERE is_live)""")
        lo, hi, n = cur.fetchone()
    assert (lo, hi) == (1, n), f"rid is not a dense 1..n ordinal: {lo}..{hi} over {n} rows"


# ------------------------------------------------------------------ PRIV-07
def test_no_participant_free_text_reached_the_portal(conn):
    """Shingle every genuine free-text message in the source and assert none
    appears anywhere in portal_agg."""
    with psycopg.connect(**SRC) as s, s.cursor() as cur:
        cur.execute("""SELECT text FROM chat_history
                        WHERE direction='user'
                          AND text NOT LIKE '[button]%' AND text NOT LIKE '/%'""")
        messages = [r[0] for r in cur.fetchall() if r[0]]

    shingles = set()
    for m in messages:
        w = re.findall(r"\w+", m.lower())
        for i in range(len(w) - 4):
            shingles.add(" ".join(w[i:i + 5]))

    if not shingles:
        pytest.skip("no multi-word free text in source")

    # `advice` is excluded and then verified separately, below. It is static
    # reference content that predates the conversations (the corpus file is
    # dated 2026-03-24; the colliding message 2026-06-10), so a shared phrase
    # there is coincidence, not leakage — English advice about staying cool
    # legitimately contains "without running the AC all day". Excluding a table
    # from a leak test is only defensible when something else proves it clean,
    # which test_advice_is_verbatim_reference_data does.
    haystack = " \n ".join(v.lower() for _, _, v in
                           all_text_values(conn, exclude_tables={"advice"}))
    hits = [s for s in shingles if s in haystack]
    assert not hits, f"participant free text leaked into portal_agg: {hits[:3]}"


def test_advice_is_verbatim_reference_data_not_participant_derived(conn):
    """Every advice row in the portal must exist byte-identically in the source
    corpus. This is what licenses excluding `advice` from the shingle sweep: if
    nothing was rewritten, nothing participant-authored can have entered by
    that path."""
    with conn.cursor() as cur:
        cur.execute("""SELECT advice_id, text_en FROM portal_agg.advice
                        WHERE build_id = (SELECT id FROM portal_agg.build WHERE is_live)""")
        portal = dict(cur.fetchall())

    with psycopg.connect(**SRC) as s, s.cursor() as cur:
        cur.execute("SELECT id, suggestion FROM synthetic_advice")
        source = dict(cur.fetchall())

    assert portal, "no advice loaded"
    # Equality is asserted against demojibake(source), not source. The repair is
    # a pure, deterministic function of the source text, so the security
    # property this test exists for — that no participant-authored text can have
    # entered by this path — is unchanged: every character still traces to the
    # reference corpus.
    from maihome_etl.textfix import demojibake
    altered = [aid for aid, txt in portal.items()
               if demojibake(source.get(aid)) != txt]
    assert not altered, (
        f"{len(altered)} advice rows are not the source text (nor its mojibake "
        f"repair) — the portal is not serving reference data: {altered[:5]}")


# ------------------------------------------------------------------ PRIV-09
def test_no_postcode_anywhere(conn):
    """No PC4, and emphatically not a full six-character postcode."""
    pat = re.compile(r"\b[1-9][0-9]{3}\s?[A-Za-z]{2}\b")
    offenders = [(t, c, v) for t, c, v in all_text_values(conn) if pat.search(str(v))]
    assert not offenders, f"postcode-shaped value in portal_agg: {offenders[:3]}"


def test_the_quarantined_full_postcode_is_absent(conn):
    """The one respondent who volunteered a full six-character postcode must not
    have it anywhere in the cube.

    This asserted the literal string, which meant the value itself lived in the
    test file -- and therefore in any repository the tests are published to.
    A pattern is both safer and a stronger assertion: it catches ANY full Dutch
    postcode, including one a future respondent volunteers, rather than the one
    that happened to be known when this was written.
    """
    pat = re.compile(r"\b[1-9][0-9]{3}\s?[A-Za-z]{2}\b")
    haystack = " ".join(str(v) for _, _, v in all_text_values(conn))
    found = pat.findall(haystack)
    assert not found, f"a full six-character postcode reached the cube: {found[:3]}"


def test_region_codes_are_country_plus_one_digit(conn):
    """Never finer than PC1. A PC4 region would re-identify: most PC4s here
    contain exactly one respondent."""
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT region FROM portal_agg.respondent_dim "
                    "WHERE region IS NOT NULL")
        regions = [r[0] for r in cur.fetchall()]
    assert regions, "no regions built"
    for r in regions:
        assert re.fullmatch(r"(BE|NL)-[1-9]", r), f"region too fine-grained: {r}"


def test_stored_pc4_never_carries_the_letters(conn):
    """PC4 is stored; PC6 must never be.

    The two letters of a Dutch six-character postcode narrow an address to
    roughly twenty households, which is a different kind of data from the area
    the study asked for. '1234AB' is recovered as '1234' — the person is kept,
    the precision is not — and this asserts the discard actually happened rather
    than trusting the parser that did it.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT pc4 FROM portal_agg.respondent_dim "
                    "WHERE pc4 IS NOT NULL")
        codes = [r[0] for r in cur.fetchall()]
    assert codes, "no postcodes placed — the area filter would have nothing to select"
    bad = [c for c in codes if not re.fullmatch(r"[1-9][0-9]{3}", c)]
    assert not bad, f"stored postcode is not a bare PC4: {bad[:5]}"


def test_junk_postcode_values_never_became_regions(conn):
    """'/start' and the Dutch sentence must be quarantined, not coerced.

    Two, not the three this asserted before. The third was '1234AB', which is
    now recovered to its PC4 rather than discarded: a full postcode is too
    PRECISE, which is a reason to drop the two letters and not a reason to drop
    the respondent. The two that remain are genuinely not postcodes and no
    parser should invent geography for them.

    Scoped to the LIVE build, which the previous version was not. Counting
    across every retained build meant the older cubes' quarantines kept this
    green on their own, so the assertion would have gone on passing after the
    live build stopped satisfying it, and failed later for an unrelated reason
    when those builds were pruned.
    """
    with conn.cursor() as cur:
        cur.execute("""SELECT count(*) FROM portal_agg.respondent_dim
                        WHERE build_id = (SELECT id FROM portal_agg.build WHERE is_live)
                          AND region IS NULL""")
        quarantined = cur.fetchone()[0]
    assert quarantined == 2, (
        f"expected exactly 2 quarantined geographies (/start and the Dutch "
        f"sentence), found {quarantined}")


# ------------------------------------------------------------------ PRIV-08
def test_every_topic_code_is_in_the_frozen_taxonomy(conn):
    with conn.cursor() as cur:
        # Scoped to the LIVE build. Retained older builds legitimately carry
        # codes from a previous taxonomy version; the invariant is about what
        # the portal can actually emit, which is the live build alone.
        cur.execute("""SELECT DISTINCT topic_code FROM portal_agg.fact_concern
                        WHERE build_id = (SELECT id FROM portal_agg.build WHERE is_live)""")
        emitted = {r[0] for r in cur.fetchall()}
    assert emitted <= all_topic_codes(), f"topic outside taxonomy: {emitted - all_topic_codes()}"


def test_every_device_code_is_in_the_frozen_lexicon(conn):
    with conn.cursor() as cur:
        cur.execute("""SELECT DISTINCT device_code FROM portal_agg.fact_device_challenge
                        WHERE build_id = (SELECT id FROM portal_agg.build WHERE is_live)""")
        emitted = {r[0] for r in cur.fetchall()}
    assert emitted <= all_device_codes()


# ------------------------------------------------------------------ PRIV-12
def test_manifest_never_exceeds_depth_two(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT max(depth) FROM portal_agg.cohort_manifest")
        assert cur.fetchone()[0] <= MAX_FILTER_DEPTH


def test_manifest_marks_thin_cohorts_unpublishable(conn):
    """The manifest must be judged against the floor it was BUILT with, not the
    floor this test process happens to import.

    `publishable` is precomputed at build time. Under the research profile the
    floor is 1 and every cohort is legitimately publishable, so asserting the
    association floor here compares a cube against rules it was never built to.
    The cross-profile hazard that actually matters — a research cube served by
    an association API — is caught at API startup, not here.

    The manifest rows must be scoped to the build whose profile was just read,
    which they were not: the count ran over EVERY retained build. That is wrong
    in both directions. It fails on a mixed archive — one association build
    beside an older research one, which is what a profile change produces — and,
    worse, it passes vacuously whenever the LIVE build is research, because a
    floor of 1 makes `cohort_n < floor` unsatisfiable no matter what the other
    cubes in the archive contain.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT id, disclosure_profile FROM portal_agg.build WHERE is_live")
        row = cur.fetchone()
        if not row:
            pytest.skip("no published build")
        build_id, built_under = row
        floor = 1 if built_under == "research" else COHORT_FLOOR
        cur.execute("""SELECT count(*) FROM portal_agg.cohort_manifest
                        WHERE build_id = %s AND publishable AND cohort_n < %s""",
                    (build_id, floor))
        assert cur.fetchone()[0] == 0, (
            f"cohorts below the build-time floor of {floor} "
            f"(build {build_id}, profile {built_under!r}) are marked publishable")


def test_health_is_not_a_filter_dimension(conn):
    """PRIV-11. Health must be unexpressible as a filter, not merely suppressed
    — the pattern of refusals is itself a signal."""
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT jsonb_object_keys(filters) FROM portal_agg.cohort_manifest")
        dims = {r[0] for r in cur.fetchall()}
    assert not (dims & {"has_health", "health", "q5"}), f"health is filterable: {dims}"


# ------------------------------------------------------------ advice curation
def test_civil_defence_advice_is_excluded(conn):
    """An unfiltered ranking would tell a housing association its best
    investment is bomb-attack preparedness — those rows carry the highest
    feasibility scores in the source table."""
    with conn.cursor() as cur:
        cur.execute("""SELECT count(*) FROM portal_agg.advice
                        WHERE scenario ~* 'bomb|terror|chemical|nuclear|earthquake
                                           |war|pandemic|landslide|cyber'""")
        assert cur.fetchone()[0] == 0


def test_advice_is_flagged_as_not_expert_rated(conn):
    """3 of 5,770 rows were ever rated by a human. The UI must not imply a
    validated ranking."""
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_agg.advice WHERE expert_rated")
        assert cur.fetchone()[0] == 0
