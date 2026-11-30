"""Configuration with fail-fast validation (spec §6.11).

A misconfigured privacy control must prevent boot, not degrade silently.
"""
from __future__ import annotations
import base64
from functools import lru_cache
from pathlib import Path
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env.portal", extra="ignore")

    PORTAL_DB_HOST: str = "127.0.0.1"
    PORTAL_DB_PORT: int = 55432
    PORTAL_DB_NAME: str = "maihome_portal"
    PORTAL_API_PASS: str
    INVITE_PEPPER: str
    PORTAL_DATA_MODE: str = "synthetic"
    # Demonstration gate (PRIV-23). Until a named human approves a real-data
    # release, every route carries a non-dismissible banner.
    PORTAL_DATA_RELEASE_APPROVED: bool = False
    # Minimum password length. Default 12 (NIST SP 800-63B floor for a
    # memorised secret with no other factor). Lowering it is only defensible
    # where the service is not reachable from a network: this deployment binds
    # the API and the web server to 127.0.0.1 and is fronted by no proxy, so
    # the only path to the login form is a desktop session on the VM, which is
    # already behind SURF OAuth. An association-facing deployment must leave
    # this at the default.
    PORTAL_PASSWORD_MIN_LENGTH: int = 12
    SESSION_HOURS: int = 12
    IDLE_MINUTES: int = 60

    # --- Outbound email (self-service password reset) ----------------------
    # The portal now sends reset mail DIRECTLY over Gmail SMTP (implicit TLS on
    # 465). It no longer POSTs to the n8n "MAI-Home Portal Mailer" webhook — that
    # route fronted SendGrid, which is out of credits (401 "Maximum credits
    # exceeded") and has never delivered. Empty SMTP_HOST disables sending —
    # forgot-password still returns its generic 200, it just cannot mail.
    SMTP_HOST: str = ""
    SMTP_PORT: int = 465
    SMTP_USER: str = ""
    # Gmail App Password (16 chars, spaces removed). Kept out of any tracked file.
    SMTP_PASSWORD: str = ""
    # Gmail only lets you send AS yourself, so this must equal SMTP_USER.
    SMTP_FROM_EMAIL: str = ""
    SMTP_FROM_NAME: str = "MAI-Home Portal"
    # Reply-To steers human replies at the study contact, not the sending mailbox.
    SMTP_REPLY_TO: str = ""
    # Test-recipient suppression. Comma-separated local-part prefixes; when a
    # recipient's local part (before the @) starts with any of these, mailer.send
    # LOGS and returns success WITHOUT opening an SMTP connection — so the live
    # test suite (whose forgot-password tests fire at throwaway ssrt-/nobody-/…
    # boxes) never emits real mail that would bounce back to the sending mailbox.
    # Real recipients (no matching prefix) always send. Empty disables suppression.
    MAIL_SUPPRESS_PREFIXES: str = "ssrt-,nobody-,hardening-,critic-,probe-,test-"
    # Public origin the reset link points at: ${PORTAL_PUBLIC_URL}/reset-password
    # ?token=... The frontend serves the reset form there.
    PORTAL_PUBLIC_URL: str = "https://maihometools.com"

    # --- Login hardening ---------------------------------------------------
    # Session-cookie Secure flag. DEFAULT TRUE, so a TLS deployment is secure
    # without anyone remembering to set a flag. The localhost dev server is
    # reached over plain http through the Vite proxy, where a browser drops a
    # Secure cookie, so .env.portal sets this to false for local dev only.
    COOKIE_SECURE: bool = True
    # Per-IP brute-force lockout (spec §6.6). After LOGIN_LOCKOUT_MAX_FAILURES
    # failed logins from one IP within LOGIN_LOCKOUT_WINDOW_MINUTES the endpoint
    # returns 429 BEFORE running Argon2. Keyed on IP, never on email, so a
    # lockout cannot reveal whether an account exists.
    LOGIN_LOCKOUT_MAX_FAILURES: int = 10
    LOGIN_LOCKOUT_WINDOW_MINUTES: int = 15
    # Trust reverse-proxy client-IP headers (CF-Connecting-IP / X-Forwarded-For).
    # DEFAULT FALSE: those headers are client-supplied and spoofable, so trusting
    # them on a public socket would let an attacker evade the per-IP lockout and
    # poison other IPs' counters. Enable ONLY behind a proxy that OVERWRITES them
    # (Cloudflare sets CF-Connecting-IP; nginx must use
    # `proxy_set_header X-Forwarded-For $remote_addr`).
    TRUST_PROXY_HEADERS: bool = False

    @field_validator("INVITE_PEPPER")
    @classmethod
    def _pepper_is_real(cls, v: str) -> str:
        if not v or len(base64.b64decode(v)) < 16:
            raise ValueError("INVITE_PEPPER must be >= 16 bytes of base64")
        return v

    @property
    def pepper(self) -> bytes:
        return base64.b64decode(self.INVITE_PEPPER)

    @property
    def mail_suppress_prefixes(self) -> tuple[str, ...]:
        """Parsed, normalised local-part prefixes whose mail is suppressed."""
        return tuple(p.strip().lower()
                     for p in self.MAIL_SUPPRESS_PREFIXES.split(",") if p.strip())

    @property
    def dsn(self) -> dict:
        return dict(host=self.PORTAL_DB_HOST, port=self.PORTAL_DB_PORT,
                    dbname=self.PORTAL_DB_NAME, user="portal_api",
                    password=self.PORTAL_API_PASS)


@lru_cache(maxsize=1)
def settings() -> Settings:
    return Settings()
