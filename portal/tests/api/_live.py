"""Shared login for the live-API integration tests.

WHY THIS EXISTS. Both integration modules used to hardcode a credential pair and
`pytest.skip` on any login failure. Deleting that account to shorten the portal
login silently disabled seven tests, including test_key_set_oracle, which is the
guard against the zero/non-zero oracle that re-identified six respondents earlier
in this project. The suite still reported green.

So the skip is now narrow. A connection error means no server is running, which
is a legitimate reason to skip in CI. A server that answers but REFUSES THE LOGIN
means the credentials drifted, and that fails loudly, because the alternative is
a privacy test that quietly stops running the moment someone rotates a password.

Credentials come from the environment so rotating them does not mean editing
tests: PORTAL_TEST_EMAIL / PORTAL_TEST_PASSWORD, falling back to `.env.portal`,
which is gitignored.

THERE IS NO DEFAULT PASSWORD, and there used to be. It was written out here, in
a tracked file, and it was the working password of a real account on the running
API — a critic logged in with it. A default that is right IS a committed
credential, and one that is wrong is indistinguishable from a rotation.
Configured but wrong still fails loudly below; not configured at all skips, by
name. The value itself is not repeated here either: a docstring is as committed
as an assignment.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from packages.source_db import read_env_file  # noqa: E402

_ENV = read_env_file(Path(__file__).resolve().parents[2] / ".env.portal")

API = os.environ.get("PORTAL_TEST_API", "http://127.0.0.1:8088")
EMAIL = os.environ.get("PORTAL_TEST_EMAIL") or _ENV.get("PORTAL_TEST_EMAIL", "")
PASSWORD = os.environ.get("PORTAL_TEST_PASSWORD") or _ENV.get("PORTAL_TEST_PASSWORD", "")


def profile(session: requests.Session) -> str:
    """The disclosure profile the API is serving under.

    Tests that assert a SUPPRESSION property must consult this. Under `research`
    nothing is suppressed by design, so a test that gathers withheld cells finds
    an empty set and passes for the wrong reason. Vacuous green is how the
    seven skipped tests went unnoticed last time; an explicit skip that names
    the profile is visible in `pytest -rs`, and a silent pass is not.
    """
    return session.get(f"{API}/api/me", timeout=10).json().get(
        "disclosure_profile", "association")


def skip_unless_association(session: requests.Session) -> None:
    p = profile(session)
    if p != "association":
        pytest.skip(
            f"profile={p}: nothing is suppressed, so this suppression property "
            "is not merely satisfied here, it is inapplicable. Run the suite "
            "against an association build to exercise it.")


def login() -> requests.Session:
    # "Not configured" is a different fact from "rejected", and only the second
    # one is evidence that something drifted. Skipping here is what lets the
    # password live outside the repository without turning every disclosure test
    # red on a machine that has not been given one.
    if not EMAIL or not PASSWORD:
        pytest.skip(
            "no portal test account configured. Set PORTAL_TEST_EMAIL and "
            "PORTAL_TEST_PASSWORD, or put them in .env.portal — they are "
            "deliberately not defaulted in this file.")
    s = requests.Session()
    try:
        r = s.post(f"{API}/api/auth/login",
                   json={"email": EMAIL, "password": PASSWORD}, timeout=10)
    except requests.exceptions.ConnectionError:
        pytest.skip(f"no portal API at {API}")
    if r.status_code != 200:
        pytest.fail(
            f"portal API is up at {API} but rejected {EMAIL} ({r.status_code}). "
            "These are disclosure-control tests and must not be skipped on a "
            "credential change. Set PORTAL_TEST_EMAIL / PORTAL_TEST_PASSWORD, "
            "or create the account.")
    return s
