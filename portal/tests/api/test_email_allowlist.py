"""Email domain allowlist: only partner-org domains and the controller's own
address may register or log in (apps/api/maihome_api/auth/email_allowlist.py).

Two layers, tested separately:

  * The pure matching function `email_is_permitted` -- every ALLOW and BLOCK
    case, including the lookalike bypasses the allowlist exists to stop. No DB
    and no server: this is the security-critical unit and it must be provable
    on its own.

  * The two endpoints that enforce it, against the RUNNING API on 127.0.0.1:8088
    (same live-integration style as test_login_hardening): register refuses a
    non-permitted email with 403 even when the invite is valid and never spends
    the invite; a denied register is audited; login refuses a non-permitted
    domain with 403 BEFORE the password check, while the migrated controller
    address still logs in and a permitted address with the wrong password is
    still 401, not 200.

Every live login here shares the per-IP throttle bucket on 127.0.0.1 with every
other live test, so the ones that can record a credential failure take the
`throttle_reset` fixture, which clears this IP's bucket before and after.
"""
from __future__ import annotations

import base64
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

from maihome_api.auth.email_allowlist import email_is_permitted  # noqa: E402
from maihome_api.auth.invites import (  # noqa: E402
    code_prefix, generate_code, hash_code,
)
from tests.api._live import API, EMAIL, PASSWORD  # noqa: E402

SESSION_COOKIE = "maihome_portal_session"
TEST_IP = "127.0.0.1"

_ENV = dotenv_values(ROOT / ".env.portal")
PEPPER = base64.b64decode(_ENV["INVITE_PEPPER"])
_DSN = dict(host=_ENV.get("PORTAL_DB_HOST", "127.0.0.1"),
            port=int(_ENV.get("PORTAL_DB_PORT", 55432)),
            dbname=_ENV.get("PORTAL_DB_NAME", "maihome_portal"),
            user="portal_api", password=_ENV.get("PORTAL_API_PASS", ""))

# Clears the length floor and shares nothing with the local parts used below
# (the password policy rejects a password that contains the account name).
STRONG_PW = "correct-horse-battery-42"


# ======================================================================
#  The pure matching function -- every ALLOW and every BLOCK case
# ======================================================================
ALLOW = [
    "x@tiwos.nl",                   # partner domain, exact
    "x@afdeling.tiwos.nl",          # sub-domain of a partner domain
    "SAFAEE.PA@GMAIL.COM",          # the one exact address, upper-cased
    "x@wil.be",                     # partner domain (Belgium)
    "x@grensregio.eu",              # Interreg secretariat
    "user@wellernet.nl",            # Weller -- the EMAIL domain
    "user@wonen-zuid.nl",           # hyphen in the domain
    "user@leefgoed.be",
    "  x@tiwos.nl  ",               # surrounding whitespace is stripped
]

BLOCK = [
    "x@tiwos.nl.evil.com",          # allowed label is only a prefix of the domain
    "x@eviltiwos.nl",               # allowed domain is a suffix of a longer label
    "x@tiwos.nl@evil.com",          # two '@'
    "x@notwil.be",                  # allowed domain is a suffix of the label
    "x@wil.be.attacker.com",        # allowed domain is an interior label
    "x@tiwos.nl.",                  # trailing dot -- not equal to tiwos.nl
    "x@tіwos.nl",              # Cyrillic 'i' (U+0456) homoglyph
    "x@tiwos.nlK",             # U+212A KELVIN SIGN, which .lower() folds to 'k'
    "x@weller.nl",                  # the WEBSITE domain, not the email domain
    "someone@gmail.com",            # gmail is NOT open; only one exact address is
    "",                             # empty
    "   ",                          # whitespace only
    "@tiwos.nl",                    # empty local part
    "x@",                           # empty domain
    "no-at-sign",                   # no '@'
    "x@@tiwos.nl",                  # two '@' (empty middle label)
]


@pytest.mark.parametrize("email", ALLOW)
def test_permitted_addresses_allowed(email):
    assert email_is_permitted(email) is True, email


@pytest.mark.parametrize("email", BLOCK)
def test_bypass_and_malformed_blocked(email):
    assert email_is_permitted(email) is False, email


def test_none_is_not_permitted():
    assert email_is_permitted(None) is False  # type: ignore[arg-type]


def test_the_migrated_away_demo_address_is_now_blocked():
    """p@mai.nl was the demo login; the new policy must refuse it, which is the
    whole reason the account was renamed to the controller's gmail."""
    assert email_is_permitted("p@mai.nl") is False


# ======================================================================
#  Live endpoint enforcement
# ======================================================================
def _post(path: str, payload: dict) -> requests.Response:
    try:
        return requests.post(f"{API}{path}", json=payload, timeout=20)
    except requests.exceptions.ConnectionError:
        pytest.skip(f"no portal API at {API}")


def _register(email: str, password: str, invite: str) -> requests.Response:
    return _post("/api/auth/register",
                 {"email": email, "password": password, "invite_code": invite})


def _login(email: str, password: str) -> requests.Response:
    return _post("/api/auth/login", {"email": email, "password": password})


def _clear_throttle() -> None:
    try:
        with psycopg.connect(**_DSN, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM portal_auth.login_throttle WHERE ip=%s", (TEST_IP,))
            conn.commit()
    except Exception:
        pass


@pytest.fixture
def throttle_reset():
    _clear_throttle()
    yield
    _clear_throttle()


def _delete_account(email: str) -> None:
    try:
        with psycopg.connect(**_DSN, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM portal_auth.account WHERE email_norm=%s",
                        (email.strip().lower(),))
            conn.commit()
    except Exception:
        pass


@pytest.fixture
def seeded_invite():
    """Seed one live, single-use invite for the 'pilot' tenant; clean it up
    afterwards. Skips (never fails) if the portal DB is unreachable."""
    code = generate_code()
    h = hash_code(code, PEPPER)
    try:
        with psycopg.connect(**_DSN, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute("SELECT id FROM portal_auth.tenant WHERE slug='pilot'")
            row = cur.fetchone()
            if not row:
                pytest.skip("no 'pilot' tenant to attach an invite to")
            cur.execute(
                """INSERT INTO portal_auth.invite_code
                     (code_hash, code_prefix, label, granted_role, tenant_id, status)
                   VALUES (%s,%s,'allowlist-test','association_user',%s,'issued')""",
                (h, code_prefix(code), row[0]))
            conn.commit()
    except psycopg.OperationalError:
        pytest.skip("cannot reach portal DB to seed an invite")
    yield code, h
    try:
        with psycopg.connect(**_DSN, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM portal_auth.invite_code WHERE code_hash=%s", (h,))
            conn.commit()
    except Exception:
        pass


# ------------------------------------------------------------- register
def test_register_permitted_email_with_valid_invite_proceeds(seeded_invite):
    code, _h = seeded_invite
    email = f"allow-{uuid.uuid4().hex[:12]}@tiwos.nl"
    try:
        r = _register(email, STRONG_PW, code)
        assert r.status_code == 202, r.text
        assert r.json().get("status") == "registered", r.text
    finally:
        _delete_account(email)


def test_register_non_permitted_email_refused_even_with_valid_invite(seeded_invite):
    """The domain gate is ON TOP of the invite requirement: a non-permitted
    address is refused 403 even holding a valid, unspent invite -- and the
    invite is NOT consumed, because the gate fires before redemption."""
    code, h = seeded_invite
    email = f"blocked-{uuid.uuid4().hex[:12]}@woonpunt.example"
    r = _register(email, STRONG_PW, code)
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["error"] == "email_domain_not_permitted", r.text
    with psycopg.connect(**_DSN, connect_timeout=5) as conn, conn.cursor() as cur:
        cur.execute("SELECT status FROM portal_auth.invite_code WHERE code_hash=%s", (h,))
        assert cur.fetchone()[0] == "issued", "a domain-refused register spent the invite"
    _delete_account(email)          # must not exist; belt and braces


def test_denied_register_writes_an_audit_row(seeded_invite):
    code, _h = seeded_invite
    email = f"blocked-{uuid.uuid4().hex[:12]}@not-a-partner.example"
    with psycopg.connect(**_DSN, connect_timeout=5) as conn, conn.cursor() as cur:
        cur.execute("SELECT coalesce(max(id),0) FROM portal_auth.audit_event")
        before = cur.fetchone()[0]
    r = _register(email, STRONG_PW, code)
    assert r.status_code == 403, r.text
    with psycopg.connect(**_DSN, connect_timeout=5) as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT count(*) FROM portal_auth.audit_event
                WHERE id > %s AND event_type='register' AND outcome='denied'
                  AND detail->>'reason'='email_domain_not_permitted'""",
            (before,))
        assert cur.fetchone()[0] >= 1, "no denied-register audit row was written"


# ------------------------------------------------------------- login
def test_login_non_permitted_domain_refused_403(throttle_reset):
    r = _login("someone@gmail.com", "any-password-123456")
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["error"] == "email_domain_not_permitted", r.text


def test_login_non_permitted_never_reaches_password_check(throttle_reset):
    """A non-permitted address is refused identically whatever the password:
    the reply is the same 403 for two different passwords, so the domain gate
    ran before -- and instead of -- any credential check."""
    r_a = _login("someone@gmail.com", "one-password-000000")
    r_b = _login("someone@gmail.com", "another-password-999999")
    assert r_a.status_code == r_b.status_code == 403, (r_a.text, r_b.text)
    assert r_a.json() == r_b.json()


def test_login_migrated_controller_address_succeeds(throttle_reset):
    """The renamed demo account (PORTAL_TEST_EMAIL / PORTAL_TEST_PASSWORD) logs in, and
    the dashboard it gates loads for that session."""
    if not (EMAIL and PASSWORD):
        pytest.skip("no portal test account configured")
    s = requests.Session()
    try:
        r = s.post(f"{API}/api/auth/login",
                   json={"email": EMAIL, "password": PASSWORD}, timeout=20)
    except requests.exceptions.ConnectionError:
        pytest.skip(f"no portal API at {API}")
    assert r.status_code == 200, r.text
    assert SESSION_COOKIE in r.headers.get("Set-Cookie", ""), r.headers
    d = s.get(f"{API}/api/dashboard", timeout=20)
    assert d.status_code == 200, d.text


def test_login_permitted_wrong_password_is_401_not_200(throttle_reset):
    """The domain gate passing does NOT grant access: a permitted address with
    the wrong password still fails the credential check with 401, never 200."""
    if not (EMAIL and PASSWORD):
        pytest.skip("no portal test account configured")
    r = _login(EMAIL, "definitely-not-the-real-password")
    assert r.status_code == 401, r.text
    assert r.json()["detail"]["error"] == "invalid_credentials", r.text


def test_login_permitted_domain_reaches_credential_check(throttle_reset):
    """A permitted domain with no matching account is a 401 (the credential
    check ran and found nothing), NOT a 403 -- proof the gate let it through to
    the password stage rather than short-circuiting on the domain."""
    r = _login(f"nobody-{uuid.uuid4().hex[:8]}@tiwos.nl", "any-password-123456")
    assert r.status_code == 401, r.text
    assert r.json()["detail"]["error"] == "invalid_credentials", r.text
