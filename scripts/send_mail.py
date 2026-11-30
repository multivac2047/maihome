#!/usr/bin/env python3
"""
MAI-Home reusable mailer — Gmail SMTP over implicit TLS (SMTP_SSL:465).

Replaces the dead SendGrid path used by the old n8n backup/alert workflows.
Reads SMTP settings from a root-only env file (default /etc/maihome/smtp.env,
mode 0600, root:root). The Gmail app password is NEVER printed to stdout, a log,
or any tracked file — it lives only in that env file.

Usable two ways:

  1. As a library:
        from send_mail import send_mail
        send_mail(to=["a@b.com"], subject="hi", body="text",
                  html="<b>hi</b>", attachments=["/path/file.gpg"])

  2. As a CLI (exit code 0 on success, non-zero on any SMTP failure):
        python3 send_mail.py --to a@b.com --to c@d.com \
            --subject "Subject" --body "Body text"
        python3 send_mail.py --to a@b.com --subject S --body-file - \
            --attach /path/one.gpg --attach /path/two.gpg
     (--body-file - reads the body from stdin.)

Env-file access: the cron jobs run as the unprivileged 'psafaee' user but the
env file is root:600, so this module opens it directly when possible and
otherwise falls back to `sudo -n /bin/cat` (passwordless sudo is configured on
this host). The password only ever transits an in-memory pipe — never argv.
"""

import argparse
import mimetypes
import os
import smtplib
import ssl
import subprocess
import sys
from email.message import EmailMessage
from email.utils import formataddr

DEFAULT_ENV_FILE = "/etc/maihome/smtp.env"

# Keys we understand in the env file.
_REQUIRED = ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM_EMAIL")


def _strip_quotes(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        return v[1:-1]
    return v


def _parse_env_text(text: str) -> dict:
    conf = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        conf[key] = _strip_quotes(val)
    return conf


def load_smtp_config(env_file: str = DEFAULT_ENV_FILE) -> dict:
    """Load SMTP settings. Reads the file directly, or via `sudo -n cat` when the
    file is root-only and we are running unprivileged (e.g. from psafaee's cron).
    The password is never echoed."""
    text = None
    try:
        with open(env_file, "r", encoding="utf-8") as fh:
            text = fh.read()
    except (PermissionError, FileNotFoundError):
        # Fall back to privileged read; capture stdout (a pipe), never argv.
        try:
            res = subprocess.run(
                ["sudo", "-n", "/bin/cat", env_file],
                check=True, capture_output=True, text=True,
            )
            text = res.stdout
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"cannot read SMTP env file {env_file} (direct read and sudo -n both failed)"
            ) from exc

    conf = _parse_env_text(text)
    missing = [k for k in _REQUIRED if not conf.get(k)]
    if missing:
        raise RuntimeError(f"SMTP env file {env_file} missing keys: {', '.join(missing)}")
    return conf


def _add_attachment(msg: EmailMessage, path: str) -> None:
    ctype, encoding = mimetypes.guess_type(path)
    if ctype is None or encoding is not None:
        # gpg/gz/unknown → generic binary
        ctype = "application/octet-stream"
    maintype, subtype = ctype.split("/", 1)
    with open(path, "rb") as fh:
        data = fh.read()
    msg.add_attachment(
        data, maintype=maintype, subtype=subtype,
        filename=os.path.basename(path),
    )


def send_mail(to, subject, body, html=None, attachments=None,
              reply_to=None, from_name=None, env_file=DEFAULT_ENV_FILE,
              config=None):
    """Send one email via Gmail SMTP_SSL. Raises on failure (so callers/cron can
    detect it). Returns the list of recipients on success.

    to           : str or list[str]
    subject      : str
    body         : str (plain text, required)
    html         : optional str (adds an HTML alternative)
    attachments  : optional list[str] of file paths
    reply_to     : optional override (default: SMTP_REPLY_TO from env)
    from_name    : optional override (default: SMTP_FROM_NAME from env)
    """
    if isinstance(to, str):
        to = [to]
    to = [addr for addr in (t.strip() for t in to) if addr]
    if not to:
        raise ValueError("send_mail: no recipients")

    conf = config or load_smtp_config(env_file)

    host = conf["SMTP_HOST"]
    port = int(conf["SMTP_PORT"])
    user = conf["SMTP_USER"]
    password = conf["SMTP_PASSWORD"]
    from_email = conf["SMTP_FROM_EMAIL"]
    from_name = from_name if from_name is not None else conf.get("SMTP_FROM_NAME", "")
    reply_to = reply_to if reply_to is not None else conf.get("SMTP_REPLY_TO")

    msg = EmailMessage()
    msg["From"] = formataddr((from_name, from_email)) if from_name else from_email
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body if body is not None else "")
    if html:
        msg.add_alternative(html, subtype="html")

    for path in (attachments or []):
        _add_attachment(msg, path)

    # Port 465: implicit TLS (Gmail). Any other port (587, smtp.tue.nl): STARTTLS,
    # which TU/e KI 5227 requires. login() + send_message(). Password never logged.
    if port == 465:
        smtp = smtplib.SMTP_SSL(host, port, timeout=60)
    else:
        smtp = smtplib.SMTP(host, port, timeout=60)
        smtp.starttls(context=ssl.create_default_context())
    with smtp:
        smtp.login(user, password)
        smtp.send_message(msg, from_addr=from_email, to_addrs=to)

    return to


def _read_body_arg(text_arg, file_arg):
    if file_arg is not None:
        if file_arg == "-":
            return sys.stdin.read()
        with open(file_arg, "r", encoding="utf-8") as fh:
            return fh.read()
    return text_arg if text_arg is not None else ""


def main(argv=None):
    p = argparse.ArgumentParser(description="Send an email via MAI-Home Gmail SMTP.")
    p.add_argument("--to", action="append", required=True,
                   help="recipient (repeatable)")
    p.add_argument("--subject", required=True)
    p.add_argument("--body", help="plain-text body")
    p.add_argument("--body-file", help="read plain-text body from file ('-' = stdin)")
    p.add_argument("--html", help="HTML body")
    p.add_argument("--html-file", help="read HTML body from file ('-' = stdin)")
    p.add_argument("--attach", action="append", default=[],
                   help="file path to attach (repeatable)")
    p.add_argument("--reply-to", default=None)
    p.add_argument("--from-name", default=None)
    p.add_argument("--env-file", default=DEFAULT_ENV_FILE)
    args = p.parse_args(argv)

    body = _read_body_arg(args.body, args.body_file)
    html = _read_body_arg(args.html, args.html_file) if (args.html or args.html_file) else None

    try:
        sent = send_mail(
            to=args.to, subject=args.subject, body=body, html=html,
            attachments=args.attach, reply_to=args.reply_to,
            from_name=args.from_name, env_file=args.env_file,
        )
    except Exception as exc:  # noqa: BLE001
        # Never include the password in an error; load_smtp_config/smtplib
        # exceptions do not carry it.
        sys.stderr.write(f"send_mail: FAILED: {exc}\n")
        return 1

    sys.stdout.write(f"send_mail: sent to {', '.join(sent)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
