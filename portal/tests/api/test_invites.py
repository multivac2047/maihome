"""Invite code invariants. These are a required CI gate.

The single-use guarantee is the one property the researcher asked for by name:
"once used those codes should be not useable any more". A test that only checks
the happy path would pass against a TOCTOU-racy implementation, so the
concurrency case below is the one that actually matters.
"""
from __future__ import annotations

import base64
import os
import sys
import threading
import uuid
from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values
from hypothesis import given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from maihome_api.auth.invites import (  # noqa: E402
    InviteCodeError, code_prefix, generate_code, hash_code, normalise, redeem,
)

ENV = dotenv_values(ROOT / ".env.portal")
PEPPER = base64.b64decode(ENV["INVITE_PEPPER"])
DSN = dict(host=ENV.get("PORTAL_DB_HOST", "127.0.0.1"),
           port=int(ENV.get("PORTAL_DB_PORT", 55432)),
           dbname=ENV["PORTAL_DB_NAME"], user="portal_api",
           password=ENV["PORTAL_API_PASS"])


# --------------------------------------------------------------------------
# Format and normalisation
# --------------------------------------------------------------------------

def test_generated_code_shape():
    for _ in range(200):
        c = generate_code()
        assert c.startswith("MAIH-")
        assert len(normalise(c)) == 15


def test_alphabet_excludes_confusable_symbols():
    """I, L, O and U must never appear — they are what people mistype."""
    joined = "".join(normalise(generate_code()) for _ in range(500))
    assert not (set(joined) & set("ILOU"))


@given(st.integers(min_value=0, max_value=10**6))
@settings(max_examples=50, deadline=None)
def test_generated_codes_are_distinct(_seed):
    a, b = generate_code(), generate_code()
    assert a != b


@pytest.mark.parametrize("variant", [
    "MAIH-58JXX-J3Z4R-5966Z",       # canonical
    "maih-58jxx-j3z4r-5966z",       # lower case
    "  MAIH 58JXX J3Z4R 5966Z  ",   # spaces
    "58JXX-J3Z4R-5966Z",            # prefix omitted
    "58JXXJ3Z4R5966Z",              # bare
])
def test_normalisation_accepts_realistic_user_input(variant):
    assert normalise(variant) == "58JXXJ3Z4R5966Z"


def test_transcription_confusions_fold():
    """O->0, I->1, L->1, U->V. Someone reading a code off a slide."""
    assert normalise("OIL" + "0" * 12) == "011" + "0" * 12
    assert normalise("U" + "0" * 14) == "V" + "0" * 14


def test_prefix_stripping_does_not_eat_the_I_in_MAIH():
    """Regression guard: folding must run AFTER the prefix is removed, or the
    I in MAIH becomes a 1 and the code is corrupted."""
    code = "MAIH-58JXX-J3Z4R-5966Z"
    assert normalise(code) == normalise(code.replace("MAIH-", ""))


@pytest.mark.parametrize("bad", ["", "MAIH-TOO-SHORT", "!" * 15, "A" * 14, "A" * 16])
def test_malformed_codes_raise(bad):
    with pytest.raises(InviteCodeError):
        normalise(bad)


# --------------------------------------------------------------------------
# Hashing
# --------------------------------------------------------------------------

def test_hash_is_deterministic_and_pepper_dependent():
    c = generate_code()
    assert hash_code(c, PEPPER) == hash_code(c, PEPPER)
    assert hash_code(c, PEPPER) != hash_code(c, b"different pepper")


def test_hash_is_invariant_to_user_formatting():
    c = generate_code()
    assert hash_code(c, PEPPER) == hash_code(c.lower().replace("-", ""), PEPPER)


def test_empty_pepper_refused():
    """A null key would make every hash forgeable. Fail loudly, not quietly."""
    with pytest.raises(ValueError):
        hash_code(generate_code(), b"")


def test_plaintext_never_recoverable_from_stored_columns():
    c = generate_code()
    assert code_prefix(c) in normalise(c)
    assert len(code_prefix(c)) == 4          # 20 bits revealed, 55 remain
    assert normalise(c) not in hash_code(c, PEPPER).hex()


# --------------------------------------------------------------------------
# Redemption — the guarantee the researcher asked for
# --------------------------------------------------------------------------

@pytest.fixture
def seeded_code():
    """Insert one live code; yield (plaintext, hash); clean up after."""
    code = generate_code()
    h = hash_code(code, PEPPER)
    with psycopg.connect(**DSN) as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM portal_auth.tenant WHERE slug='pilot'")
        tenant = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO portal_auth.invite_code
                 (code_hash, code_prefix, label, granted_role, tenant_id, status)
               VALUES (%s,%s,'test','association_user',%s,'issued')""",
            (h, code_prefix(code), tenant))
        conn.commit()
    yield code, h
    with psycopg.connect(**DSN) as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM portal_auth.invite_code WHERE code_hash=%s", (h,))
        cur.execute("DELETE FROM portal_auth.account WHERE email_norm LIKE %s",
                    ("%@example.org",))
        conn.commit()


def _make_account(cur, email: str) -> str:
    """Emails are uniquified per run. Without this the suite passes once and
    then fails forever on the UNIQUE constraint — a re-runnable suite is worth
    more than a tidy-looking address."""
    email = f"{uuid.uuid4().hex[:12]}+{email}"
    cur.execute(
        """INSERT INTO portal_auth.account (email_norm, email_display, password_hash)
           VALUES (%s,%s,'$argon2id$stub') RETURNING id""", (email, email))
    return str(cur.fetchone()[0])


def test_code_redeems_once(seeded_code):
    _code, h = seeded_code
    with psycopg.connect(**DSN) as conn, conn.cursor() as cur:
        acct = _make_account(cur, "first@example.org")
        assert redeem(cur, h, acct) is not None
        conn.commit()


def test_second_redemption_fails(seeded_code):
    """The headline requirement: a spent code is dead."""
    _code, h = seeded_code
    with psycopg.connect(**DSN) as conn, conn.cursor() as cur:
        a1 = _make_account(cur, "one@example.org")
        assert redeem(cur, h, a1) is not None
        conn.commit()
    with psycopg.connect(**DSN) as conn, conn.cursor() as cur:
        a2 = _make_account(cur, "two@example.org")
        assert redeem(cur, h, a2) is None, "a spent code was accepted a second time"
        conn.rollback()


def test_concurrent_redemption_yields_exactly_one_winner(seeded_code):
    """Two registrations race on the same code at the same instant.

    This is the test that distinguishes the conditional UPDATE from the
    SELECT-then-UPDATE that a reasonable person would write first. Under READ
    COMMITTED the loser blocks on the row lock, re-evaluates its WHERE against
    the committed row, sees status<>'issued', and updates zero rows.
    """
    _code, h = seeded_code
    results: list[bool] = []
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def attempt(n: int) -> None:
        with psycopg.connect(**DSN) as conn:
            conn.autocommit = False
            with conn.cursor() as cur:
                acct = _make_account(cur, f"racer{n}@example.org")
                barrier.wait(timeout=10)          # maximise overlap
                got = redeem(cur, h, acct) is not None
            if got:
                conn.commit()
            else:
                conn.rollback()
            with lock:
                results.append(got)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in (1, 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert sum(results) == 1, f"expected exactly one winner, got {sum(results)} of {results}"


def test_revoked_code_cannot_redeem(seeded_code):
    _code, h = seeded_code
    with psycopg.connect(**DSN) as conn, conn.cursor() as cur:
        cur.execute("UPDATE portal_auth.invite_code SET status='revoked' WHERE code_hash=%s", (h,))
        conn.commit()
        acct = _make_account(cur, "revoked@example.org")
        assert redeem(cur, h, acct) is None
        conn.rollback()


def test_expired_code_cannot_redeem(seeded_code):
    _code, h = seeded_code
    with psycopg.connect(**DSN) as conn, conn.cursor() as cur:
        cur.execute("""UPDATE portal_auth.invite_code
                          SET expires_at = now() - interval '1 day'
                        WHERE code_hash=%s""", (h,))
        conn.commit()
        acct = _make_account(cur, "expired@example.org")
        assert redeem(cur, h, acct) is None
        conn.rollback()


def test_unknown_code_returns_none():
    with psycopg.connect(**DSN) as conn, conn.cursor() as cur:
        acct = _make_account(cur, "nobody@example.org")
        assert redeem(cur, h_unknown := hash_code(generate_code(), PEPPER), acct) is None
        assert h_unknown  # silence linters
        conn.rollback()
