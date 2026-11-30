#!/usr/bin/env python3
"""
MAI-Home bi-weekly off-site backup email (Gmail SMTP).

Replaces the n8n "Bi-weekly Backup Email" workflow (id 0Wh4Aqiz27okeAyF), which
emailed the backups via a dead SendGrid account. Emails the LATEST ENCRYPTED
backups as attachments to the study PI (the study PI). The attachments are the
gpg-AES256 files, so this off-site copy is unreadable without the passphrase
(which stays with the controller, never leaves the VM).

Schedule — "every 2 weeks, Sunday 03:00":
  cron cannot express "every other week" directly, and the DOM+DOW form
  `0 3 8-14,22-28 * 0` is a trap (cron ORs DOM and DOW when both are set, so it
  would fire far too often). Instead cron fires EVERY Sunday 03:00 (`0 3 * * 0`)
  and this script self-gates on ISO-week parity: it only proceeds on EVEN ISO
  weeks (week % 2 == 0). That yields a clean 14-day cadence. Use --force to send
  regardless of the week (used for testing).

Recipient: the study PI (study-pi@university.example) is the configured recipient. During
testing, pass --to safaee.pa@gmail.com to divert the send.
"""

import argparse
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from send_mail import send_mail  # noqa: E402

# ---- Config ----
BACKUP_DIR = "/data/maihomestorage/maihome/backups/db"
FILES = [
    os.path.join(BACKUP_DIR, "latest_maihome_data.dump.gz.gpg"),  # application data
    os.path.join(BACKUP_DIR, "latest_maihome.dump.gz.gpg"),       # n8n backend
]
# Configured recipient(s). the study PI is the PI / off-site backup holder.
RECIPIENTS = ["study-pi@university.example"]
# Fire only when ISO week number has this parity (0 = even weeks) → every 2 weeks.
WEEK_PARITY = 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Email the latest encrypted DB backups.")
    p.add_argument("--to", action="append", default=None,
                   help="override recipient(s) for testing (repeatable)")
    p.add_argument("--force", action="store_true",
                   help="ignore the ISO-week parity gate and send now")
    args = p.parse_args(argv)

    now = datetime.datetime.now()
    iso_week = now.isocalendar()[1]
    if not args.force and (iso_week % 2) != WEEK_PARITY:
        print(f"[email_backup] ISO week {iso_week} parity != {WEEK_PARITY}; "
              f"off-week, nothing to do. (use --force to override)")
        return 0

    recipients = args.to if args.to else RECIPIENTS

    # Resolve + validate the encrypted attachments.
    attachments = []
    for path in FILES:
        real = os.path.realpath(path)
        if not os.path.isfile(real) or os.path.getsize(real) == 0:
            print(f"[email_backup] ERROR: backup missing or empty: {path} -> {real}",
                  file=sys.stderr)
            return 1
        attachments.append(real)

    total_mb = sum(os.path.getsize(a) for a in attachments) / (1024 * 1024)
    if total_mb > 24:
        print(f"[email_backup] ERROR: attachments total {total_mb:.1f} MB "
              f"exceeds Gmail's 25 MB limit", file=sys.stderr)
        return 1

    date_str = now.strftime("%Y-%m-%d")
    subject = f"[MAI-Home] Bi-weekly encrypted DB backup — {date_str}"
    names = "\n".join(f"  - {os.path.basename(a)} ({os.path.getsize(a)/1024:.0f} KB)"
                      for a in attachments)
    body = (
        "Automated bi-weekly off-site backup from MAI-Home.\n\n"
        "Attached (gpg AES256 encrypted — safe to hold off-site; the passphrase "
        "stays with the controller and is NOT in this email):\n"
        f"{names}\n\n"
        "  - maihome_data = application data\n"
        "  - maihome      = n8n backend (workflows, credentials)\n\n"
        "To restore, on the host (controller only):\n"
        "  gpg --batch --pinentry-mode loopback \\\n"
        "      --passphrase-file /etc/maihome/backup-passphrase \\\n"
        "      -d <file>.dump.gz.gpg | gunzip \\\n"
        "      | pg_restore -U maihome -d <target_db> --clean --if-exists\n\n"
        "Local encrypted backups run every 12h on the host in "
        f"{BACKUP_DIR}/ (retention: 50 per DB).\n\n"
        "— MAI-Home Backup Bot\n"
    )

    try:
        sent = send_mail(to=recipients, subject=subject, body=body,
                         attachments=attachments)
    except Exception as exc:  # noqa: BLE001
        print(f"[email_backup] ERROR: send failed: {exc}", file=sys.stderr)
        return 1

    print(f"[email_backup] sent {len(attachments)} encrypted attachment(s) "
          f"({total_mb:.1f} MB) to {', '.join(sent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
