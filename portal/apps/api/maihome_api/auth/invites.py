"""Invite codes — generation, normalisation, and single-use redemption.

Spec §6.1. The researcher issues codes out of band; a code is the gate on
registration and must be permanently unusable after one successful use.

Format: MAIH-XXXXX-XXXXX-XXXXX — 15 Crockford base32 symbols = 75 bits.

Why 75 bits: with 10 live codes, p(hit) per guess is 10/2**75 ~= 2.6e-22. At
10_000 guesses/second the expected time to a first hit is on the order of 1e10
years. The entropy defeats brute force outright; rate limiting is defence in
depth rather than the primary control.

Why Crockford base32: the alphabet omits I, L, O and U, so the symbols that get
confused when a code is read aloud or copied off a slide simply do not occur.
Normalisation then folds the mistakes people still make (I->1, O->0, U->V).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass

# Crockford base32. Deliberately excludes I, L, O, U.
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
assert len(_ALPHABET) == 32

_PREFIX = "MAIH"
_GROUPS = 3
_GROUP_LEN = 5
_SYMBOLS = _GROUPS * _GROUP_LEN  # 15 symbols x 5 bits = 75 bits
_ENTROPY_BYTES = 10  # 80 bits drawn, 75 consumed


class InviteCodeError(ValueError):
    """The supplied string is not a well-formed invite code."""


def generate_code() -> str:
    """Return a fresh code in display form, e.g. 'MAIH-4T9KX-2WQ7M-BNZ3H'.

    Drawn from secrets.token_bytes and sliced into 5-bit groups. Slicing a
    uniformly random bit string is itself uniform, so no rejection sampling is
    needed — unlike the common `secrets.choice(alphabet)` loop, this cannot be
    accidentally biased by an alphabet whose length is not a power of two.
    """
    raw = secrets.token_bytes(_ENTROPY_BYTES)
    bits = int.from_bytes(raw, "big")
    # Consume the top 75 bits of the 80 drawn.
    bits >>= _ENTROPY_BYTES * 8 - _SYMBOLS * 5

    symbols = []
    for i in range(_SYMBOLS):
        shift = (_SYMBOLS - 1 - i) * 5
        symbols.append(_ALPHABET[(bits >> shift) & 0x1F])

    groups = [
        "".join(symbols[i * _GROUP_LEN : (i + 1) * _GROUP_LEN]) for i in range(_GROUPS)
    ]
    return f"{_PREFIX}-" + "-".join(groups)


def normalise(code: str) -> str:
    """Fold a user-typed code to its canonical 15-symbol form.

    Accepts lower case, missing or extra dashes, surrounding whitespace, a
    missing MAIH prefix, and the classic transcription confusions. Raises
    InviteCodeError if the result is not exactly 15 valid symbols — callers
    treat that as an invalid code, never as a server error.
    """
    if not isinstance(code, str):
        raise InviteCodeError("code must be a string")

    s = "".join(code.split()).replace("-", "").replace("_", "").upper()

    if s.startswith(_PREFIX):
        s = s[len(_PREFIX) :]

    # Transcription folding. Applied AFTER prefix stripping so the I in MAIH is
    # never rewritten.
    s = s.translate(str.maketrans({"I": "1", "L": "1", "O": "0", "U": "V"}))

    if len(s) != _SYMBOLS:
        raise InviteCodeError(f"expected {_SYMBOLS} symbols, got {len(s)}")
    if any(ch not in _ALPHABET for ch in s):
        raise InviteCodeError("contains a symbol outside the Crockford alphabet")
    return s


def code_prefix(code: str) -> str:
    """First 4 canonical symbols, stored so an admin can reconcile a code with
    its label without the plaintext ever being persisted. 4 symbols is 20 bits,
    leaving 55 — still far beyond brute force."""
    return normalise(code)[:4]


def hash_code(code: str, pepper: bytes) -> bytes:
    """HMAC-SHA256(pepper, normalised_code).

    A keyed hash, not a password KDF, and that asymmetry with password storage
    is deliberate:

    * Lookup must be deterministic — the code *is* the lookup key — so per-row
      salts are impossible. Argon2 would force a full table scan on every
      registration attempt.
    * At 75 bits there is no dictionary to defend against, so a work factor
      buys nothing.
    * The realistic threat is a read-only database compromise (a leaked
      pg_dump, adminer, a SELECT-only injection). The pepper lives in the
      application environment, not the database, so that attacker still cannot
      mint a working code.
    """
    if not pepper:
        raise ValueError("INVITE_PEPPER is empty — refusing to hash with a null key")
    return hmac.new(pepper, normalise(code).encode("ascii"), hashlib.sha256).digest()


@dataclass(frozen=True)
class RedeemedInvite:
    id: str
    granted_role: str
    tenant_id: str | None
    label: str | None


# The redemption statement. This exact shape matters.
#
# Under READ COMMITTED a second concurrent transaction blocks on the row lock,
# then re-evaluates its WHERE clause against the newly committed row version
# (EvalPlanQual). status='issued' no longer holds, so it updates zero rows.
# Exactly one winner, with no explicit locking and no retry loop.
#
# NEVER `SELECT ... WHERE status='issued'` followed by `UPDATE` — that is the
# textbook TOCTOU race and two requests will both succeed.
# NEVER `SELECT ... FOR UPDATE` then `UPDATE` — correct, but two round trips and
# one careless refactor away from the broken version above.
REDEEM_SQL = """
UPDATE portal_auth.invite_code
   SET status      = 'redeemed',
       redeemed_at = now(),
       redeemed_by = %(account_id)s
 WHERE code_hash   = %(code_hash)s
   AND status      = 'issued'
   AND (expires_at IS NULL OR expires_at > now())
RETURNING id, granted_role, tenant_id, label
"""


def redeem(cur, code_hash: bytes, account_id: str) -> RedeemedInvite | None:
    """Atomically consume a code. Returns None if it was invalid, already
    redeemed, revoked or expired — the caller must not distinguish those cases
    to the client beyond a single "invalid or already used" response.

    Must be called inside the same transaction as the account INSERT so that a
    failure of either rolls back both.
    """
    cur.execute(REDEEM_SQL, {"code_hash": code_hash, "account_id": account_id})
    row = cur.fetchone()
    if row is None:
        return None
    return RedeemedInvite(
        id=str(row[0]), granted_role=row[1],
        tenant_id=str(row[2]) if row[2] else None, label=row[3],
    )
