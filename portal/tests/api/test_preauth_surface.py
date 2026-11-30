"""What an anonymous caller can learn before signing in.

The sign-in screen is the one surface a housing association reaches without a
session, so everything reachable from it is effectively public. It was
publishing the size of the study three times over: `/api/meta/auth-policy`
carried `cohort_n`, the landing copy printed it as a sentence, and the hero
animation drew one dot per consented resident — countable, and disarming
precisely because it looks like decoration.

`/api/meta/methodology` was the worst of the three and nobody had noticed,
because it was never on the page: unauthenticated it returned `respondents`,
a cohort definition naming that number in prose, and `areas_single_respondent`
— the count of places holding exactly one person. That last figure is the one
an attacker wants first, since it says how much of the map is a single
household before they have even looked at it.

Controller instruction, 2026-08-08: the first page must not point out the
number of users.

These tests guard the PRE-AUTH surface rather than any one endpoint's payload,
so a future endpoint that starts answering anonymously is caught by the same
assertion that caught these. They are deliberately written against what a
stranger receives, not against how the code is annotated: a `Depends` that is
present but wired to the wrong dependency still passes a source-level check and
still leaks.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.api._live import API, login  # noqa: E402

# Anything whose name or value could carry the size of the study, or the
# single-respondent geography that makes the size dangerous.
FORBIDDEN_KEYS = {
    "cohort_n", "respondents", "n", "published_cohort_n",
    "areas_single_respondent", "cohort_definition_en", "cohort_definition_nl",
}


def _anon() -> requests.Session:
    """A session that has never authenticated. Explicitly not `login()`."""
    s = requests.Session()
    s.headers.update({"Accept": "application/json"})
    return s


def _get(path: str):
    try:
        return _anon().get(f"{API}{path}", timeout=15)
    except requests.exceptions.ConnectionError:
        pytest.skip("portal API not running")


# --------------------------------------------------------------- the one page
def test_auth_policy_states_only_the_password_floor():
    """The sign-in form legitimately needs the length floor — the error message
    would state it anyway, and hardcoding it in the form let the client reject a
    password the server would have accepted. Nothing else belongs here."""
    r = _get("/api/meta/auth-policy")
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"password_min_length"}, r.json()


# ------------------------------------------------------- the wider pre-auth surface
@pytest.mark.parametrize("path", [
    "/api/meta/auth-policy",
    "/api/meta/refresh",
    "/api/meta/methodology",
    "/api/meta/data-quality",
])
def test_no_anonymous_endpoint_reveals_the_cohort_size(path):
    """Either refuse the anonymous caller, or answer without the figure.

    Both are acceptable outcomes and the test does not care which — what it
    refuses to allow is a 200 that carries the count. `data-quality` is included
    because it is the neighbouring meta endpoint and the next place this would
    reappear."""
    r = _get(path)
    if r.status_code in (401, 403):
        return
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict), body
    leaked = FORBIDDEN_KEYS & set(body)
    assert not leaked, f"{path} answers an anonymous caller with {sorted(leaked)}"


def test_the_figure_is_still_there_once_you_sign_in():
    """The point is the audience, not secrecy. An association that has signed in
    must still be told how many people the build describes, or every percentage
    on the dashboard is unreadable. A fix that simply deleted the number would
    pass the test above and break the product."""
    session = login()
    r = session.get(f"{API}/api/meta/methodology", timeout=15)
    assert r.status_code == 200, r.text
    assert isinstance(r.json().get("respondents"), int), r.json()


# ----------------------------------------------------------------- the page itself
def test_the_landing_copy_carries_no_participant_count():
    """The sentence that used to sit under the hero read `{{n}} deelnemende
    bewoners, alleen getoond in groepen van vijf of meer.` Guarding the
    translation files rather than the component, because the wording is where it
    would come back — and because the same key had to be removed in two
    languages, which is exactly the kind of pair that gets half-done."""
    import json
    web = ROOT / "apps" / "web" / "src" / "locales"
    for lang in ("nl", "en"):
        landing = json.loads((web / lang / "common.json").read_text("utf-8"))["landing"]
        assert "legend" not in landing, (
            f"{lang} landing copy has a legend again: {landing['legend']!r}")
        blob = " ".join(str(v) for v in landing.values())
        assert "{{n}}" not in blob, f"{lang} landing copy interpolates a count"


def test_the_hero_field_is_not_drawn_from_the_cohort():
    """One dot per consented resident is a disclosure that happens to be pretty.
    The component must take its count from a local constant, not from the API
    payload, so that counting the dots tells a reader nothing."""
    src = (ROOT / "apps" / "web" / "src" / "features" / "HeroField.tsx").read_text("utf-8")
    assert "const DOTS" in src, "the illustrative dot count is gone"
    screen = (ROOT / "apps" / "web" / "src" / "features" / "AuthScreen.tsx").read_text("utf-8")
    assert "cohort_n" not in screen and "cohortN" not in screen, (
        "the sign-in screen reads the cohort size again")
