"""Self-service authentication: signup without an invite, and the emailed
password-reset flow (spec: controller instruction 2026-08, "drop the invite
code, add signup + forgot-password + emailed reset").

Live-integration style, like test_login_hardening / test_email_allowlist: the
assertions are wire facts against the RUNNING API on 127.0.0.1:8088 and rows in
the portal_auth schema, not source-level checks. The TestClient cannot stand in
because the app's lifespan refuses to boot an 'association'-profile process
against the live 'research' build.

Three properties carry the security weight and each has a test that would fail
against the obvious weaker implementation:

  * REGISTER is gated by the email-domain allowlist ALONE now — no invite. A
    non-partner address is still refused; a partner address with a good password
    creates an active account with no invite in sight.

  * FORGOT-PASSWORD is anti-enumeration: the response is byte-identical whether
    the address is allowlisted-and-present, allowlisted-and-absent, or not
    allowlisted, and whether or not mail could be sent. A token row is minted
    ONLY in the real case, and a per-IP budget caps how many an IP can trigger.

  * RESET-PASSWORD consumes a single-use, short-lived, hashed token, enforces
    the password policy on the new secret, and SUPERSEDES every existing session
    so a stolen session cannot outlive the reset. Unknown / expired / reused
    tokens are refused with one generic error.

The per-IP login throttle and the forgot-password rate bucket are shared state
on 127.0.0.1 (the IP every live test logs in from, and the IP the controller
demos from). A module-scoped finalizer TRUNCATEs login_throttle and clears the
forgot bucket at the end, and the throttle-touching tests reset around
themselves, so nothing bleeds into another file.
"""
from __future__ import annotations

import hashlib
import secrets
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api"))

from tests.api._live import API  # noqa: E402

SESSION_COOKIE = "maihome_portal_session"
TEST_IP = "127.0.0.1"

_ENV = dotenv_values(ROOT / ".env.portal")
_DSN = dict(host=_ENV.get("PORTAL_DB_HOST", "127.0.0.1"),
            port=int(_ENV.get("PORTAL_DB_PORT", 55432)),
            dbname=_ENV.get("PORTAL_DB_NAME", "maihome_portal"),
            user="portal_api", password=_ENV.get("PORTAL_API_PASS", ""))

# Clears the length floor and shares nothing with the account local parts below
# (the password policy rejects a password containing the account name).
STRONG_PW = "correct-horse-battery-42"
NEW_PW = "brand-new-strong-passphrase-99"


# ----------------------------------------------------------------- plumbing
def _db():
    try:
        return psycopg.connect(**_DSN, connect_timeout=5)
    except Exception:
        pytest.skip("cannot reach portal DB")


def _sha(t: str) -> bytes:
    return hashlib.sha256(t.encode()).digest()


def _post(path: str, payload: dict) -> requests.Response:
    try:
        return requests.post(f"{API}{path}", json=payload, timeout=20)
    except requests.exceptions.ConnectionError:
        pytest.skip(f"no portal API at {API}")


def _clear_ip_state() -> None:
    try:
        with _db() as c, c.cursor() as cur:
            cur.execute("DELETE FROM portal_auth.login_throttle WHERE ip=%s", (TEST_IP,))
            cur.execute("DELETE FROM portal_auth.rate_bucket WHERE bucket_key=%s",
                        (f"forgot:{TEST_IP}",))
            c.commit()
    except Exception:
        pass


def _delete_account(email: str) -> None:
    # password_reset / session / membership all cascade on account delete.
    try:
        with _db() as c, c.cursor() as cur:
            cur.execute("DELETE FROM portal_auth.account WHERE email_norm=%s",
                        (email.strip().lower(),))
            c.commit()
    except Exception:
        pass


def _account_id(email: str):
    with _db() as c, c.cursor() as cur:
        cur.execute("SELECT id FROM portal_auth.account WHERE email_norm=%s",
                    (email.strip().lower(),))
        r = cur.fetchone()
        return r[0] if r else None


def _reset_row_count(email: str) -> int:
    with _db() as c, c.cursor() as cur:
        cur.execute("""SELECT count(*) FROM portal_auth.password_reset pr
                         JOIN portal_auth.account a ON a.id = pr.account_id
                        WHERE a.email_norm=%s""", (email.strip().lower(),))
        return cur.fetchone()[0]


def _seed_reset_token(account_id, *, minutes: int = 60) -> str:
    """Insert a reset token the way forgot-password would, and return the RAW
    token (only its sha256 is stored). `minutes` negative => already expired."""
    raw = secrets.token_urlsafe(32)
    with _db() as c, c.cursor() as cur:
        cur.execute(
            "INSERT INTO portal_auth.password_reset (account_id, token_hash, expires_at) "
            "VALUES (%s,%s, now() + make_interval(mins => %s))",
            (account_id, _sha(raw), minutes))
        c.commit()
    return raw


@pytest.fixture(scope="module", autouse=True)
def _final_cleanup():
    """Controller demos from 127.0.0.1: leave the throttle and forgot bucket
    empty when this module finishes, whatever happened in between."""
    yield
    _clear_ip_state()


@pytest.fixture
def fresh_ip():
    _clear_ip_state()
    yield
    _clear_ip_state()


@pytest.fixture
def throwaway():
    """A registered, allowlisted, active throwaway account. Cleans up after."""
    email = f"ssrt-{uuid.uuid4().hex[:12]}@tiwos.nl"
    r = _post("/api/auth/register", {"email": email, "password": STRONG_PW})
    if r.status_code != 202:
        pytest.skip(f"could not create throwaway account: {r.status_code} {r.text}")
    yield email
    _delete_account(email)


# =====================================================================
#  REGISTER — the email allowlist is now the only gate, no invite
# =====================================================================
def test_register_allowlisted_without_invite_creates_active_account():
    """The headline change: an allowlisted email + a policy-passing password
    registers with NO invite_code in the body at all."""
    email = f"ssrt-{uuid.uuid4().hex[:12]}@tiwos.nl"
    try:
        r = _post("/api/auth/register", {"email": email, "password": STRONG_PW})
        assert r.status_code == 202, r.text
        assert r.json().get("status") == "registered", r.text
        with _db() as c, c.cursor() as cur:
            cur.execute("SELECT status FROM portal_auth.account WHERE email_norm=%s",
                        (email.lower(),))
            row = cur.fetchone()
            assert row is not None and row[0] == "active", row
    finally:
        _delete_account(email)


def test_register_non_allowlisted_still_refused():
    """Dropping the invite did NOT open the door: a non-partner address is still
    refused at the domain gate with 403, and no account is created."""
    email = f"ssrt-{uuid.uuid4().hex[:8]}@gmail.com"
    r = _post("/api/auth/register", {"email": email, "password": STRONG_PW})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["error"] == "email_domain_not_permitted", r.text
    assert _account_id(email) is None


def test_register_tolerates_legacy_invite_code_field():
    """A frontend still posting invite_code must not 422 against Strict's
    extra='forbid'. The field is accepted and ignored."""
    email = f"ssrt-{uuid.uuid4().hex[:12]}@wonen-zuid.nl"
    try:
        r = _post("/api/auth/register",
                  {"email": email, "password": STRONG_PW,
                   "invite_code": "MAIH-XXXXX-XXXXX-XXXXX"})
        assert r.status_code == 202, r.text
        assert r.json().get("status") == "registered", r.text
    finally:
        _delete_account(email)


def test_register_weak_password_refused():
    email = f"ssrt-{uuid.uuid4().hex[:12]}@tiwos.nl"
    try:
        r = _post("/api/auth/register", {"email": email, "password": "short"})
        assert r.status_code == 400, r.text
        assert r.json()["detail"]["error"] == "weak_password", r.text
        assert _account_id(email) is None
    finally:
        _delete_account(email)


# =====================================================================
#  FORGOT-PASSWORD — anti-enumeration + rate limit
# =====================================================================
def test_forgot_password_is_identical_across_all_three_cases(throwaway, fresh_ip):
    """The whole point: allowlisted-and-present, allowlisted-and-absent, and
    not-allowlisted all return the SAME 200 with the SAME body. A difference in
    any of these is an account-existence oracle."""
    r_present = _post("/api/auth/forgot-password", {"email": throwaway})
    r_absent = _post("/api/auth/forgot-password",
                     {"email": f"nobody-{uuid.uuid4().hex[:8]}@tiwos.nl"})
    r_blocked = _post("/api/auth/forgot-password", {"email": "someone@gmail.com"})
    assert r_present.status_code == r_absent.status_code == r_blocked.status_code == 200, (
        r_present.text, r_absent.text, r_blocked.text)
    assert r_present.json() == r_absent.json() == r_blocked.json(), (
        r_present.json(), r_absent.json(), r_blocked.json())


def test_forgot_password_mints_token_only_for_a_real_account(throwaway, fresh_ip):
    """A token row is created for the real allowlisted account and for NOTHING
    else — not the missing address, not the blocked domain."""
    _post("/api/auth/forgot-password", {"email": throwaway})
    assert _reset_row_count(throwaway) == 1, "no token for the real account"

    # A non-existent allowlisted address and a blocked address leave no rows.
    missing = f"nobody-{uuid.uuid4().hex[:8]}@tiwos.nl"
    _post("/api/auth/forgot-password", {"email": missing})
    _post("/api/auth/forgot-password", {"email": "someone@gmail.com"})
    assert _reset_row_count(missing) == 0
    # still exactly one for the real account
    assert _reset_row_count(throwaway) == 1


def test_forgot_password_is_rate_limited(throwaway, fresh_ip):
    """Beyond the per-IP window budget the endpoint keeps answering 200 but stops
    minting tokens / sending mail, so it cannot be used to blast emails or as a
    timing probe. 8 requests must yield at most the budget's worth of rows."""
    for _ in range(8):
        r = _post("/api/auth/forgot-password", {"email": throwaway})
        assert r.status_code == 200, r.text
    rows = _reset_row_count(throwaway)
    assert 1 <= rows <= 5, f"expected the per-IP budget (<=5) to cap rows, got {rows}"


# =====================================================================
#  RESET-PASSWORD — single-use, policy, session invalidation
# =====================================================================
def test_reset_with_valid_token_changes_password_and_lets_user_log_in(throwaway, fresh_ip):
    raw = _seed_reset_token(_account_id(throwaway))
    r = _post("/api/auth/reset-password", {"token": raw, "new_password": NEW_PW})
    assert r.status_code == 200, r.text
    assert r.json().get("status") == "password_reset", r.text

    _clear_ip_state()
    assert _post("/api/auth/login", {"email": throwaway, "password": NEW_PW}).status_code == 200
    _clear_ip_state()
    assert _post("/api/auth/login", {"email": throwaway, "password": STRONG_PW}).status_code == 401


def test_reset_invalidates_existing_sessions(throwaway, fresh_ip):
    """A session opened BEFORE the reset must be dead AFTER it — a stolen session
    cannot survive a password reset."""
    s = requests.Session()
    lr = s.post(f"{API}/api/auth/login", json={"email": throwaway, "password": STRONG_PW},
                timeout=20)
    assert lr.status_code == 200, lr.text
    assert s.get(f"{API}/api/me", timeout=20).status_code == 200

    raw = _seed_reset_token(_account_id(throwaway))
    assert _post("/api/auth/reset-password",
                 {"token": raw, "new_password": NEW_PW}).status_code == 200
    assert s.get(f"{API}/api/me", timeout=20).status_code == 401, "session survived a reset"


def test_reset_unknown_token_refused():
    r = _post("/api/auth/reset-password",
              {"token": "no-such-" + secrets.token_urlsafe(8), "new_password": NEW_PW})
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["error"] == "invalid_or_expired_token", r.text


def test_reset_expired_token_refused(throwaway):
    raw = _seed_reset_token(_account_id(throwaway), minutes=-1)
    r = _post("/api/auth/reset-password", {"token": raw, "new_password": NEW_PW})
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["error"] == "invalid_or_expired_token", r.text


def test_reset_reused_token_refused(throwaway, fresh_ip):
    raw = _seed_reset_token(_account_id(throwaway))
    assert _post("/api/auth/reset-password",
                 {"token": raw, "new_password": NEW_PW}).status_code == 200
    r = _post("/api/auth/reset-password", {"token": raw, "new_password": "yet-another-good-1"})
    assert r.status_code == 400, "a spent reset token was accepted a second time"


def test_reset_weak_new_password_refused_without_consuming_token(throwaway, fresh_ip):
    """A weak new password is rejected AND the token is left usable, so the user
    can retry with a stronger one."""
    raw = _seed_reset_token(_account_id(throwaway))
    r = _post("/api/auth/reset-password", {"token": raw, "new_password": "short"})
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["error"] == "weak_password", r.text
    # token still works afterwards
    ok = _post("/api/auth/reset-password", {"token": raw, "new_password": NEW_PW})
    assert ok.status_code == 200, "the weak-password attempt wrongly consumed the token"
