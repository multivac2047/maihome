"""Hardening of the controller's own portal login (POST /api/auth/login).

Two security-critical controls, both exercised against the RUNNING API on
127.0.0.1:8088 (the same live-integration style as test_preauth_surface), plus
one code-level unit test for the cookie flag that needs neither DB nor server:

  1. A config-gated Secure cookie flag, secure by default. Local dev runs over
     plain http via the Vite proxy, so .env.portal sets COOKIE_SECURE=false and
     the live login here must emit a Set-Cookie WITHOUT Secure; the unit test
     proves the gate flips both ways.

  2. A per-IP brute-force lockout. After LOGIN_LOCKOUT_MAX_FAILURES failures from
     one IP the endpoint returns 429 with Retry-After BEFORE running Argon2. It
     is keyed on IP, never on email, so a lockout cannot reveal that an account
     exists; a successful login resets the counter.

WHY LIVE. The 429-before-Argon2 behaviour, the Retry-After header and the
Set-Cookie attributes are wire facts. A TestClient cannot stand in here anyway:
the app's lifespan refuses to boot an 'association'-profile process (which the
suite is pinned to) against the live 'research' build, so these must talk to the
already-running server.

The per-IP counter is shared state on 127.0.0.1 — the same IP every other live
test logs in from — so every test that touches it takes the `throttle_reset`
fixture, which clears portal_auth.login_throttle for this IP before and after.
Without that a tripped lockout would bleed into another file's login() and fail
tests that never touched auth.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import psycopg
import pytest
import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api"))

from tests.api._live import API, EMAIL, PASSWORD  # noqa: E402

SESSION_COOKIE = "maihome_portal_session"

# The socket peer the running API sees for a request from this host. With
# TRUST_PROXY_HEADERS off (the default and the dev setting) that is what the
# lockout is keyed on.
TEST_IP = "127.0.0.1"

# A wrong password that still clears the length floor, so failures are genuine
# credential failures and not policy rejections.
WRONG = "wrong-password-000000"
# A well-formed address that does not belong to any account, on a PERMITTED
# partner domain. The domain must be permitted or the login is refused at the
# domain-allowlist gate (403) BEFORE it reaches the account lookup and Argon2,
# and it would then never register the credential failure the lockout counts.
# A permitted domain with no matching account exercises the real failure path:
# domain OK -> account miss -> Argon2 on the dummy hash -> 401 + throttle tick.
FAKE_EMAIL = "nobody-hardening@tiwos.nl"

_ENV = dotenv_values(ROOT / ".env.portal")
_DSN = dict(host=_ENV.get("PORTAL_DB_HOST", "127.0.0.1"),
            port=int(_ENV.get("PORTAL_DB_PORT", 55432)),
            dbname=_ENV.get("PORTAL_DB_NAME", "maihome_portal"),
            user="portal_api", password=_ENV.get("PORTAL_API_PASS", ""))


def _max_failures() -> int:
    """Read the configured threshold from the app config, so the test and the
    server (both reading .env.portal) agree on where the lock trips."""
    from maihome_api.config import settings
    return settings().LOGIN_LOCKOUT_MAX_FAILURES


def _clear_throttle() -> bool:
    """Delete this IP's throttle row. Returns False if the DB is unreachable."""
    try:
        with psycopg.connect(**_DSN, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM portal_auth.login_throttle WHERE ip = %s",
                        (TEST_IP,))
            conn.commit()
        return True
    except Exception:
        return False


@pytest.fixture
def throttle_reset():
    if not _clear_throttle():
        pytest.skip("cannot reach portal DB to reset login throttle")
    yield
    _clear_throttle()          # best effort; never fail teardown on a DB blip


def _post(email: str, password: str) -> requests.Response:
    try:
        return requests.post(f"{API}/api/auth/login",
                             json={"email": email, "password": password}, timeout=15)
    except requests.exceptions.ConnectionError:
        pytest.skip(f"no portal API at {API}")


def _require_account():
    if not (EMAIL and PASSWORD):
        pytest.skip("no portal test account configured (PORTAL_TEST_EMAIL / "
                    "PORTAL_TEST_PASSWORD)")


# --------------------------------------------------------------- the lockout
def test_lockout_trips_after_threshold(throttle_reset):
    """MAX genuine failures return 401; the next attempt from the same IP is a
    429 carrying a positive Retry-After and the generic body."""
    n = _max_failures()
    for i in range(n):
        r = _post(FAKE_EMAIL, WRONG)
        assert r.status_code == 401, (i, r.status_code, r.text)
    r = _post(FAKE_EMAIL, WRONG)
    assert r.status_code == 429, r.text
    retry = r.headers.get("Retry-After")
    assert retry is not None and int(retry) > 0, r.headers
    assert r.json()["detail"]["error"] == "too_many_attempts", r.text


def test_correct_login_before_threshold_still_succeeds(throttle_reset):
    """A legitimate user who gets it right one attempt short of the threshold is
    let straight through — the lock must not fire early."""
    _require_account()
    n = _max_failures()
    for _ in range(n - 1):
        assert _post(FAKE_EMAIL, WRONG).status_code == 401
    assert _post(EMAIL, PASSWORD).status_code == 200


def test_successful_login_resets_the_counter(throttle_reset):
    """A success clears the IP's failures. Split 2*(MAX-1) failures around one
    success: had the counter not reset, the second run would cross the threshold
    and the trailing login would 429. Because it resets, it does not."""
    _require_account()
    n = _max_failures()
    for _ in range(n - 1):
        assert _post(FAKE_EMAIL, WRONG).status_code == 401
    assert _post(EMAIL, PASSWORD).status_code == 200          # resets here
    for _ in range(n - 1):
        assert _post(FAKE_EMAIL, WRONG).status_code == 401     # not locked
    assert _post(EMAIL, PASSWORD).status_code == 200           # still open


def test_429_does_not_reveal_whether_the_email_exists(throttle_reset):
    """Once the IP is locked the reply is identical for a real and a fake
    address — and even correct credentials get the same 429, because the check
    runs before the account lookup. A lockout is never an account oracle."""
    n = _max_failures()
    for _ in range(n + 1):
        _post(FAKE_EMAIL, WRONG)
    r_fake = _post(FAKE_EMAIL, WRONG)
    assert r_fake.status_code == 429, r_fake.text
    assert r_fake.headers.get("Retry-After") is not None

    if EMAIL and PASSWORD:
        r_real_wrong = _post(EMAIL, WRONG)
        r_real_right = _post(EMAIL, PASSWORD)   # correct creds, still refused
        assert r_real_wrong.status_code == 429
        assert r_real_right.status_code == 429
        assert r_fake.json() == r_real_wrong.json() == r_real_right.json()
        assert r_real_wrong.headers.get("Retry-After") is not None
    else:
        # No real account to compare against, but two DIFFERENT non-existent
        # addresses must still be indistinguishable. Both on a permitted domain,
        # so the lockout (not the domain gate) is what refuses them.
        r_other = _post("someone-else@wonen-zuid.nl", WRONG)
        assert r_other.status_code == 429
        assert r_other.json() == r_fake.json()


# --------------------------------------------------- regressions the lock must not break
_SQLI = [
    "' OR '1'='1",
    "admin'--",
    "'; DROP TABLE portal_auth.account;--",
    '" OR ""="',
]


@pytest.mark.parametrize("payload", _SQLI)
def test_sql_injection_payloads_refused_at_domain_gate(payload, throttle_reset):
    """None of these payloads is a well-formed address on a permitted partner
    domain, so the email-allowlist gate refuses each with a 403 BEFORE the
    account lookup runs -- the injection string never reaches SQL at all, a
    strictly stronger outcome than the parameterised 401 this used to assert.
    Still never a 500, and never a 429 (four attempts is under the threshold)."""
    r = _post(payload, WRONG)
    assert r.status_code == 403, (payload, r.status_code, r.text)
    assert r.json()["detail"]["error"] == "email_domain_not_permitted", r.text


def test_wrong_password_is_401_not_429_until_threshold(throttle_reset):
    """A genuine account with a wrong password returns 401 up to the threshold,
    and only then 429 — distinguishing a bad password from a lockout."""
    _require_account()
    n = _max_failures()
    for i in range(n):
        r = _post(EMAIL, WRONG)
        assert r.status_code == 401, (i, r.text)
    assert _post(EMAIL, WRONG).status_code == 429


# --------------------------------------------------------------- the cookie flag
def test_login_cookie_omits_secure_when_setting_off(throttle_reset):
    """End-to-end against the running server, which reads COOKIE_SECURE=false
    from .env.portal for local http dev: the Set-Cookie must keep HttpOnly and
    SameSite=Lax but carry NO Secure attribute."""
    _require_account()
    r = _post(EMAIL, PASSWORD)
    assert r.status_code == 200, r.text
    setc = r.headers.get("Set-Cookie", "")
    low = setc.lower()
    assert SESSION_COOKIE in setc, setc
    assert "httponly" in low, setc
    assert "samesite=lax" in low, setc
    assert "path=/" in low, setc
    assert "; secure" not in low, f"Secure must be absent under http dev: {setc}"


def test_cookie_attrs_follow_the_secure_setting(monkeypatch):
    """The gate itself, without a server: _cookie_attrs() must emit Secure when
    COOKIE_SECURE is on and drop it when off, keeping HttpOnly/SameSite/Path
    fixed. The SET (login) and DELETE (logout) share this one helper so their
    attributes can never drift apart and leave a cookie undeletable."""
    from maihome_api import main

    monkeypatch.setattr(main, "settings",
                        lambda: types.SimpleNamespace(COOKIE_SECURE=True))
    on = main._cookie_attrs()
    assert on["secure"] is True
    assert on["httponly"] is True
    assert on["samesite"] == "lax"
    assert on["path"] == "/"

    monkeypatch.setattr(main, "settings",
                        lambda: types.SimpleNamespace(COOKIE_SECURE=False))
    assert main._cookie_attrs()["secure"] is False
