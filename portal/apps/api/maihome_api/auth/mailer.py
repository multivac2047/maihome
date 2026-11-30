"""Outbound email via Gmail SMTP (implicit TLS on port 465).

The portal used to POST a {to,subject,html,text} envelope to an n8n webhook that
fronted SendGrid. SendGrid is dead — every send returned 401 "Maximum credits
exceeded" and never delivered a message. The portal now talks SMTP directly:
``smtplib.SMTP_SSL(smtp.gmail.com, 465)`` + ``login`` + ``send_message`` with an
``email.message.EmailMessage`` carrying a plain-text body and an HTML alternative.

The blocking send runs in a worker thread (``asyncio.to_thread``) so the async
endpoints never block on the socket.

FAIL-GRACEFUL is the contract, not a nicety. forgot-password's anti-enumeration
guarantee is that its response is identical whether or not an email was sent, so
a mailer outage MUST NOT change what the caller sees. `send()` therefore never
raises: it logs and returns False. Callers must not branch on the result in any
way a client can observe (the endpoint returns its generic 200 regardless).

Nothing here logs the SMTP password or the message body — only the recipient,
subject and the server's acceptance/refusal are recorded.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from maihome_api.config import settings

_log = logging.getLogger("uvicorn.error")

# Gmail can be slow to greet/auth; keep it bounded so a hung server can never
# wedge a worker thread. The send already runs off the event loop.
_TIMEOUT = 20.0


def _build_message(from_addr: str, from_name: str, reply_to: str,
                   to: str, subject: str, html: str, text: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, from_addr)) if from_name else from_addr
    msg["To"] = to
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    # Plain text is the fallback; the HTML alternative is preferred by clients
    # that render it. set_content then add_alternative gives a multipart/alternative.
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return msg


def _send_blocking(host: str, port: int, user: str, password: str,
                   msg: EmailMessage) -> None:
    """Open an implicit-TLS SMTP session, authenticate and hand off the message.
    Raises on any SMTP/socket error — the async wrapper turns that into a False
    return so the caller never sees an exception."""
    # Port 465: implicit TLS (Gmail). Other ports (587, smtp.tue.nl): STARTTLS (TU/e KI 5227).
    if port == 465:
        smtp = smtplib.SMTP_SSL(host, port, timeout=_TIMEOUT)
    else:
        smtp = smtplib.SMTP(host, port, timeout=_TIMEOUT)
        smtp.starttls(context=ssl.create_default_context())
    with smtp:
        smtp.login(user, password)
        # send_message raises smtplib.SMTPException on a per-recipient refusal or
        # a non-2xx reply, so a clean return here means the server accepted it.
        smtp.send_message(msg)


async def send(to: str, subject: str, html: str, text: str) -> bool:
    """Send one message over Gmail SMTP. Returns True iff the server ACCEPTED it
    (a clean send_message — smtplib raises on refusal). Never raises — a failure
    is logged and swallowed so the forgot-password response is unchanged."""
    s = settings()

    # Suppress mail to throwaway test recipients BEFORE any network call, so the
    # live test suite (forgot-password at ssrt-/nobody-/… boxes) never emits real
    # mail that would bounce. Report success so anti-enumeration timing/behaviour
    # is unchanged. Real recipients (no matching prefix) fall through and send.
    local = to.split("@", 1)[0].strip().lower()
    if any(local.startswith(p) for p in s.mail_suppress_prefixes):
        _log.info("mailer: suppressed test recipient %s (no SMTP send)", to)
        return True

    host = s.SMTP_HOST
    if not host:
        _log.error("mailer: SMTP_HOST is unset; cannot email %s", to)
        return False

    from_addr = s.SMTP_FROM_EMAIL or s.SMTP_USER
    msg = _build_message(from_addr, s.SMTP_FROM_NAME, s.SMTP_REPLY_TO,
                         to, subject, html, text)
    try:
        await asyncio.to_thread(
            _send_blocking, host, s.SMTP_PORT, s.SMTP_USER, s.SMTP_PASSWORD, msg)
    except smtplib.SMTPAuthenticationError as exc:
        # 534/535: wrong app password, or 2FA/App-Password not enabled on the
        # account. exc carries the SMTP code + server text (no body, no password).
        _log.error("mailer: SMTP auth to %s failed for %s: %s",
                   host, to, getattr(exc, "smtp_code", "?"))
        return False
    except Exception as exc:                       # noqa: BLE001 — fail-graceful
        _log.error("mailer: send to %s via %s failed: %r", to, host, exc)
        return False

    _log.info("mailer: SMTP server accepted mail to %s (subject=%r)", to, subject)
    return True
