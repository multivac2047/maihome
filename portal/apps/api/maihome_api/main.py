"""MAI-Home Housing Association Portal — API.

Startup is fail-closed: if a disclosure threshold has been weakened, or the
process can see participant tables, or no build has been published, the app
refuses to serve rather than degrading quietly.
"""

from __future__ import annotations

import json
import secrets
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

from fastapi import (
    BackgroundTasks, Cookie, Depends, FastAPI, HTTPException, Request, Response,
)
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from maihome_api import db, panels
from maihome_api.auth import mailer, passwords
from maihome_api.auth.email_allowlist import email_is_permitted
from maihome_api.config import settings
from packages.contracts.questionnaire import NEEDS_Q_NUM
from packages.privacy.rounding import round_count, rounding_interval
from packages.privacy.thresholds import (
    PROFILE, is_exact,
    COHORT_FLOOR, K_CELL, K_HEALTH, MAX_FILTER_DEPTH, MIN_NET_COHORT_DELTA,
    PCT_MIN_DENOM, ROUNDING_BASE, assert_safe,
)

SESSION_COOKIE = "maihome_portal_session"


@asynccontextmanager
async def lifespan(app: FastAPI):
    assert_safe()                       # thresholds not weakened
    db.assert_cannot_reach_source()     # PRIV-18
    if db.live_build_id() is None:
        raise RuntimeError("Refusing to start — no published build. Run the ETL first.")

    # A cube carries some decisions that were taken at BUILD time and cannot be
    # re-tightened at query time: cohort_manifest.publishable is computed with
    # the build's cohort floor. Serving a `research` cube (floor 1) from an
    # `association` API would therefore present thin cohorts as publishable no
    # matter how strict the runtime thresholds are. Fail closed on the mismatch;
    # the reverse direction is safe, since a stricter cube only hides more.
    with db.cursor() as cur:
        cur.execute("SELECT disclosure_profile FROM portal_agg.build WHERE is_live")
        built_under = (cur.fetchone() or ["association"])[0]
    if built_under == "research" and PROFILE != "research":
        raise RuntimeError(
            f"Refusing to start — the live build was made under the 'research' "
            f"profile (exact, unsuppressed) but this API runs as '{PROFILE}'. "
            f"Its cohort manifest marks sub-threshold cohorts publishable. "
            f"Rebuild the ETL under '{PROFILE}' before serving it.")
    yield
    if db._pool is not None:
        db._pool.close()


app = FastAPI(title="MAI-Home Housing Association Portal", version="0.3.0",
              lifespan=lifespan, docs_url=None, redoc_url=None)

# The dev frontend runs on 5173. Credentials must be allowed for the session
# cookie; the origin list is explicit rather than '*' precisely because of that.
app.add_middleware(CORSMiddleware,
                   allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def trace_errors(request: Request, call_next):
    """Log the actual exception. A bare 500 told the user nothing and told me
    nothing either — the whole point of the region filter appearing broken."""
    try:
        return await call_next(request)
    except Exception:
        import traceback, logging
        logging.getLogger("uvicorn.error").error(
            "unhandled on %s %s\n%s", request.method, request.url.path,
            traceback.format_exc())
        raise


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
    return resp


# ----------------------------------------------------------------- models
class Strict(BaseModel):
    # extra='forbid' everywhere (PRIV-06): a field nobody declared can never be
    # serialised by accident.
    model_config = ConfigDict(extra="forbid")


class RegisterIn(Strict):
    email: str
    password: str
    # Invite codes are no longer the registration gate — the email-domain
    # allowlist is. Kept as an OPTIONAL, ignored field so a frontend that still
    # posts it does not trip Strict's extra='forbid' (422). Absent or present,
    # it is not read.
    invite_code: str | None = None
    lang: str = "nl"


class LoginIn(Strict):
    email: str
    password: str


class ForgotIn(Strict):
    email: str


class ResetIn(Strict):
    token: str
    new_password: str


# ------------------------------------------------------------------ audit
def audit(cur, event_type: str, outcome: str, *, account_id=None, detail=None,
          ip=None) -> None:
    """Append to the hash-chained log. Never records passwords, plaintext
    invite codes, session tokens, or participant text."""
    cur.execute("SELECT hash FROM portal_auth.audit_event ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    prev = row[0] if row else b""
    payload = json.dumps({"event_type": event_type, "outcome": outcome,
                          "account_id": str(account_id) if account_id else None,
                          "detail": detail or {}}, sort_keys=True).encode()
    cur.execute(
        """INSERT INTO portal_auth.audit_event
             (actor_account_id, event_type, outcome, ip, detail, prev_hash, hash)
           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (account_id, event_type, outcome, ip, json.dumps(detail or {}),
         prev, sha256(prev + payload).digest()))


# --------------------------------------------------------------- sessions
def new_session(cur, account_id: str, ip: str | None) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    cur.execute(
        """INSERT INTO portal_auth.session
             (account_id, token_hash, csrf_token, absolute_expires_at, ip)
           VALUES (%s,%s,%s,%s,%s)""",
        (account_id, sha256(token.encode()).digest(), csrf,
         datetime.now(timezone.utc) + timedelta(hours=settings().SESSION_HOURS), ip))
    return token, csrf


def current_account(session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    if not session:
        raise HTTPException(401, "not authenticated")
    with db.cursor() as cur:
        cur.execute(
            """SELECT s.id, s.account_id, s.csrf_token, a.lang, a.theme, a.status,
                      m.role, t.slug, t.display_name
                 FROM portal_auth.session s
                 JOIN portal_auth.account a ON a.id = s.account_id
            LEFT JOIN portal_auth.membership m ON m.account_id = a.id
            LEFT JOIN portal_auth.tenant t ON t.id = m.tenant_id
                WHERE s.token_hash = %s
                  AND s.superseded_at IS NULL
                  AND s.absolute_expires_at > now()
                  AND s.last_seen_at > now() - make_interval(mins => %s)""",
            (sha256(session.encode()).digest(), settings().IDLE_MINUTES))
        row = cur.fetchone()
        if not row or row[5] != "active":
            raise HTTPException(401, "session expired")
        cur.execute("UPDATE portal_auth.session SET last_seen_at=now() WHERE id=%s",
                    (row[0],))
    return {"session_id": row[0], "account_id": row[1], "csrf": row[2],
            "lang": row[3], "theme": row[4], "role": row[6] or "association_user",
            "tenant": row[7], "tenant_name": row[8]}


# --------------------------------------------------------- login hardening
def _client_ip(request: Request) -> str | None:
    """Client IP for the audit log and the login lockout.

    Default: the socket peer (request.client.host) — the ONLY value a remote
    caller cannot spoof, and the source audit() has always used. A client can
    put anything in X-Forwarded-For / CF-Connecting-IP, so trusting those on a
    public socket would let an attacker evade the per-IP lockout (rotate the
    header each request) and poison another IP's counter. They are read only
    when TRUST_PROXY_HEADERS is set, which is correct SOLELY behind a proxy that
    OVERWRITES them: Cloudflare always sets CF-Connecting-IP and drops client
    copies; nginx must use `proxy_set_header X-Forwarded-For $remote_addr`, NOT
    `$proxy_add_x_forwarded_for` (which appends the caller's spoofable value).
    Local dev has no proxy, so the default keeps the socket peer and matches the
    existing audit() behaviour exactly.
    """
    peer = request.client.host if request.client else None
    if not settings().TRUST_PROXY_HEADERS:
        return peer
    cf = request.headers.get("cf-connecting-ip")
    if cf:
        return cf.strip()
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return peer


def _cookie_attrs() -> dict:
    """Attributes shared by the SET (login) and DELETE (logout) of the session
    cookie. Kept in one place because they must MATCH: a browser deletes a cookie
    only when the delete carries the same Path/Secure/SameSite/HttpOnly, and a
    mismatch can leave the cookie undeletable. Secure is config-gated and
    defaults to True — secure in production without anyone setting a flag."""
    return dict(httponly=True, samesite="lax",
                secure=settings().COOKIE_SECURE, path="/")


# Per-IP login lockout (spec §6.6). Counts live in portal_auth.login_throttle
# rather than the audit_event hash chain, because this counter must be reset on
# success and the chain is append-only to the API on purpose.
#
# FAIL-OPEN is the deliberate direction on every DB error below: a transient
# fault must not lock every association out of the dashboard, and the Argon2
# verify remains the real gate — failing open on the lockout check only forgoes
# the cheap pre-KDF shortcut, it never admits a bad password. Each helper runs in
# its own SAVEPOINT so a throttle-table error rolls back without poisoning the
# surrounding login transaction.
def _throttle_retry_after(cur, ip) -> int | None:
    """Seconds to wait if this IP is locked out, else None (allow the attempt)."""
    if ip is None:
        return None
    win = settings().LOGIN_LOCKOUT_WINDOW_MINUTES
    threshold = settings().LOGIN_LOCKOUT_MAX_FAILURES
    try:
        with cur.connection.transaction():
            cur.execute(
                """SELECT failures,
                          ceil(extract(epoch FROM
                               (window_start + make_interval(mins => %(win)s)
                                - now())))::int
                     FROM portal_auth.login_throttle WHERE ip = %(ip)s""",
                {"ip": ip, "win": win})
            r = cur.fetchone()
    except Exception:
        return None                       # fail open
    if not r:
        return None
    failures, secs_left = r
    if failures >= threshold and secs_left and secs_left > 0:
        return max(int(secs_left), 1)
    return None


def _throttle_record_failure(cur, ip) -> None:
    """Increment this IP's failure count, opening a fresh window if the previous
    one has expired (fixed window)."""
    if ip is None:
        return
    win = settings().LOGIN_LOCKOUT_WINDOW_MINUTES
    try:
        with cur.connection.transaction():
            cur.execute(
                """INSERT INTO portal_auth.login_throttle
                     (ip, failures, window_start, last_failed_at)
                   VALUES (%(ip)s, 1, now(), now())
                   ON CONFLICT (ip) DO UPDATE SET
                     failures = CASE
                       WHEN now() - portal_auth.login_throttle.window_start
                            > make_interval(mins => %(win)s) THEN 1
                       ELSE portal_auth.login_throttle.failures + 1 END,
                     window_start = CASE
                       WHEN now() - portal_auth.login_throttle.window_start
                            > make_interval(mins => %(win)s) THEN now()
                       ELSE portal_auth.login_throttle.window_start END,
                     last_failed_at = now()""",
                {"ip": ip, "win": win})
    except Exception:
        return                            # fail open


def _throttle_reset(cur, ip) -> None:
    """Clear the counter on a successful login so a legitimate user who finally
    gets it right, or returns later, is never stuck behind a stale lock."""
    if ip is None:
        return
    try:
        with cur.connection.transaction():
            cur.execute("DELETE FROM portal_auth.login_throttle WHERE ip = %s",
                        (ip,))
    except Exception:
        return                            # fail open


# ------------------------------------------------- forgot-password rate limit
# A per-IP fixed-window budget for POST /api/auth/forgot-password, kept on
# portal_auth.rate_bucket (bucket_key 'forgot:<ip>') so it does NOT share the
# login lockout's counter. It caps how many reset emails one IP can trigger and
# how fast it can probe the endpoint. It is intentionally SEPARATE from the
# login lockout: forgot-password always answers 200, so there is no 429 to emit;
# the limiter simply suppresses the actual send (and the token row) once the
# budget is spent, which the anti-enumeration response hides. Fail-open on any
# DB error, exactly like the login helpers.
FORGOT_MAX_PER_WINDOW = 5
FORGOT_WINDOW_MINUTES = 15


def _forgot_rate_limited(cur, ip) -> bool:
    """Increment this IP's forgot-password counter and return True once the
    window budget is exceeded. Fixed window, mirroring _throttle_record_failure.
    Runs in its own SAVEPOINT so a rate-table error cannot poison the caller."""
    if ip is None:
        return False
    key = f"forgot:{ip}"
    try:
        with cur.connection.transaction():
            cur.execute(
                """INSERT INTO portal_auth.rate_bucket (bucket_key, tokens, updated_at)
                   VALUES (%(k)s, 1, now())
                   ON CONFLICT (bucket_key) DO UPDATE SET
                     tokens = CASE
                       WHEN now() - portal_auth.rate_bucket.updated_at
                            > make_interval(mins => %(w)s) THEN 1
                       ELSE portal_auth.rate_bucket.tokens + 1 END,
                     updated_at = CASE
                       WHEN now() - portal_auth.rate_bucket.updated_at
                            > make_interval(mins => %(w)s) THEN now()
                       ELSE portal_auth.rate_bucket.updated_at END
                   RETURNING tokens""",
                {"k": key, "w": FORGOT_WINDOW_MINUTES})
            tokens = cur.fetchone()[0]
    except Exception:
        return False                      # fail open
    return tokens > FORGOT_MAX_PER_WINDOW


# --------------------------------------------------------- reset-email content
def _reset_email(link: str, lang: str) -> tuple[str, str, str]:
    """(subject, html, text) for a password-reset mail. Bilingual by account
    language; both parts state the one-hour expiry and that an unrequested mail
    can be ignored. The raw token rides only in `link` and is never logged."""
    if (lang or "nl").startswith("en"):
        subject = "Reset your MAI-Home portal password"
        text = (
            "We received a request to reset the password for your MAI-Home "
            "portal account.\n\n"
            f"Open this link to choose a new password:\n{link}\n\n"
            "The link expires in 1 hour and can be used once. If you did not "
            "request a reset, you can safely ignore this email — your password "
            "stays unchanged.\n\n— MAI-Home")
        html = (
            "<p>We received a request to reset the password for your "
            "MAI-Home portal account.</p>"
            f'<p><a href="{link}">Choose a new password</a></p>'
            f'<p>Or paste this link into your browser:<br>{link}</p>'
            "<p>The link expires in <strong>1 hour</strong> and can be used "
            "once. If you did not request a reset, you can safely ignore this "
            "email — your password stays unchanged.</p><p>— MAI-Home</p>")
    else:
        subject = "Wachtwoord opnieuw instellen — MAI-Home portaal"
        text = (
            "We hebben een verzoek ontvangen om het wachtwoord van je "
            "MAI-Home portaalaccount opnieuw in te stellen.\n\n"
            f"Open deze link om een nieuw wachtwoord te kiezen:\n{link}\n\n"
            "De link verloopt na 1 uur en is eenmalig te gebruiken. Heb je dit "
            "niet aangevraagd? Dan kun je deze e-mail negeren — je wachtwoord "
            "blijft ongewijzigd.\n\n— MAI-Home")
        html = (
            "<p>We hebben een verzoek ontvangen om het wachtwoord van je "
            "MAI-Home portaalaccount opnieuw in te stellen.</p>"
            f'<p><a href="{link}">Kies een nieuw wachtwoord</a></p>'
            f'<p>Of plak deze link in je browser:<br>{link}</p>'
            "<p>De link verloopt na <strong>1 uur</strong> en is eenmalig te "
            "gebruiken. Heb je dit niet aangevraagd? Dan kun je deze e-mail "
            "negeren — je wachtwoord blijft ongewijzigd.</p><p>— MAI-Home</p>")
    return subject, html, text


# ------------------------------------------------------------------ routes
@app.post("/api/auth/register", status_code=202)
async def register(body: RegisterIn, request: Request):
    ip = _client_ip(request)

    # Domain allowlist (packages.../auth/email_allowlist.py) is now the SOLE
    # registration gate (the invite-code requirement was removed): only partner-
    # org email domains and the controller's own address may register at all.
    # Checked FIRST -- before the password policy and Argon2 -- so a refused
    # domain never reaches account creation and a lookalike can never be masked
    # by a password error. Logged as a denied register. `body.invite_code` is
    # accepted for backward compatibility and deliberately ignored.
    if not email_is_permitted(body.email):
        with db.cursor() as cur:
            audit(cur, "register", "denied",
                  detail={"reason": "email_domain_not_permitted"}, ip=ip)
        raise HTTPException(403, {"error": "email_domain_not_permitted"})

    errs = passwords.policy_errors(body.password, [body.email.split("@")[0]])
    if errs:
        raise HTTPException(400, {"error": "weak_password", "details": errs})

    pw_hash = await passwords.hash_password(body.password)
    email_norm = body.email.strip().lower()

    with db.pool().connection() as conn:
        conn.autocommit = False
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM portal_auth.account WHERE email_norm=%s",
                        (email_norm,))
            if cur.fetchone():
                # Enumeration-safe: the same 202 as success. Argon2 already ran,
                # so the timing matches too.
                audit(cur, "register", "denied", detail={"reason": "duplicate_email"}, ip=ip)
                conn.commit()
                return {"status": "pending_verification"}

            # An allowlisted email with a policy-passing password creates an
            # active account. Tenant/role used to come from the invite; with
            # invites gone a self-service signup carries no membership, so it is
            # assigned by an admin afterwards.
            cur.execute(
                """INSERT INTO portal_auth.account
                     (email_norm, email_display, password_hash, lang, status)
                   VALUES (%s,%s,%s,%s,'active') RETURNING id""",
                (email_norm, body.email.strip(), pw_hash, body.lang[:2]))
            account_id = cur.fetchone()[0]

            audit(cur, "register", "success", account_id=account_id,
                  detail={"method": "self_service"}, ip=ip)
        conn.commit()
    return {"status": "registered"}


@app.post("/api/auth/login")
async def login(body: LoginIn, response: Response, request: Request):
    ip = _client_ip(request)
    email_norm = body.email.strip().lower()
    with db.pool().connection() as conn:
        with conn.cursor() as cur:
            # Per-IP brute-force lockout. Checked BEFORE the account lookup and
            # BEFORE Argon2, so (a) the lock is keyed only on IP and can never
            # reveal whether an email exists, and (b) a locked IP cannot turn the
            # endpoint into a CPU-DoS against the KDF. Same 429 either way.
            retry_after = _throttle_retry_after(cur, ip)
            if retry_after is not None:
                audit(cur, "login", "failure", detail={"reason": "rate_limited"},
                      ip=ip)
                conn.commit()
                raise HTTPException(429, {"error": "too_many_attempts"},
                                    headers={"Retry-After": str(retry_after)})

            # Domain allowlist (packages.../auth/email_allowlist.py). AFTER the
            # per-IP lockout (a locked IP still gets 429 first, so this can never
            # be used to sidestep the lockout) and BEFORE the account lookup and
            # Argon2. This is a domain POLICY verdict, not an account-existence
            # oracle -- a specific message leaks nothing about whether an account
            # exists -- so a refused domain never reaches the KDF. It is NOT
            # recorded as a throttle failure: it is a fixed policy decision, not
            # a password guess, and must not help an attacker fill the bucket.
            if not email_is_permitted(body.email):
                audit(cur, "login", "denied",
                      detail={"reason": "email_domain_not_permitted"}, ip=ip)
                conn.commit()
                raise HTTPException(403, {"error": "email_domain_not_permitted"})

            cur.execute(
                "SELECT id, password_hash, status FROM portal_auth.account "
                "WHERE email_norm=%s", (email_norm,))
            row = cur.fetchone()
            # Always run the KDF, even for an unknown address, so response time
            # does not reveal whether the account exists.
            stored = row[1] if row else passwords.DUMMY_HASH
            ok, _ = await passwords.verify(stored, body.password)
            if not row or not ok or row[2] != "active":
                _throttle_record_failure(cur, ip)
                audit(cur, "login", "failure",
                      detail={"email_sha256": sha256(email_norm.encode()).hexdigest()[:16]},
                      ip=ip)
                conn.commit()
                raise HTTPException(401, {"error": "invalid_credentials"})

            _throttle_reset(cur, ip)        # a correct login relaxes the lock
            token, csrf = new_session(cur, row[0], ip)
            audit(cur, "login", "success", account_id=row[0], ip=ip)
        conn.commit()

    response.set_cookie(SESSION_COOKIE, token,
                        max_age=settings().SESSION_HOURS * 3600, **_cookie_attrs())
    return {"status": "ok", "csrf": csrf}


@app.post("/api/auth/logout")
async def logout(response: Response, acct=Depends(current_account)):
    with db.cursor() as cur:
        cur.execute("UPDATE portal_auth.session SET superseded_at=now() WHERE id=%s",
                    (acct["session_id"],))
        audit(cur, "logout", "success", account_id=acct["account_id"])
    # Match the SET attributes exactly (Path/Secure/SameSite/HttpOnly) or the
    # browser will not treat this as the same cookie and will not delete it.
    response.delete_cookie(SESSION_COOKIE, **_cookie_attrs())
    return {"status": "ok"}


# --------------------------------------------------------- password reset flow
_FORGOT_GENERIC = {"status": "if_the_account_exists_an_email_has_been_sent"}


@app.post("/api/auth/forgot-password")
async def forgot_password(body: ForgotIn, request: Request,
                          background: BackgroundTasks):
    """Request a password-reset email.

    ANTI-ENUMERATION: ALWAYS returns 200 with the same generic body, whether or
    not the address is allowlisted, whether or not an account exists, and whether
    or not the mail actually sends. The allowlist + account check runs
    internally; only a real, allowlisted, ACTIVE account (and only when the
    per-IP budget is not spent) gets a token and an email. The send runs in a
    background task, so response timing does not betray which case occurred and a
    mailer outage is invisible to the caller. The request is audit-logged; the
    token never is.
    """
    ip = _client_ip(request)
    email_norm = body.email.strip().lower()

    token: str | None = None
    to_addr: str | None = None
    lang = "nl"

    with db.pool().connection() as conn:
        conn.autocommit = False
        with conn.cursor() as cur:
            limited = _forgot_rate_limited(cur, ip)
            if not limited and email_is_permitted(body.email):
                cur.execute(
                    "SELECT id, email_display, lang FROM portal_auth.account "
                    "WHERE email_norm=%s AND status='active'", (email_norm,))
                row = cur.fetchone()
                if row:
                    account_id, to_addr, lang = row[0], row[1], row[2]
                    token = secrets.token_urlsafe(32)
                    cur.execute(
                        """INSERT INTO portal_auth.password_reset
                             (account_id, token_hash, expires_at)
                           VALUES (%s,%s, now() + interval '1 hour')""",
                        (account_id, sha256(token.encode()).digest()))
            audit(cur, "forgot_password",
                  "denied" if limited else "success",
                  detail={"email_sha256": sha256(email_norm.encode()).hexdigest()[:16],
                          "rate_limited": limited,
                          "mail_queued": token is not None}, ip=ip)
        conn.commit()

    if token is not None and to_addr is not None:
        link = (f"{settings().PORTAL_PUBLIC_URL.rstrip('/')}"
                f"/reset-password?token={token}")
        subject, html, text = _reset_email(link, lang)
        # Fire-and-forget: mailer.send never raises and the response is already
        # decided, so a slow or down mailer changes nothing the caller can see.
        background.add_task(mailer.send, to_addr, subject, html, text)

    return _FORGOT_GENERIC


@app.post("/api/auth/reset-password")
async def reset_password(body: ResetIn, request: Request):
    """Complete a password reset using the token from the emailed link.

    Rejects an unknown, expired or already-used token — and, defence in depth, a
    token whose account is no longer allowlisted or active — with one generic
    error that distinguishes none of those cases. On success it writes the new
    Argon2 hash, marks the token used (atomically, so a double-submit loses),
    burns any other outstanding tokens for the account, and SUPERSEDES EVERY
    live session for the account, so a stolen session cannot outlive the reset.
    """
    ip = _client_ip(request)
    token_hash = sha256(body.token.encode()).digest()
    bad = HTTPException(400, {"error": "invalid_or_expired_token"})

    with db.pool().connection() as conn:
        conn.autocommit = False
        with conn.cursor() as cur:
            cur.execute(
                """SELECT pr.id, pr.account_id, pr.used_at,
                          (pr.expires_at > now()) AS live,
                          a.email_norm, a.status
                     FROM portal_auth.password_reset pr
                     JOIN portal_auth.account a ON a.id = pr.account_id
                    WHERE pr.token_hash = %s""",
                (token_hash,))
            row = cur.fetchone()
            valid = (bool(row) and row[2] is None and row[3]
                     and row[5] == "active" and email_is_permitted(row[4]))
            if not valid:
                audit(cur, "reset_password", "failure",
                      detail={"reason": "invalid_or_expired"}, ip=ip)
                conn.commit()
                raise bad

            reset_id, account_id, _used, _live, email_norm, _status = row
            errs = passwords.policy_errors(body.new_password,
                                           [email_norm.split("@")[0]])
            if errs:
                # Do not consume the token on a weak password — allow a retry.
                audit(cur, "reset_password", "failure", account_id=account_id,
                      detail={"reason": "weak_password"}, ip=ip)
                conn.commit()
                raise HTTPException(400, {"error": "weak_password", "details": errs})

            pw_hash = await passwords.hash_password(body.new_password)

            cur.execute(
                "UPDATE portal_auth.password_reset SET used_at=now() "
                "WHERE id=%s AND used_at IS NULL RETURNING id", (reset_id,))
            if cur.fetchone() is None:            # lost a concurrent double-submit
                conn.rollback()
                raise bad

            cur.execute("UPDATE portal_auth.account SET password_hash=%s WHERE id=%s",
                        (pw_hash, account_id))
            cur.execute(
                "UPDATE portal_auth.session SET superseded_at=now() "
                "WHERE account_id=%s AND superseded_at IS NULL", (account_id,))
            cur.execute(
                "UPDATE portal_auth.password_reset SET used_at=now() "
                "WHERE account_id=%s AND used_at IS NULL", (account_id,))
            audit(cur, "reset_password", "success", account_id=account_id, ip=ip)
        conn.commit()

    return {"status": "password_reset"}


@app.get("/api/me")
async def me(acct=Depends(current_account)):
    return {"lang": acct["lang"], "theme": acct["theme"], "role": acct["role"],
            "tenant": acct["tenant"], "tenant_name": acct["tenant_name"],
            "csrf": acct["csrf"],
            # The UI must not guess whether a figure is exact. Writing "10" for a
            # rounded count is a false claim of precision; writing "≈10" for a
            # true one understates the data. /api/me is fetched once at boot,
            # before any figure renders.
            "disclosure_profile": PROFILE,
            "exact_counts": is_exact(),
            # The client keeps a redundant fail-closed gate. It must agree with
            # this, or it censors data the server published.
            "k_cell": K_CELL}


@app.get("/api/meta/auth-policy")
async def auth_policy():
    """Unauthenticated on purpose: the sign-in form needs it before anyone has
    an account, and it reveals only the length floor, which the error message
    would state anyway. Serving it stops the form from hardcoding a number that
    can drift out of step with the server and reject a valid password.

    `cohort_n` USED TO RIDE ALONG and no longer does. Controller instruction,
    2026-08-08: the sign-in page must not point out how many people took part.
    It was serving that figure to anyone who loaded the page, where it was both
    printed as a sentence and drawn as one countable dot per consented resident.

    The old justification was that /api/meta/refresh and /api/meta/methodology
    already serve the cohort size, so this added nothing. That reasoning had the
    argument backwards: those two describe a build to a reader who has already
    signed in, whereas this endpoint answers before anyone has authenticated at
    all. "It leaks elsewhere too" is a reason to look at the other two, not a
    licence for a third.

    What is left is the password length floor, which the error message would
    state anyway, and which stops the form hardcoding a number that can drift
    out of step with the server and reject a valid password.
    """
    return {"password_min_length": passwords.min_length()}


@app.get("/api/meta/methodology")
async def methodology(acct=Depends(current_account)):
    """Everything the portal states about how its own figures are made.

    AUTHENTICATED since 2026-08-08. It was not, and it answered an anonymous
    caller with `respondents`, a cohort definition naming that number in a
    sentence, and `areas_single_respondent` — how many places hold exactly one
    person. Those are the two figures an attacker most wants before starting,
    and the endpoint handed them over without a session. Its only caller is the
    Method tab, which nobody reaches without signing in.

    MEASURED, NOT WRITTEN DOWN. The Method page used to carry its own copy of
    these numbers and told readers that counts were rounded to the nearest 5 and
    that "≈15 means 13–17" — while the live build was publishing exact counts
    under the research profile. A methodology note that disagrees with the
    product is worse than no note, because the reader has no way to tell which
    of the two is lying.

    So nothing here is a literal a build can leave behind. The thresholds come
    from packages.privacy.thresholds, the sentences describing them are
    generated from those same constants, and every count — cohort, areas,
    per-question denominators, advice — is queried from the live cube. The
    geography rationale is the clearest case: it was written as "24 of 29
    postcodes hold one respondent" and the cube has since moved to 20 of 26.

    Unauthenticated, like the other /api/meta routes. It carries thresholds,
    build provenance and totals — facts about the cube, never about a person —
    and /api/meta/refresh already serves the cohort size on the same terms.
    """
    with db.cursor() as cur:
        cur.execute("""SELECT id, built_at, source_mode, cohort_n, etl_version,
                              taxonomy_hash
                         FROM portal_agg.build WHERE is_live""")
        bid, built_at, source_mode, cohort_n, etl_version, tax_hash = cur.fetchone()

        # Areas, and how many of them hold a single respondent. This pair is the
        # entire argument for rolling the region layer up to one postcode digit,
        # so it is measured on the build actually being served.
        cur.execute("""SELECT count(*), count(*) FILTER (WHERE n = 1) FROM
                         (SELECT count(*) AS n FROM portal_agg.respondent_dim
                           WHERE build_id = %s AND pc4 IS NOT NULL
                       GROUP BY country, pc4) a""", (bid,))
        areas_n, areas_single = cur.fetchone()

        # The measurement MAX_FILTER_DEPTH rests on: respondents who are unique
        # on postcode + household size + home type, i.e. on three attributes.
        cur.execute("""SELECT count(*) FILTER (WHERE n = 1) FROM
                         (SELECT count(*) AS n FROM portal_agg.respondent_dim
                           WHERE build_id = %s
                       GROUP BY pc4, hh_size_band, home_type) a""", (bid,))
        unique_at_depth3 = cur.fetchone()[0]

        # Per-question denominators. Every figure carries its own n because they
        # genuinely differ; the page states the spread rather than asserting it.
        cur.execute("""SELECT min(n), max(n), count(*) FROM
                         (SELECT count(DISTINCT rid) AS n FROM portal_agg.fact_answer
                           WHERE build_id = %s GROUP BY q_num) a""", (bid,))
        q_min, q_max, q_answered = cur.fetchone()

        cur.execute("""SELECT count(*), count(*) FILTER (WHERE expert_rated)
                         FROM portal_agg.advice WHERE build_id = %s""", (bid,))
        advice_n, advice_rated = cur.fetchone()

    exact = is_exact()
    released = bool(settings().PORTAL_DATA_RELEASE_APPROVED)

    # min()/max() over an empty grouping are NULL. A cube with no published
    # answers is pathological, but it must not put the word "None" into a
    # sentence a reader is being asked to trust.
    q_min, q_max = q_min or 0, q_max or 0

    def thousands(n: int, sep: str) -> str:
        return f"{n:,}".replace(",", sep)

    # What a single number on screen means. Generated from ROUNDING_BASE and
    # K_CELL so the claim and the behaviour cannot come apart: rounding_interval
    # is the same function the figure components use to render the band.
    if exact:
        counts_policy_en = (
            "Every figure is a true count of people. Nothing is rounded and no "
            "group is withheld for being small, so an area holding one resident "
            "is published as one.")
        counts_policy_nl = (
            "Elk cijfer is een werkelijk aantal personen. Er wordt niets "
            "afgerond en geen enkele groep wordt achtergehouden omdat die klein "
            "is; een gebied met één bewoner wordt dus als één gepubliceerd.")
    else:
        shown = 3 * ROUNDING_BASE
        lo, hi = rounding_interval(shown)
        counts_policy_en = (
            f"Counts are rounded to the nearest {ROUNDING_BASE} and written with "
            f"a ≈, so ≈{shown} means a true value between {lo} and {hi}. Any "
            f"group of fewer than {K_CELL} residents is withheld entirely.")
        counts_policy_nl = (
            f"Aantallen worden afgerond op veelvouden van {ROUNDING_BASE} en met "
            f"een ≈ geschreven; ≈{shown} betekent dus een werkelijke waarde "
            f"tussen {lo} en {hi}. Groepen met minder dan {K_CELL} bewoners "
            f"worden helemaal niet getoond.")

    return {
        "min_cell": K_CELL, "min_cell_health": K_HEALTH,
        "cohort_floor": COHORT_FLOOR, "max_filter_depth": MAX_FILTER_DEPTH,
        "rounding_base": ROUNDING_BASE, "pct_min_denominator": PCT_MIN_DENOM,
        "publication_gate": MIN_NET_COHORT_DELTA,

        # Which of the two profiles produced what is on screen. The UI must not
        # infer this from the thresholds: k=1 and base=1 happen to imply exact
        # figures today, and a reader is owed the name of the decision, not a
        # deduction from its side effects.
        "disclosure_profile": PROFILE,
        "exact_counts": exact,
        "counts_policy_en": counts_policy_en,
        "counts_policy_nl": counts_policy_nl,
        "profile_note_en": (
            "This build runs under the research profile: the data controller "
            "reading their own respondents on their own machine, and it is not "
            "given to a housing association. A build an association receives "
            "runs under the association profile, where counts are rounded and "
            "small groups are withheld."
            if exact else
            "This build runs under the association profile, the product as a "
            "third party receives it."),
        "profile_note_nl": (
            "Deze build draait onder het onderzoeksprofiel: de "
            "verwerkingsverantwoordelijke leest de eigen respondenten op de "
            "eigen machine, en deze build gaat niet naar een woningcorporatie. "
            "Een build die een corporatie ontvangt, draait onder het "
            "corporatieprofiel, waarin aantallen worden afgerond en kleine "
            "groepen worden achtergehouden."
            if exact else
            "Deze build draait onder het corporatieprofiel: het product zoals "
            "een derde partij het ontvangt."),

        # Who the figures describe. Cohort membership is `consent = true` in the
        # source, and a respondent whose postcode did not resolve is kept —
        # dropping someone over one malformed field biases every other figure.
        "respondents": cohort_n,
        "questions_answered": q_answered,
        "denominator_min": q_min,
        "denominator_max": q_max,
        "cohort_definition_en": (
            f"The cohort is every respondent who gave consent in the MAI-Home "
            f"study: {cohort_n} people. Nobody is dropped for answering only "
            f"part of the questionnaire, and a respondent whose postcode could "
            f"not be resolved keeps their answers and their place in every "
            f"denominator."),
        "cohort_definition_nl": (
            f"Het cohort bestaat uit iedere respondent die in het "
            f"MAI-Home-onderzoek toestemming heeft gegeven: {cohort_n} personen. "
            f"Niemand valt af omdat de vragenlijst maar deels is ingevuld, en "
            f"een respondent van wie de postcode niet te herleiden was, behoudt "
            f"de antwoorden en de plaats in elke noemer."),
        "denominator_policy_en": (
            f"The n beside a figure is the number of people who answered that "
            f"question, not the size of the cohort. Across the {q_answered} "
            f"questions it ranges from {q_min} to {q_max}, so a single shared "
            f"denominator would misreport most of them."),
        "denominator_policy_nl": (
            f"De n naast een figuur is het aantal mensen dat díe vraag heeft "
            f"beantwoord, niet de omvang van het cohort. Over de {q_answered} "
            f"vragen loopt dat van {q_min} tot {q_max}; één gedeelde noemer zou "
            f"de meeste figuren verkeerd weergeven."),

        # Two resolutions, and the difference between them is a disclosure
        # decision rather than a display one. The region PARTITION is published
        # at country + first postcode digit under PRIV-10. Individual AREAS are
        # published at the four-digit postcode, as points, and each one faces
        # the ordinary cell floor.
        "geography_resolution": "country + first postcode digit",
        "geography_resolution_nl": "land + eerste postcodecijfer",
        "area_resolution": "four-digit postcode area (PC4 centroid)",
        "area_resolution_nl": "viercijferig postcodegebied (PC4-centroïde)",
        "areas_total": areas_n,
        "areas_single_respondent": areas_single,
        "unique_at_depth3": unique_at_depth3,
        "geography_rationale_en": (
            f"{areas_single} of the {areas_n} four-digit postcode areas in this "
            f"study hold exactly one respondent, so a finer partition than "
            f"country plus first digit would identify individuals. "
            + (f"Individual areas are still drawn as points at their own count, "
               f"however small, because this build publishes exact figures."
               if K_CELL <= 1 else
               f"An individual area is drawn only where its count reaches "
               f"{K_CELL}.")),
        "geography_rationale_nl": (
            f"{areas_single} van de {areas_n} viercijferige postcodegebieden in "
            f"dit onderzoek bevatten precies één respondent; een fijnere "
            f"indeling dan land plus eerste cijfer zou personen identificeerbaar "
            f"maken. "
            + (f"Losse gebieden worden wel als punt getekend met hun eigen "
               f"aantal, hoe klein ook, omdat deze build exacte cijfers "
               f"publiceert."
               if K_CELL <= 1 else
               f"Een los gebied wordt alleen getekend als het aantal {K_CELL} "
               f"bereikt.")),
        "area_caveat_en": (
            "A postcode area is drawn at the centre of the whole four-digit "
            "area, which covers a few thousand households. It is not an address."),
        "area_caveat_nl": (
            "Een postcodegebied wordt getekend in het midden van het hele "
            "viercijferige gebied, dat enkele duizenden huishoudens omvat. "
            "Het is geen adres."),

        # What the cube does not hold. The list is the one in
        # db/40_portal_agg_tables.sql, which is where it is enforced.
        "not_collected_en": (
            "The published data holds no name, no account or chat identifier, "
            "no street or house number, no conversation text, and no time of "
            "day. A respondent is a per-build surrogate number, five coarse "
            "bands, the four-digit postcode area they gave, and the day they "
            "joined the study."),
        "not_collected_nl": (
            "De gepubliceerde gegevens bevatten geen naam, geen account- of "
            "chat-identificatie, geen straat of huisnummer, geen gesprekstekst "
            "en geen tijdstip. Een respondent is een volgnummer per build, vijf "
            "grove categorieën, het opgegeven viercijferige postcodegebied, en "
            "de dag waarop diegene aan het onderzoek begon."),
        # Scoped to the portal on purpose, exactly like the sentence above it.
        # This read "Conversation text is never stored or displayed", which is
        # a claim about the study, and as a claim about the study it is false
        # in three places: `chat_history` holds 1,517 messages, 129 of them
        # genuine utterances the ETL classifies; `guardrail_events.details`
        # carries up to 500 characters of the resident's own words on a
        # refusal — since 2026-08-09 only for the four adversarial and hazard
        # decisions, the rest keeping a length and no text (`docs/GUARDRAILS.md`
        # § What the safety log keeps of a message); and 30 utterances are
        # quoted word for word in `guardrails/rails/scope.co`, a tracked file
        # (`docs/GUARDRAILS.md`). Those are the research corpus and its safety
        # trail. What is true, and all this sentence may promise, is that none
        # of it is reachable from here — no page renders a participant's words
        # and `portal_agg` has no column that could carry them. Do not restore
        # the absolute; say where the text lives instead.
        "free_text_policy_en": (
            "No conversation text is published in this portal: nothing on any "
            "page is a participant's own words, and the published data has no "
            "field that could carry them. Topics come from a fixed, "
            "hand-translated list. The messages themselves stay in the study "
            "database — they are the research corpus — and are not released "
            "here."),
        "free_text_policy_nl": (
            "In dit portaal wordt geen gesprekstekst gepubliceerd: niets op "
            "enige pagina is de eigen tekst van een deelnemer, en de "
            "gepubliceerde gegevens hebben geen veld dat die kan bevatten. "
            "Onderwerpen komen uit een vaste, handmatig vertaalde lijst. De "
            "berichten zelf blijven in de onderzoeksdatabase — dat is het "
            "onderzoekscorpus — en worden hier niet vrijgegeven."),
        "filter_depth_rationale_en": (
            f"At most {MAX_FILTER_DEPTH} filters may be combined. On three "
            f"ordinary attributes — postcode area, household size and home type "
            f"— {unique_at_depth3} of these {cohort_n} respondents are already "
            f"unique, so depth {MAX_FILTER_DEPTH} is the most this data bears."
            + (" It is the one control the research profile does not relax."
               if exact else "")),
        "filter_depth_rationale_nl": (
            f"Er mogen maximaal {MAX_FILTER_DEPTH} filters worden gecombineerd. "
            f"Op drie gewone kenmerken — postcodegebied, huishoudgrootte en "
            f"woningtype — zijn {unique_at_depth3} van deze {cohort_n} "
            f"respondenten al uniek, dus diepte {MAX_FILTER_DEPTH} is het "
            f"maximum dat deze gegevens dragen."
            + (" Dit is de enige maatregel die het onderzoeksprofiel niet "
               "versoepelt." if exact else "")),

        # The advice library. Reference content, not participant data: it comes
        # from the source `synthetic_advice` table, so no respondent contributed
        # a word of it and nothing in it is withheld.
        "advice_total": advice_n,
        "advice_expert_rated_total": advice_rated,
        "advice_expert_rated": advice_rated > 0,
        "advice_human_scored": advice_rated,
        "advice_source_en": (
            f"The measures library is reference material: "
            f"{thousands(advice_n, ',')} validated suggestions compiled for this "
            f"project, not written by residents and not derived from anything a "
            f"respondent said."),
        "advice_source_nl": (
            f"De maatregelenbibliotheek is referentiemateriaal: "
            f"{thousands(advice_n, '.')} gevalideerde suggesties die voor dit "
            f"project zijn samengesteld, niet geschreven door bewoners en niet "
            f"afgeleid uit wat een respondent heeft gezegd."),
        "advice_caveat_en": (
            "Almost the whole library scores 9-10 on feasibility, so the scores "
            "separate very little. They must not be read as a ranking; the list "
            "is ordered by topic and compared on relevance."),
        "advice_caveat_nl": (
            "Bijna de hele bibliotheek scoort 9-10 op haalbaarheid, dus de scores "
            "onderscheiden nauwelijks. Lees ze niet als een rangschikking; de "
            "lijst is op onderwerp geordend en wordt op relevantie vergeleken."),

        # Provenance. A reader who spots something wrong needs to be able to say
        # which cube they were looking at, and a figure with no date behind it
        # cannot be checked against anything.
        "build": {
            "id": bid,
            "built_at": built_at.isoformat(),
            "source_mode": source_mode,
            "cohort_n": cohort_n,
            "etl_version": etl_version,
            "taxonomy_hash": tax_hash,
            "release_approved": released,
        },
        "release_note_en": (
            "Approved for release. Figures come from the study's real responses."
            if released else
            "This cube was built from the study's real responses, but it has "
            "not been signed off for release to a third party, which is why "
            "every page carries a notice. That sign-off is an approval step, "
            "not a statement about where the figures came from."),
        "release_note_nl": (
            "Vrijgegeven. De cijfers komen uit de echte antwoorden van het "
            "onderzoek."
            if released else
            "Deze gegevens zijn opgebouwd uit de echte antwoorden van het "
            "onderzoek, maar zijn niet vrijgegeven voor derden; daarom staat op "
            "elke pagina een melding. Die vrijgave is een goedkeuringsstap, geen "
            "uitspraak over de herkomst van de cijfers."),
    }


@app.get("/api/meta/data-quality")
async def data_quality():
    """Counts and reason codes only, never the offending values (PRIV-25)."""
    with db.cursor() as cur:
        cur.execute("SELECT notes FROM portal_agg.build WHERE is_live")
        notes = cur.fetchone()[0] or {}
    if isinstance(notes, str):
        notes = json.loads(notes)
    return {"geography_excluded": notes.get("rejects", {}),
            # A repair is not an exclusion, and reporting them under one heading
            # would say a respondent was dropped when they were placed. The one
            # record here gave a full six-character postcode; the letters were
            # discarded and the four digits kept.
            "geography_repaired": notes.get("repairs", {}),
            # How much of the cohort the map can actually draw, as counts:
            # city = placed on a PC4 centroid, region_only = the postcode has no
            # centroid so only the region is known, unplaced = no usable postcode.
            "geography_placement": notes.get("placement", {}),
            "answer_source": "button_indices",
            "answer_source_note_en": (
                "Answers are read from the survey's own button telemetry rather "
                "than stored label text, which has drifted from the option lists "
                "on several questions."),
            # The Dutch used to live in the Method component as a hand copy of
            # this sentence, which is a second place for it to fall out of step.
            # Both languages ship from the one route that owns the claim.
            "answer_source_note_nl": (
                "Antwoorden worden gelezen uit de knoptelemetrie van de "
                "vragenlijst zelf, niet uit opgeslagen labelteksten, die bij "
                "meerdere vragen zijn afgeweken van de antwoordopties."),
            "reconciliation": notes.get("reconciliation", {})}


@app.get("/api/meta/refresh")
async def refresh_status(acct=Depends(current_account)):
    """Build freshness for the header. AUTHENTICATED since 2026-08-08 — it
    returned `cohort_n` to an anonymous caller. Called only from Overview and
    App, both of which render behind the sign-in screen."""
    with db.cursor() as cur:
        cur.execute("""SELECT published_cohort_n, last_success_at,
                              consecutive_failures, breaker_open_until
                         FROM portal_agg.refresh_state WHERE id=true""")
        n, ok_at, fails, breaker = cur.fetchone()
    return {"cohort_n": n, "last_success_at": ok_at,
            "degraded": bool(fails), "serving_last_good": bool(breaker),
            "publication_gate": MIN_NET_COHORT_DELTA}


@app.get("/api/cohorts")
async def cohorts(acct=Depends(current_account)):
    """The enumerated manifest — the complete, permanent list of every view an
    association can request. A key absent from here 404s with no query run."""
    with db.cursor() as cur:
        cur.execute("""SELECT cohort_key, filters, depth, publishable
                         FROM portal_agg.cohort_manifest
                        WHERE build_id = (SELECT id FROM portal_agg.build WHERE is_live)
                          AND publishable
                     ORDER BY depth, cohort_key""")
        rows = cur.fetchall()
    return {"cohorts": [{"key": k, "filters": f, "depth": d} for k, f, d, _ in rows]}


# ------------------------------------------------------------------ panels
def _resolve_cohort(cur, cohort_key: str) -> tuple[dict, int]:
    """PRIV-13: an unlisted key returns 404 with NO aggregate query performed.
    The manifest lookup is the only thing that runs."""
    cur.execute("""SELECT filters, cohort_n FROM portal_agg.cohort_manifest
                    WHERE build_id=(SELECT id FROM portal_agg.build WHERE is_live)
                      AND cohort_key=%s""", (cohort_key,))
    row = cur.fetchone()
    if row is None:
        raise HTTPException(404, {"error": "cohort_not_in_manifest"})
    filters = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    return filters, row[1]


def _areas(area: str | None) -> list[str]:
    """Parse the `area` query parameter, or 400. Never a 500 and never silence:
    a mistyped postcode that is quietly ignored returns the WHOLE cohort's
    figures under a label saying "your areas", which is the worst outcome
    available here."""
    try:
        return panels.parse_areas(area)
    except ValueError as exc:
        raise HTTPException(400, {"error": "invalid_area", "detail": str(exc)})


def _scope(cur, cohort_key: str, areas: list[str]) -> tuple[dict, int]:
    """Resolve the cohort, narrow it to the selected areas, and return its TRUE
    size.

    The recomputation is the point. cohort_manifest.cohort_n is the size of the
    unnarrowed cohort, and using it would carry a 40-person publishability
    decision over to the two people who live in the one area the caller asked
    for. Every floor downstream — COHORT_FLOOR, the percentage denominator, the
    Wilson interval — is applied to the number this returns.
    """
    filters, cohort_n = _resolve_cohort(cur, cohort_key)
    if areas:
        where, params = panels.cohort_predicate(filters, areas)
        cur.execute(f"""SELECT count(*) FROM portal_agg.respondent_dim r
                         WHERE r.build_id=(SELECT id FROM portal_agg.build WHERE is_live)
                           AND {where}""", params)
        cohort_n = cur.fetchone()[0]
    return filters, cohort_n


def _scope_key(cohort_key: str, areas: list[str]) -> str:
    """What gets written to portal_auth.query_log.

    The areas belong in the audit trail: area selection is the one filter a
    caller can compose freely, so the record of which sets were asked for is
    what makes a caller walking the lattice visible. The value is bounded and
    validated — a sorted list of four-digit codes, capped at MAX_AREAS — so
    this stays a key and never becomes free text.
    """
    return cohort_key if not areas else f"{cohort_key};areas={','.join(areas)}"


def _places(cur, build: str, where: str, params: dict, cohort_n: int) -> list[dict]:
    """The map's area layer for the current selection.

    Two queries, and they are deliberately different: the vocabulary comes from
    dim_place (every postcode in the BUILD) and only the counts come from the
    selection. See panels.places_payload for why that separation is load-bearing.
    """
    cur.execute(f"SELECT cc, pc4, place, x, y FROM portal_agg.dim_place "
                f"WHERE build_id={build} ORDER BY cc, pc4")
    vocabulary = [(cc, pc, place, float(x), float(y))
                  for cc, pc, place, x, y in cur.fetchall()]
    cur.execute(f"""SELECT lower(r.country), r.pc4, count(*)
                      FROM portal_agg.respondent_dim r
                     WHERE r.build_id={build} AND {where} AND r.pc4 IS NOT NULL
                  GROUP BY 1,2""", params)
    counts = {(cc, pc): n for cc, pc, n in cur.fetchall()}
    return panels.places_payload(vocabulary, counts, cohort_n)


def _suppressed_response(reason: str, cohort_n: int) -> dict:
    """PRIV-03: a thin cohort suppresses the ENTIRE response, atomically, with
    zero numerics anywhere in the body. Degrading per panel would itself leak —
    which panel survived tells you which attribute is rare.

    EMPTY IS NOT SUPPRESSED. Selecting region BE-2 together with area 6412
    (Heerlen, in the Netherlands) describes nobody, and the honest answer is
    that nobody lives in both. The response used to call that a privacy
    suppression — "too few residents to report on without identifying
    individuals" — which is false in a way that matters twice over: it accuses
    the reader of nearly exposing someone when they have merely combined two
    filters that do not overlap, and it withholds nothing, because there is
    nothing there to withhold. Under the research profile the floor is 1, so
    the ONLY way to reach this branch is an empty set, and every message the
    reader saw was the wrong one.

    Emitting cohort_n for the empty case is safe: zero people is not a fact
    about anybody. The thin case still emits no numerics at all.
    """
    empty = cohort_n == 0
    if empty:
        return {"cohort_suppressed": True, "reason_code": "cohort_empty",
                "cohort_n": 0, "figures": [],
                "message_en": ("No residents match this combination of filters. "
                               "Try removing one of them."),
                "message_nl": ("Geen bewoners voldoen aan deze combinatie van "
                               "filters. Verwijder er een.")}
    return {"cohort_suppressed": True, "reason_code": reason, "figures": [],
            "message_en": (f"This selection covers too few residents to report "
                           f"on without identifying individuals."),
            "message_nl": ("Deze selectie bevat te weinig bewoners om over te "
                           "rapporteren zonder personen identificeerbaar te maken.")}


@app.get("/api/panels/{panel}")
async def panel(panel: str, cohort: str = "all", area: str | None = None,
                acct=Depends(current_account)):
    t0 = time.monotonic()
    known = {"needs", "homes", "health", "concerns", "geography", "devices"}
    if panel not in known:
        raise HTTPException(404, {"error": "unknown_panel"})
    areas = _areas(area)
    key = _scope_key(cohort, areas)

    with db.pool().connection() as conn, conn.cursor() as cur:
        filters, cohort_n = _scope(cur, cohort, areas)

        if not panels.cohort_is_publishable(cohort_n):
            body = _suppressed_response("cohort_below_floor", cohort_n)
            _log_query(cur, acct, panel, key, cohort_n, 0, 0, "cohort_suppressed", t0)
            return body

        where, params = panels.cohort_predicate(filters, areas)
        build = "(SELECT id FROM portal_agg.build WHERE is_live)"
        figures = []
        places: list[dict] | None = None

        if panel == "geography":
            cur.execute(f"""SELECT r.region, count(*) FROM portal_agg.respondent_dim r
                             WHERE r.build_id={build} AND {where} AND r.region IS NOT NULL
                          GROUP BY r.region""", params)
            counts = dict(cur.fetchall())
            from maihome_etl.geo import region_label
            labels = {r: region_label(r) for r in list(counts) + ["OTHER"]}
            figures.append(panels.geography_figure(counts, cohort_n, labels))
            places = _places(cur, build, where, params, cohort_n)

        elif panel == "concerns":
            cur.execute(f"""SELECT c.topic_code, c.stance, count(DISTINCT c.rid)
                              FROM portal_agg.fact_concern c
                              JOIN portal_agg.respondent_dim r
                                ON r.build_id=c.build_id AND r.rid=c.rid
                             WHERE c.build_id={build} AND {where}
                          GROUP BY c.topic_code, c.stance""", params)
            rows = cur.fetchall()
            cur.execute(f"""SELECT topic_code, label_en, label_nl FROM portal_agg.dim_topic
                             WHERE build_id={build}""")
            tl = {c: (en, nl) for c, en, nl in cur.fetchall()}
            labels = {f"{t}|{s}": (f"{tl.get(t,(t,t))[0]}", f"{tl.get(t,(t,t))[1]}")
                      for t, s, _ in rows}
            figures.append(panels.concerns_figure(rows, labels, cohort_n))

        elif panel == "devices":
            cur.execute(f"""SELECT d.device_code, count(DISTINCT d.rid)
                              FROM portal_agg.fact_device_challenge d
                              JOIN portal_agg.respondent_dim r
                                ON r.build_id=d.build_id AND r.rid=d.rid
                             WHERE d.build_id={build} AND {where}
                          GROUP BY d.device_code ORDER BY 2 DESC""", params)
            rows = cur.fetchall()
            cur.execute(f"SELECT device_code, label_en, label_nl FROM portal_agg.dim_device "
                        f"WHERE build_id={build}")
            labels = {c: (en, nl) for c, en, nl in cur.fetchall()}
            figures.append(panels.question_figure(
                rows, labels, cohort_n, 0,
                "Systems and devices causing difficulty",
                "Systemen en apparaten die problemen geven", False))

        else:
            q_for = {"needs": (6, 8, 14, 17), "homes": (3, 4, 10, 11, 12, 13, 16),
                     "health": (5, 7, 15)}
            for q_num in q_for[panel]:
                cur.execute(f"""SELECT q_num, text_en, text_nl, touches_health
                                  FROM portal_agg.dim_question
                                 WHERE build_id={build} AND q_num=%s""", (q_num,))
                qm = cur.fetchone()
                if not qm:
                    continue
                cur.execute(f"""SELECT f.opt_idx, count(DISTINCT f.rid)
                                  FROM portal_agg.fact_answer f
                                  JOIN portal_agg.respondent_dim r
                                    ON r.build_id=f.build_id AND r.rid=f.rid
                                 WHERE f.build_id={build} AND f.q_num=%(qn)s AND {where}
                              GROUP BY f.opt_idx ORDER BY f.opt_idx""",
                            {**params, "qn": q_num})
                rows = cur.fetchall()
                cur.execute(f"""SELECT opt_idx, label_en, label_nl FROM portal_agg.dim_option
                                 WHERE build_id={build} AND q_num=%s""", (q_num,))
                labels = {str(i): (en, nl) for i, en, nl in cur.fetchall()}
                # Denominator is respondents who answered THIS question, not the
                # cohort — per-question n ranges 28..40 and a shared denominator
                # would misreport every one of them.
                cur.execute(f"""SELECT count(DISTINCT f.rid) FROM portal_agg.fact_answer f
                                  JOIN portal_agg.respondent_dim r
                                    ON r.build_id=f.build_id AND r.rid=f.rid
                                 WHERE f.build_id={build} AND f.q_num=%(qn)s AND {where}""",
                            {**params, "qn": q_num})
                denom = cur.fetchone()[0]
                figures.append(panels.question_figure(
                    rows, labels, denom, q_num, qm[1], qm[2], qm[3]))

        n_supp = sum(1 for f in figures for c in f.cells if c["n"] is None)
        n_cells = sum(len(f.cells) for f in figures)
        _log_query(cur, acct, panel, key, cohort_n, n_cells, n_supp, "served", t0)

    return {"cohort_suppressed": False, "cohort_n": cohort_n, "cohort_key": cohort,
            "areas": areas,
            "demonstration": not settings().PORTAL_DATA_RELEASE_APPROVED,
            "figures": [f.__dict__ for f in figures],
            **({"places": places} if places is not None else {})}


# The two cell states that mean the reader was given a number. Every other
# state on the wire is a cell the disclosure rules withdrew.
_PUBLISHED_STATES = frozenset({"published", "zero"})


def _cell_census(node) -> tuple[int, int, int]:
    """Walk a response body: (cells published, cells withheld, figures withheld).

    Every cell leaves panels._emit and panels.places_payload carrying its own
    `state`, so this counts what is actually on the wire rather than re-deriving
    the suppression rules a second time. That distinction is the whole point:
    a number computed from the thresholds would be a claim ABOUT the response,
    and the strip needs a measurement OF it.

    A figure the rules withdrew WHOLE (geography_figure is the only one that
    can) emits no cells at all, so a pure cell count reports "nothing withheld"
    beside a locked map. It is counted separately because it is a different
    unit — one withheld panel is an unknown number of withheld cells, and
    guessing how many would be inventing the figure this exists to stop.
    """
    published = withheld = figures = 0
    if isinstance(node, dict):
        if isinstance(node.get("state"), str) and "n" in node:
            return (1, 0, 0) if node["state"] in _PUBLISHED_STATES else (0, 1, 0)
        if node.get("suppressed") is True and "cells" in node:
            figures += 1
        children = node.values()
    elif isinstance(node, list):
        children = node
    else:
        return 0, 0, 0
    for child in children:
        p, w, f = _cell_census(child)
        published += p; withheld += w; figures += f
    return published, withheld, figures


def _log_query(cur, acct, route, cohort_key, cohort_n, cells, supp, outcome, t0):
    # `min_cell_n` records the floor that was in force when the row was written.
    # The column existed from the first schema and nothing ever filled it, which
    # left the log unable to answer the only question it is kept for: whether a
    # response that withheld nothing withheld nothing because there was nothing
    # to withhold, or because the floor was 1.
    cur.execute(
        """INSERT INTO portal_auth.query_log
             (session_id, account_id, route, cohort_key, cohort_n,
              cells_returned, cells_suppressed, min_cell_n, outcome, latency_ms)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (acct["session_id"], acct["account_id"], route, cohort_key, cohort_n,
         cells, supp, K_CELL, outcome, int((time.monotonic() - t0) * 1000)))


# ----------------------------------------------------------------- measures
@app.get("/api/measures")
async def measures(scenario: str | None = None, situation: str | None = None,
                   q: str | None = None, limit: int = 60, offset: int = 0,
                   acct=Depends(current_account)):
    """The advice library.

    This is reference content, not participant data — no respondent contributed
    it and no suppression applies. It is therefore the one place in the portal
    that can be information-dense, and it carries the 'what could we actually
    do' layer the aggregate panels cannot.

    Scores are exposed but explicitly NOT used to rank: 88% of the corpus sits
    at 9-10 on feasibility, so a ranking would separate almost nothing while
    looking decisive. Ordering is by scenario then id so it is stable.

    What this endpoint must NOT say is that the library is unvalidated. It used
    to, in the caveat and on every card, on the strength of `expert_rated`
    being empty in this cube. That flag records whether THIS BUILD carries the
    scoring rows; the controller confirmed 2026-09-03 that the corpus and its
    scores are human-validated. The absence is a gap in the cube, not a verdict
    on the advice.

    The one place feasibility does anything is the EXAMPLE on a need card, where
    it is an eligibility mask and still not an ordering — see the insights
    section and embed.py (5). Nothing here is withheld because of it: this list
    serves the scenario in full, low scores and all, because a reader browsing
    a library can see the number for themselves.
    """
    build = "(SELECT id FROM portal_agg.build WHERE is_live)"
    # The library is served in full: the suggestions are validated content.
    #
    # `expert_rated` was once read here as "has this been reviewed", and
    # filtering on it emptied the page of 4,670 validated rows. It is not that
    # field: it records whether the scoring rows made it into this build, and
    # they did not. Neither the filter nor the old "not expert-rated" caveat
    # belongs here.
    clauses, params = [f"build_id = {build}"], {}
    if scenario:
        clauses.append("scenario = %(sc)s"); params["sc"] = scenario
    if situation:
        clauses.append("situation = %(si)s"); params["si"] = situation
    if q:
        clauses.append("text_en ILIKE %(q)s"); params["q"] = f"%{q}%"
    where = " AND ".join(clauses)

    with db.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM portal_agg.advice WHERE {where}", params)
        total = cur.fetchone()[0]
        cur.execute(
            f"""SELECT advice_id, situation, scenario, sub_scenario, text_en,
                       feasibility, usefulness, expert_rated
                  FROM portal_agg.advice WHERE {where}
              ORDER BY scenario, advice_id LIMIT %(lim)s OFFSET %(off)s""",
            {**params, "lim": min(limit, 200), "off": offset})
        rows = cur.fetchall()
    return {
        "total": total, "offset": offset,
        "items": [{"id": r[0], "situation": r[1], "scenario": r[2],
                   "sub_scenario": r[3], "text": r[4],
                   "feasibility": float(r[5]) if r[5] is not None else None,
                   "usefulness": float(r[6]) if r[6] is not None else None,
                   "expert_rated": r[7]} for r in rows],
        # How many scoring rows this BUILD carries — not a claim about whether
        # the advice was scored. It is zero here because the scores were never
        # loaded into the cube.
        "expert_rated_total": 0,
        # The corpus is validated and the unsafe scenarios were removed before
        # it ever reached the portal. The list is still not ORDERED by score,
        # because the right measure for a need is found by RELEVANCE rather
        # than by picking the highest number, and 88% of the rows sit at 9-10
        # on feasibility. That is a statement about ordering, and deliberately
        # not one about provenance.
        "caveat_en": ("These suggestions are validated reference content, and unsafe "
                      "scenarios have already been removed. Nearly the whole library "
                      "scores 9-10 on feasibility, so the list is ordered by topic "
                      "rather than by score — compare on relevance, not on rank."),
        "caveat_nl": ("Deze suggesties zijn gevalideerd referentiemateriaal; onveilige "
                      "scenario's zijn er vooraf uit gehaald. Bijna de hele bibliotheek "
                      "scoort 9-10 op haalbaarheid, dus de lijst is op onderwerp "
                      "geordend en niet op score — vergelijk op relevantie, niet op "
                      "volgorde."),
    }


@app.get("/api/measures/facets")
async def measure_facets(acct=Depends(current_account)):
    build = "(SELECT id FROM portal_agg.build WHERE is_live)"
    with db.cursor() as cur:
        cur.execute(f"""SELECT scenario, count(*) FROM portal_agg.advice
                         WHERE build_id={build} GROUP BY 1 ORDER BY 2 DESC""")
        scenarios = [{"value": s, "count": n} for s, n in cur.fetchall()]
        cur.execute(f"""SELECT situation, count(*) FROM portal_agg.advice
                         WHERE build_id={build} AND situation <> ''
                      GROUP BY 1 ORDER BY 2 DESC LIMIT 40""")
        situations = [{"value": s, "count": n} for s, n in cur.fetchall()]
    return {"scenarios": scenarios, "situations": situations}


# ------------------------------------------------------------- dashboard
@app.get("/api/dashboard")
async def dashboard(cohort: str = "all", area: str | None = None,
                    acct=Depends(current_account)):
    """Everything the single-page dashboard needs, in one round trip.

    Suppression still applies per figure, and the cohort floor still suppresses
    the whole response — the layout changed, the disclosure rules did not.

    `area` is a comma-separated list of four-digit postcodes. It narrows every
    panel below to exactly the people living in those areas, which is what a
    housing association is actually asking when it looks at this page: not
    "what do residents of the Antwerp region think" but "what do the residents
    of the streets I own think". It composes with `cohort` rather than
    replacing it, and the narrowed cohort faces the same floor.
    """
    t0 = time.monotonic()
    build = "(SELECT id FROM portal_agg.build WHERE is_live)"
    areas = _areas(area)
    key = _scope_key(cohort, areas)
    with db.pool().connection() as conn, conn.cursor() as cur:
        filters, cohort_n = _scope(cur, cohort, areas)
        if not panels.cohort_is_publishable(cohort_n):
            _log_query(cur, acct, "dashboard", key, cohort_n, 0, 0, "cohort_suppressed", t0)
            return _suppressed_response("cohort_below_floor", cohort_n)

        where, params = panels.cohort_predicate(filters, areas)
        out: dict = {"cohort_suppressed": False, "cohort_n": cohort_n,
                     "cohort_key": cohort, "areas": areas,
                     "demonstration": not settings().PORTAL_DATA_RELEASE_APPROVED}

        # ---- KPI strip -------------------------------------------------
        cur.execute(f"""SELECT count(DISTINCT r.lang) FROM portal_agg.respondent_dim r
                         WHERE r.build_id={build} AND {where}""", params)
        langs = cur.fetchone()[0]
        # Was unfiltered, so a filtered cohort could read "11 residents" beside
        # "25 with conversations" — a figure larger than the population it
        # describes, which discredits every other number on the strip.
        cur.execute(f"""SELECT count(DISTINCT c.rid) FROM portal_agg.fact_concern c
                          JOIN portal_agg.respondent_dim r
                            ON r.build_id=c.build_id AND r.rid=c.rid
                         WHERE c.build_id={build} AND {where}""", params)
        with_text = cur.fetchone()[0]
        cur.execute(f"SELECT count(*) FROM portal_agg.advice WHERE build_id={build}")
        advice_n = cur.fetchone()[0]
        out["kpi"] = {"respondents": cohort_n, "languages": langs,
                      "with_conversations": with_text, "measures": advice_n}

        # ---- geography (the map) ---------------------------------------
        cur.execute(f"""SELECT r.region, count(*) FROM portal_agg.respondent_dim r
                         WHERE r.build_id={build} AND {where} AND r.region IS NOT NULL
                      GROUP BY r.region""", params)
        counts = dict(cur.fetchall())
        from maihome_etl.geo import region_label
        labels = {r: region_label(r) for r in list(counts) + ["OTHER"]}
        geo_fig = panels.geography_figure(counts, cohort_n, labels).__dict__
        cur.execute(f"""SELECT cohort_key, publishable FROM portal_agg.cohort_manifest
                         WHERE build_id={build} AND depth=1
                           AND cohort_key LIKE 'region=%%'""")
        can_select = {k.split("=", 1)[1]: p for k, p in cur.fetchall()}
        for cell in geo_fig["cells"]:
            # A region is selectable only if its own cohort clears the floor.
            # The displayed count is ROUNDED, so it can sit above the threshold
            # while the true cohort does not — exactly the NL-6 case.
            cell["selectable"] = bool(can_select.get(cell["key"], False))
        # The area layer: every postcode in the build, counted for THIS
        # selection. The region cells above are a partition of the cohort and
        # obey PRIV-10; these are points, and obey the ordinary cell rules.
        geo_fig["places"] = _places(cur, build, where, params, cohort_n)
        out["geography"] = geo_fig

        # ---- needs (q6 improvement focus) ------------------------------
        out["needs"] = _q_figure(cur, build, where, params, 6,
                                 "Top resident needs", "Belangrijkste behoeften")
        out["barriers"] = _q_figure(cur, build, where, params, 8,
                                    "What holds residents back", "Wat bewoners tegenhoudt")

        # ---- devices ---------------------------------------------------
        cur.execute(f"""SELECT d.device_code, count(DISTINCT x.rid)
                          FROM portal_agg.fact_device_challenge x
                          JOIN portal_agg.respondent_dim r
                            ON r.build_id=x.build_id AND r.rid=x.rid
                          JOIN portal_agg.dim_device d
                            ON d.build_id=x.build_id AND d.device_code=x.device_code
                         WHERE x.build_id={build} AND {where}
                      GROUP BY 1 ORDER BY 2 DESC""", params)
        rows = cur.fetchall()
        cur.execute(f"SELECT device_code, label_en, label_nl FROM portal_agg.dim_device "
                    f"WHERE build_id={build}")
        dl = {c: (en, nl) for c, en, nl in cur.fetchall()}
        cur.execute(f"""SELECT count(DISTINCT x.rid) FROM portal_agg.fact_device_challenge x
                          JOIN portal_agg.respondent_dim r
                            ON r.build_id=x.build_id AND r.rid=x.rid
                         WHERE x.build_id={build} AND {where}""", params)
        dev_n = cur.fetchone()[0]
        dev_fig = panels.question_figure(
            rows, dl, dev_n, 0, "Devices causing trouble",
            "Apparaten die problemen geven", False, line_cap=1.0).__dict__
        # An empty panel that says only "too few residents" teaches nothing.
        # Report the real shape of the signal: how many distinct systems were
        # raised, by how many people, and why none of them clears the floor.
        dev_fig["context"] = {
            "systems_mentioned": len(rows),
            "respondents": dev_n,
            "largest_group": max((int(n) for _c, n in rows), default=0),
        }
        out["devices"] = dev_fig

        # ---- topics ----------------------------------------------------
        cur.execute(f"""SELECT c.topic_code, count(DISTINCT c.rid)
                          FROM portal_agg.fact_concern c
                          JOIN portal_agg.respondent_dim r
                            ON r.build_id=c.build_id AND r.rid=c.rid
                         WHERE c.build_id={build} AND {where}
                      GROUP BY 1 ORDER BY 2 DESC""", params)
        rows = cur.fetchall()
        cur.execute(f"SELECT topic_code,label_en,label_nl FROM portal_agg.dim_topic "
                    f"WHERE build_id={build}")
        tl = {c: (en, nl) for c, en, nl in cur.fetchall()}
        cur.execute(f"""SELECT count(DISTINCT c.rid) FROM portal_agg.fact_concern c
                          JOIN portal_agg.respondent_dim r
                            ON r.build_id=c.build_id AND r.rid=c.rid
                         WHERE c.build_id={build} AND {where}""", params)
        topic_n = cur.fetchone()[0]
        # Fixed vocabulary, so the legibility cap must not withdraw it — same
        # reasoning as the cloud. Disclosure rules are untouched.
        out["topics"] = panels.question_figure(
            rows, tl, topic_n, 0, "Topic analysis", "Onderwerpanalyse", False,
            line_cap=1.0).__dict__

        # ---- stance (primary) + valence (LOW CONFIDENCE) ---------------
        cur.execute(f"""SELECT c.stance, count(DISTINCT c.rid)
                          FROM portal_agg.fact_concern c
                          JOIN portal_agg.respondent_dim r
                            ON r.build_id=c.build_id AND r.rid=c.rid
                         WHERE c.build_id={build} AND {where} GROUP BY 1""", params)
        stance_rows = dict(cur.fetchall())
        cur.execute(f"""SELECT v.valence, count(DISTINCT v.rid)
                          FROM portal_agg.fact_valence v
                          JOIN portal_agg.respondent_dim r
                            ON r.build_id=v.build_id AND r.rid=v.rid
                         WHERE v.build_id={build} AND {where} GROUP BY 1""", params)
        val_rows = dict(cur.fetchall())
        out["sentiment"] = {
            "stance": panels.question_figure(
                [(k, v) for k, v in stance_rows.items()],
                {"asserted_defect": ("Reported a problem", "Meldde een probleem"),
                 "info_request": ("Asked a question", "Stelde een vraag"),
                 "neutral": ("Mentioned it", "Noemde het")},
                topic_n, 0, "How residents talk about their homes",
                "Hoe bewoners over hun woning praten", False).__dict__,
            "valence": panels.question_figure(
                [(k, v) for k, v in val_rows.items()],
                {"positive": ("Positive", "Positief"),
                 "neutral": ("Neutral", "Neutraal"),
                 "negative": ("Negative", "Negatief")},
                topic_n, 0, "Overall tone", "Algemene toon", False).__dict__,
            "low_confidence": True,
            "caveat_en": ("Tone is estimated by a word list, not a trained model. "
                          "39% of these conversations are questions, and a question "
                          "about mould scores neutral while describing a real fault. "
                          "Read it as a hint, never as a measure — the breakdown above "
                          "is the reliable signal."),
            "caveat_nl": ("De toon is geschat met een woordenlijst, niet met een "
                          "getraind model. 39% van deze gesprekken zijn vragen, en een "
                          "vraag over schimmel scoort neutraal terwijl er een echt "
                          "gebrek wordt beschreven. Lees het als een hint, niet als een "
                          "meting — de verdeling hierboven is het betrouwbare signaal."),
        }

        # ---- trust & safety --------------------------------------------
        # The one panel that cannot follow the selection, and the only query
        # here that carries no cohort predicate. fact_safety is stored without a
        # rid deliberately — see etl/maihome_etl/build.py: "an association sees
        # that the guardrail fired, never who tripped it or what they wrote" —
        # so there is nothing for `where` to join to. Giving the fact a rid to
        # make it filterable is the wrong repair: under the research profile,
        # with no floor, selecting a one-resident area would then attribute a
        # content flag to an identifiable household, which is precisely the
        # linkage that comment exists to forbid.
        #
        # So the count stays build-wide and declares its own scope instead.
        # Unlabelled it is read as the selection's figure: at area 2200 the card
        # said "5 blocked attempts" beside a KPI reading "5 residents", and
        # every sibling panel HAD narrowed, so there was nothing to suggest this
        # one had not. `filters` is empty only for the unnarrowed cohort, so the
        # flag is true exactly when the reader is looking at a subset.
        cur.execute(f"""SELECT event_type, severity, n, enforced
                          FROM portal_agg.fact_safety
                         WHERE build_id={build} ORDER BY enforced DESC, n DESC""")
        events = [{"type": t, "severity": s, "n": n, "enforced": e}
                  for t, s, n, e in cur.fetchall()]
        # Two totals, never one. `blocked` is what a control actually stopped;
        # `detected` was found afterwards by scanning text that had already gone
        # through, and nothing refused it. Summing them produced "5 blocked
        # attempts / all refused" when only 3 were blocked and 2 were merely
        # noticed — a claim that the channel is covered when part of it is not
        # monitored at all. The card renders them as separate lines.
        out["safety"] = {
            "events": events,
            "blocked": sum(e["n"] for e in events if e["enforced"]),
            "detected": sum(e["n"] for e in events if not e["enforced"]),
            "total": sum(e["n"] for e in events),
            "scope": "build",
            "narrower_selection": bool(filters) or bool(areas)}

        # One walk, three numbers, and the KPI strip and the audit row read the
        # same ones. The previous count looked only at the top level of `out`,
        # so it missed both sentiment figures and the whole places layer, and
        # the suppressed count beside it was the literal 0 — which is what let
        # the strip print an unmeasured "0 data leaks" with nothing behind it.
        n_pub, n_supp, n_figs = _cell_census(out)
        out["kpi"].update(cells_published=n_pub, cells_withheld=n_supp,
                          figures_withheld=n_figs, min_cell_n=K_CELL)
        _log_query(cur, acct, "dashboard", key, cohort_n, n_pub + n_supp, n_supp,
                   "served", t0)
    return out


def _q_figure(cur, build, where, params, q_num, title_en, title_nl):
    cur.execute(f"""SELECT q_num,text_en,text_nl,touches_health FROM portal_agg.dim_question
                     WHERE build_id={build} AND q_num=%s""", (q_num,))
    qm = cur.fetchone()
    cur.execute(f"""SELECT f.opt_idx, count(DISTINCT f.rid) FROM portal_agg.fact_answer f
                      JOIN portal_agg.respondent_dim r
                        ON r.build_id=f.build_id AND r.rid=f.rid
                     WHERE f.build_id={build} AND f.q_num=%(qn)s AND {where}
                  GROUP BY 1 ORDER BY 2 DESC""", {**params, "qn": q_num})
    rows = cur.fetchall()
    cur.execute(f"""SELECT opt_idx,label_en,label_nl FROM portal_agg.dim_option
                     WHERE build_id={build} AND q_num=%s""", (q_num,))
    labels = {str(i): (en, nl) for i, en, nl in cur.fetchall()}
    cur.execute(f"""SELECT count(DISTINCT f.rid) FROM portal_agg.fact_answer f
                      JOIN portal_agg.respondent_dim r
                        ON r.build_id=f.build_id AND r.rid=f.rid
                     WHERE f.build_id={build} AND f.q_num=%(qn)s AND {where}""",
                {**params, "qn": q_num})
    denom = cur.fetchone()[0]
    return panels.question_figure(rows, labels, denom, q_num, title_en, title_nl,
                                  bool(qm and qm[3]),
                                  drop_non_substantive=True).__dict__


# Each row pairs a STATED desire (q6) with a REVEALED state of the home
# (q10/q12/q13). The gap between them is what an asset owner can act on;
# agreement means the stock already matches the aspiration.
#
# The `*_option_en` fields render nothing. They are the option labels each row
# MEANS, written out so tests/api/test_stated_vs_revealed.py can check the
# indices against dim_option. Two rows shipped pointing at the neighbouring
# option — q12 opt 3 ("Other mechanical ventilation", n=10) was published under
# the heading "Homes with no mechanical ventilation" (opt 4, n=5), and q13 opt 0
# ("Dynamic electricity contract", n=5) under "Homes already with solar" (opt 1,
# n=20). Nothing could catch that: an opt_idx is valid whatever it points at,
# and the headings beside it are hand-written prose that no query can confirm.
# Naming the expected option turns a silent mislabel into a failing test, and
# does the same for a future reorder of the questionnaire.
STATED_VS_REVEALED_PAIRS = [
    {"key": "insulation", "stated": (6, 9), "revealed": (10, [0]),
     "label_en": "Insulation and glazing", "label_nl": "Isolatie en beglazing",
     "revealed_en": "Homes with single glazing",
     "revealed_nl": "Woningen met enkel glas",
     "stated_option_en": "Inefficient heating/cooling or insulation.",
     "revealed_option_en": ["Single-glazed windows"]},
    {"key": "air", "stated": (6, 1), "revealed": (12, [4]),
     "label_en": "Indoor air quality", "label_nl": "Binnenluchtkwaliteit",
     "revealed_en": "Homes with no mechanical ventilation",
     "revealed_nl": "Woningen zonder mechanische ventilatie",
     "stated_option_en": "Indoor air quality could be better.",
     "revealed_option_en": ["No mechanical ventilation — windows only."]},
    {"key": "renewable", "stated": (6, 7), "revealed": (13, [1]),
     "label_en": "Switch to renewable energy",
     "label_nl": "Overstap naar hernieuwbare energie",
     "revealed_en": "Homes already with solar",
     "revealed_nl": "Woningen die al zonnepanelen hebben",
     "stated_option_en": "Switch to renewable energy (e.g. solar).",
     "revealed_option_en": ["Solar panels on the building (PV)."]},
]


# ------------------------------------------- stated vs revealed / needs+action
@app.get("/api/insights")
async def insights(cohort: str = "all", area: str | None = None,
                   acct=Depends(current_account)):
    """The analytical sections from the original dashboard design.

    Three things the panel grid does not carry:
      * needs with an ACTION attached — the "so what" layer, sourced from the
        curated advice library so a housing association gets a next step rather
        than only a number;
      * STATED vs REVEALED — what residents say they want set against what
        their homes actually have. The gap is the investment case.
      * an engagement funnel over the questionnaire.

    Everything here is aggregate and passes through the same suppression.
    """
    t0 = time.monotonic()
    build = "(SELECT id FROM portal_agg.build WHERE is_live)"
    areas = _areas(area)
    key = _scope_key(cohort, areas)
    with db.pool().connection() as conn, conn.cursor() as cur:
        filters, cohort_n = _scope(cur, cohort, areas)
        if not panels.cohort_is_publishable(cohort_n):
            _log_query(cur, acct, "insights", key, cohort_n, 0, 0, "cohort_suppressed", t0)
            return _suppressed_response("cohort_below_floor", cohort_n)
        where, params = panels.cohort_predicate(filters, areas)

        # ---- needs + action ------------------------------------------------
        # q6 states a desired improvement. The measure beside it is reference
        # content chosen at BUILD time, never generated from what a respondent
        # wrote and never chosen here.
        #
        # What used to be here was a hand-written need -> scenario table plus
        # `ORDER BY advice_id LIMIT 1 OFFSET idx % 5`. Both halves were
        # arbitrary, and the table was the worse half: it is why "Inefficient
        # heating/cooling or insulation" was illustrated with advice about
        # leaving a bathroom tap running, and it had no entry at all for
        # "Too noisy", so that card carried nothing.
        #
        # The ETL now ranks the whole library against each need label by cosine
        # similarity and writes the result to portal_agg.advice_match — see
        # etl/maihome_etl/nlp/embed.py for what is embedded, why the hand
        # mapping was dropped rather than kept as a prefilter, and the
        # measurements behind both. A need whose best match falls below the
        # relevance floor gets NO row, and therefore no example: silence beats
        # an unrelated measure under a resident's stated problem.
        #
        # The card's second affordance — the link to every measure in a
        # scenario — is a second build-time decision, voted over the ranking
        # and stored in portal_agg.advice_need_link. It is read below and is
        # deliberately NOT derived from the example.
        #
        # A row this endpoint would call infeasible is not eligible to be the
        # example. /api/measures below prints feasibility and usefulness for
        # every row, so the card and the page it links to are showing the same
        # measure to the same reader a click apart — and build 31 illustrated
        # "Smart energy management" with a row that page scored 2/10 and 3/10.
        # embed.MIN_FEASIBILITY masks that out at build time. It is a mask and
        # not a rank key: among the rows that clear it the order is cosine and
        # nothing else, and the browsable list below is untouched.
        #
        # It stays labelled an EXAMPLE. Better matching narrows the failure
        # mode; it does not turn a model-written suggestion into a
        # recommendation for a particular home.
        needs = _q_figure(cur, build, where, params, NEEDS_Q_NUM,
                          "What residents say they need",
                          "Wat bewoners zeggen nodig te hebben")
        for cell in needs["cells"]:
            if not cell["n"] or not cell["key"].isdigit():
                continue
            cur.execute(f"""SELECT a.text_en, a.scenario, m.score, l.scenario
                              FROM portal_agg.advice_match m
                              JOIN portal_agg.advice a
                                ON a.build_id = m.build_id
                               AND a.advice_id = m.advice_id
                         LEFT JOIN portal_agg.advice_need_link l
                                ON l.build_id = m.build_id AND l.q_num = m.q_num
                               AND l.opt_idx = m.opt_idx
                             WHERE m.build_id={build} AND m.q_num=%s
                               AND m.opt_idx=%s AND m.match_rank=1""",
                        (NEEDS_Q_NUM, int(cell["key"])))
            r = cur.fetchone()
            if not r:
                continue
            text, scen, score, link = r
            # The link is its own build-time decision (portal_agg.advice_need_
            # link), not the scenario the chosen measure happens to sit in. One
            # row's filing is not evidence about a set: the closest row to
            # "Too noisy" is filed under Air Quality Concerns, so inheriting its
            # scenario sent the noise card to 30 rows of air-quality advice with
            # Comfort and Noise unreachable, and sent "use less water" to 360
            # rows of lighting advice instead of the 200-row Water Use set.
            #
            # LEFT JOIN and this fallback keep a build made before that table
            # existed renderable — with the old behaviour, which is what such a
            # build recorded. It is not a repair; the fix is to rebuild.
            link = link or scen
            cur.execute(f"""SELECT count(*) FROM portal_agg.advice
                             WHERE build_id={build} AND scenario=%s""", (link,))
            cell["action_en"] = text
            cell["action_scenario"] = link
            cell["action_count"] = cur.fetchone()[0]
            cell["action_is_example"] = True
            # Both on the wire so the match can be judged from outside the
            # database, and so the two decisions can be seen to differ. Neither
            # is rendered: a cosine on a need card invites a reader to treat
            # 0.68 as a confidence, which it is not.
            cell["action_score"] = float(score)
            cell["action_example_scenario"] = scen
        out = {"cohort_suppressed": False, "cohort_n": cohort_n, "areas": areas,
               "needs": needs}

        # ---- stated vs revealed --------------------------------------------
        sr = []
        for p in STATED_VS_REVEALED_PAIRS:
            sq, so = p["stated"]
            cur.execute(f"""SELECT count(DISTINCT f.rid) FROM portal_agg.fact_answer f
                              JOIN portal_agg.respondent_dim r
                                ON r.build_id=f.build_id AND r.rid=f.rid
                             WHERE f.build_id={build} AND f.q_num=%(q)s
                               AND f.opt_idx=%(o)s AND {where}""",
                        {**params, "q": sq, "o": so})
            stated_n = cur.fetchone()[0]
            rq, ro = p["revealed"]
            cur.execute(f"""SELECT count(DISTINCT f.rid) FROM portal_agg.fact_answer f
                              JOIN portal_agg.respondent_dim r
                                ON r.build_id=f.build_id AND r.rid=f.rid
                             WHERE f.build_id={build} AND f.q_num=%(q)s
                               AND f.opt_idx = ANY(%(o)s) AND {where}""",
                        {**params, "q": rq, "o": ro})
            revealed_n = cur.fetchone()[0]
            fig = panels.question_figure(
                [("stated", stated_n), ("revealed", revealed_n)],
                {"stated": (p["label_en"], p["label_nl"]),
                 "revealed": (p["revealed_en"], p["revealed_nl"])},
                cohort_n, 0, p["label_en"], p["label_nl"], False).__dict__
            sr.append({**fig, "key": p["key"]})   # our key, not question_figure's q0
        out["stated_vs_revealed"] = sr

        # ---- engagement funnel ---------------------------------------------
        # How far respondents got through the questionnaire. Counts only.
        funnel = []
        for q_num in range(3, 18):
            cur.execute(f"""SELECT count(DISTINCT f.rid) FROM portal_agg.fact_answer f
                              JOIN portal_agg.respondent_dim r
                                ON r.build_id=f.build_id AND r.rid=f.rid
                             WHERE f.build_id={build} AND f.q_num=%(q)s AND {where}""",
                        {**params, "q": q_num})
            funnel.append((f"q{q_num}", cur.fetchone()[0]))
        fig = panels.question_figure(
            funnel, {k: (k.upper(), k.upper()) for k, _ in funnel},
            cohort_n, 0, "Questionnaire completion", "Voltooiing vragenlijst", False).__dict__
        out["funnel"] = fig

        _log_query(cur, acct, "insights", key, cohort_n, 0, 0, "served", t0)
    return out


@app.get("/api/filters")
async def filter_options(acct=Depends(current_account)):
    """The dimensions and values a segment bar may offer.

    Derived from the cohort manifest, so the bar can only ever compose a
    selection that already exists as a pre-cleared cohort. Health is absent by
    construction — it is not a filter dimension (PRIV-11).

    `areas` is the exception and is NOT manifest-derived: postcode areas are
    selected freely, so what this returns is the vocabulary the map already
    draws, with counts suppressed exactly as the map's are. An association
    picking the areas it owns needs to see the list of areas that exist; it does
    not need to see how many people are in each before it asks.
    """
    build = "(SELECT id FROM portal_agg.build WHERE is_live)"
    with db.cursor() as cur:
        cur.execute("""SELECT filters, cohort_n, publishable, cohort_key
                         FROM portal_agg.cohort_manifest
                        WHERE build_id=(SELECT id FROM portal_agg.build WHERE is_live)""")
        rows = cur.fetchall()
        cur.execute(f"SELECT count(*) FROM portal_agg.respondent_dim r "
                    f"WHERE r.build_id={build}")
        total = cur.fetchone()[0]
        areas = _places(cur, build, "TRUE", {}, total)
    dims: dict[str, dict[str, dict]] = {}
    for filters, n, publishable, key in rows:
        f = filters if isinstance(filters, dict) else json.loads(filters)
        if len(f) != 1:
            continue
        (dim, val), = f.items()
        dims.setdefault(dim, {})[val] = {"n": n, "publishable": publishable,
                                         "cohort_key": key}
    return {"dimensions": dims, "max_depth": MAX_FILTER_DEPTH, "areas": areas,
            "max_areas": panels.MAX_AREAS}


# --------------------------------------------------- persona display names
#
# A persona is a filter dimension and one of its values, both stored as slugs:
# `home_type` / `home_5`, `hh_size_band` / `3-4`, `tenure` /
# `utilities_included`. The Groups cards used to render those raw, so a card
# read "home type: home_5" — which is not English, not Dutch, and not a fact a
# housing association can act on. The dimension is a closed set of five and the
# values are closed per dimension, so both are resolved here, in both
# languages, and travel on the wire beside the slug the rest of the product
# keys on.
#
# home_type is the one value NOT hard-coded: it is question 4's options, which
# already sit in dim_option in both languages and are frozen per build. Reading
# them keeps the card and the Homes panel saying the same word.
_DIM_NAMES = {
    "country": ("Country", "Land"),
    "region": ("Area", "Gebied"),
    "hh_size_band": ("Household size", "Huishoudgrootte"),
    "home_type": ("Home type", "Woningtype"),
    "tenure": ("Utilities", "Nutsvoorzieningen"),
}

_DIM_VALUES = {
    "country": {
        "NL": ("Netherlands", "Nederland"),
        "BE": ("Belgium", "België"),
    },
    "hh_size_band": {
        "1": ("1 person", "1 persoon"),
        "2": ("2 people", "2 personen"),
        "3-4": ("3-4 people", "3-4 personen"),
        "5+": ("5 or more people", "5 of meer personen"),
    },
    "tenure": {
        "utilities_included": ("Included in the rent", "Inbegrepen in de huur"),
        "utilities_separate": ("Paid separately", "Apart betaald"),
    },
}

_HOME_TYPE_Q = 4


def _persona_labels(cur, build: str, dim: str, val: str) -> dict:
    """(dimension, value) rendered in both languages, slug preserved."""
    dim_en, dim_nl = _DIM_NAMES.get(dim, (dim.replace("_", " "),
                                          dim.replace("_", " ")))

    if dim == "region":
        from maihome_etl.geo import region_label
        val_en, val_nl = region_label(val)
    elif dim == "home_type" and val.startswith("home_") and val[5:].isdigit():
        cur.execute(f"""SELECT label_en, label_nl FROM portal_agg.dim_option
                         WHERE build_id={build} AND q_num=%s AND opt_idx=%s""",
                    (_HOME_TYPE_Q, int(val[5:])))
        row = cur.fetchone()
        # A build without the option row must still name the group; falling
        # through to the slug is ugly but it is never blank.
        val_en, val_nl = (row[0], row[1]) if row else (val, val)
    else:
        val_en, val_nl = _DIM_VALUES.get(dim, {}).get(val, (val, val))

    return {"dimension_en": dim_en, "dimension_nl": dim_nl,
            "value_en": val_en, "value_nl": val_nl}


# ------------------------------------------ cloud / timeline / personas
@app.get("/api/voice")
async def voice(cohort: str = "all", area: str | None = None,
                acct=Depends(current_account)):
    """Word cloud, timeline and personas — the remaining sections of the
    original dashboard, rebuilt so each survives the disclosure rules.

    WORD CLOUD. The words are the FROZEN taxonomy labels, hand-written and
    hand-translated, never respondent vocabulary — a cloud built from what
    people actually typed would put their language on screen. The full
    vocabulary is always emitted so the SET of words never depends on who is in
    the cohort; that was the zero-omission oracle, and a cloud is exactly the
    shape that would reintroduce it.

    TIMELINE. Bucketed by MONTH, never finer: a join date is a quasi-identifier
    an association could correlate against its own tenancy records. Every month
    in the range is emitted, so a withheld month is indistinguishable from an
    empty one.

    PERSONAS. NOT clusters. Clustering the answer vectors was measured and is
    hopeless here — 31 classes over 40 people, 25 of them singletons, so a
    "cluster" would be an individual wearing a label. Personas are instead the
    single-dimension cohorts that already clear COHORT_FLOOR, described by the
    answers on which they differ most from everyone else. Every such answer must
    itself clear k, so a persona can never be narrowed to a person.
    """
    t0 = time.monotonic()
    build = "(SELECT id FROM portal_agg.build WHERE is_live)"
    areas = _areas(area)
    key = _scope_key(cohort, areas)
    with db.pool().connection() as conn, conn.cursor() as cur:
        filters, cohort_n = _scope(cur, cohort, areas)
        if not panels.cohort_is_publishable(cohort_n):
            _log_query(cur, acct, "voice", key, cohort_n, 0, 0, "cohort_suppressed", t0)
            return _suppressed_response("cohort_below_floor", cohort_n)
        where, params = panels.cohort_predicate(filters, areas)
        out: dict = {"cohort_suppressed": False, "cohort_n": cohort_n, "areas": areas}

        # ---- word cloud, full frozen vocabulary --------------------------
        cur.execute(f"""SELECT t.topic_code, t.label_en, t.label_nl,
                               count(DISTINCT c.rid)
                          FROM portal_agg.dim_topic t
                     LEFT JOIN portal_agg.fact_concern c
                            ON c.build_id=t.build_id AND c.topic_code=t.topic_code
                           AND c.rid IN (SELECT r.rid FROM portal_agg.respondent_dim r
                                          WHERE r.build_id={build} AND {where})
                         WHERE t.build_id={build}
                      GROUP BY 1,2,3 ORDER BY 4 DESC""", params)
        rows = cur.fetchall()
        labels = {c: (en, nl) for c, en, nl, _ in rows}
        cur.execute(f"""SELECT count(DISTINCT c.rid) FROM portal_agg.fact_concern c
                          JOIN portal_agg.respondent_dim r
                            ON r.build_id=c.build_id AND r.rid=c.rid
                         WHERE c.build_id={build} AND {where}""", params)
        voice_n = cur.fetchone()[0]
        # line_cap=1.0: the whole vocabulary is shown by design, so the
        # legibility cap must not withdraw it. Disclosure rules are unchanged.
        out["cloud"] = panels.question_figure(
            [(c, n) for c, _en, _nl, n in rows], labels, voice_n, 0,
            "What residents talk about", "Waar bewoners over praten", False,
            line_cap=1.0).__dict__

        # ---- timeline ----------------------------------------------------
        # A CUMULATIVE curve at daily resolution, not a per-day count.
        #
        # Per-day counts are not publishable here and no amount of suppression
        # fixes them: sign-ups land on 5 days across a 42-day window
        # (13, 1, 18, 6, 2 people). Two of those five cells sit under K_CELL, and
        # withholding them is worse than useless because the 37 remaining days
        # would publish an exact zero, which brackets every respondent's join
        # window to a handful of days. That is the zero-omission oracle.
        #
        # The running total has neither problem. It is monotone and every point
        # is >= K_CELL once the cohort clears its floor.
        #
        # It does NOT follow that a single-person day is unrepresentable. This
        # comment used to say rounding made it so — "13 and 14 both round to 15"
        # — which is the exact mistake panels.cumulative_series documents as a
        # bug caught by test_a_single_person_day_is_not_representable. What hides
        # such a day is the gate on the INCREMENT, and at K_CELL=1 that gate does
        # nothing: this profile publishes 13, 14, 32, 38, 40 and the person who
        # joined on 25 April is a visible step. That is the controller's choice,
        # not an oversight — but rounding_base travels with the payload so the UI
        # describes the series it was actually sent rather than this one.
        cur.execute(f"""SELECT r.joined_date, count(*) FROM portal_agg.respondent_dim r
                         WHERE r.build_id={build} AND {where}
                           AND r.joined_date IS NOT NULL
                      GROUP BY 1 ORDER BY 1""", params)
        by_day = cur.fetchall()
        if by_day:
            lo, hi = by_day[0][0], by_day[-1][0]
            points = panels.cumulative_series(by_day)
            out["timeline"] = {
                "kind": "cumulative",
                "points": points,
                "total": points[-1]["n"],
                "rounding_base": ROUNDING_BASE,
                "first": lo.isoformat(),
                "last": hi.isoformat(),
                "title_en": "How the study filled up",
                "title_nl": "Hoe het onderzoek zich vulde",
            }
        else:
            out["timeline"] = None

        # ---- personas ----------------------------------------------------
        personas = []
        cur.execute("""SELECT cohort_key, filters, cohort_n FROM portal_agg.cohort_manifest
                        WHERE build_id=(SELECT id FROM portal_agg.build WHERE is_live)
                          AND depth = 1 AND publishable
                     ORDER BY cohort_n DESC""")
        for pkey, f, n in cur.fetchall():
            fl = f if isinstance(f, dict) else json.loads(f)
            (dim, val), = fl.items()
            # Two predicates in one statement, so they must not share
            # bound-parameter names: `p*` is this persona, `b*` is the
            # page selection the baseline is measured over.
            pwhere, pparams = panels.cohort_predicate(fl, areas, prefix="p")
            basewhere, baseparams = panels.cohort_predicate(
                filters, areas, prefix="b")
            if areas:
                # The manifest's cohort_n counts the whole region; inside an
                # area selection this persona is only the members who live
                # there. Recount, and drop the persona if what is left cannot
                # clear the floor — a persona is a description of a group, and
                # below the floor there is no group left to describe.
                cur.execute(f"""SELECT count(*) FROM portal_agg.respondent_dim r
                                 WHERE r.build_id={build} AND {pwhere}""", pparams)
                n = cur.fetchone()[0]
                if not panels.cohort_is_publishable(n):
                    continue
            # The answers on which this group most differs from everyone else.
            cur.execute(f"""
                WITH grp AS (
                  SELECT f.q_num, f.opt_idx, count(DISTINCT f.rid)::float / %(gn)s AS p
                    FROM portal_agg.fact_answer f
                    JOIN portal_agg.respondent_dim r
                      ON r.build_id=f.build_id AND r.rid=f.rid
                   WHERE f.build_id={build} AND {pwhere}
                GROUP BY 1,2),
                     -- The baseline MUST be counted over the same population it
                     -- is divided by. It used to count every respondent in the
                     -- build while dividing by the SELECTED cohort_n, so on a
                     -- filtered view `a.p` was inflated by the ratio between
                     -- them — at area=2200 (5 of 40 people) by up to eight
                     -- times. `g.p > a.p` then held almost nowhere and the
                     -- personas silently emptied, which reads as "this
                     -- selection has no groups" rather than as a bug. Where it
                     -- did survive, the published proportion could exceed 1.
                     --
                     -- Scoped to the page's selection rather than the whole
                     -- build because that is the comparison the rest of the
                     -- page makes: within the areas you chose, this group
                     -- differs from the others in them.
                     allr AS (
                  SELECT f.q_num, f.opt_idx, count(DISTINCT f.rid)::float / %(an)s AS p,
                         count(DISTINCT f.rid) AS n
                    FROM portal_agg.fact_answer f
                    JOIN portal_agg.respondent_dim r
                      ON r.build_id=f.build_id AND r.rid=f.rid
                   WHERE f.build_id={build} AND {basewhere}
                GROUP BY 1,2)
                SELECT g.q_num, g.opt_idx, round((g.p - a.p)::numeric, 3) AS lift, a.n
                  FROM grp g JOIN allr a ON a.q_num=g.q_num AND a.opt_idx=g.opt_idx
                 WHERE g.p > a.p
              ORDER BY lift DESC LIMIT 6""",
                {**pparams, **baseparams,
                 "gn": float(n), "an": float(cohort_n)})
            # A persona defined BY a dimension must not list that dimension as
            # a distinguishing trait: "3-4 person households are distinguished
            # by having 4 people" is a tautology dressed as a finding.
            DEFINING_Q = {"hh_size_band": 3, "home_type": 4, "tenure": 11}
            skip_q = DEFINING_Q.get(dim)
            traits = []
            for q_num, opt_idx, lift, base_n in cur.fetchall():
                if q_num == skip_q:
                    continue
                # Every trait must itself clear k, or the persona description
                # becomes a route to a small group.
                if base_n is None or base_n < K_CELL:
                    continue
                cur.execute(f"""SELECT label_en, label_nl FROM portal_agg.dim_option
                                 WHERE build_id={build} AND q_num=%s AND opt_idx=%s""",
                            (q_num, opt_idx))
                lab = cur.fetchone()
                if lab and panels.is_substantive(lab[0]):
                    traits.append({"q_num": q_num, "label_en": lab[0],
                                   "label_nl": lab[1], "lift": float(lift)})
                if len(traits) >= 3:
                    break
            # round_count, not hand-rolled nearest-multiple arithmetic: the
            # latter sends 1 and 2 to 0 and publishes a real group as nobody,
            # which is precisely what round_count exists to prevent. It also
            # follows the profile — under `research` the base is 1 and the
            # persona size is the true one, matching the manifest and the map.
            personas.append({"key": pkey, "dimension": dim, "value": val,
                             **_persona_labels(cur, build, dim, val),
                             "n": round_count(n), "traits": traits})
        out["personas"] = personas

        _log_query(cur, acct, "voice", key, cohort_n, 0, 0, "served", t0)
    return out
