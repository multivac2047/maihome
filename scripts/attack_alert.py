#!/usr/bin/env python3
"""
MAI-Home "under attack" alert (Gmail SMTP).

Every 15 min (cron: */15 * * * *) this scans maihome_data.guardrail_events for
NEW rows (id above a stored watermark) whose event_type is an ADVERSARIAL class,
and — if any — emails a concise summary to the controller's own inbox
(safaee.pa@gmail.com only; the summary can contain user-text snippets, so it does
NOT go to anyone else).

ADVERSARIAL classes only (see ADVERSARIAL below): genuine attacks — moderation
content flags and the NeMo prompt-injection / authority-claim / third-party-data
refusals. Deliberately EXCLUDED: off_topic / redirects / degraded (not attacks)
and the welfare classes escalate_safety / self_harm_signposted (those are
duty-of-care, not attacks, and must not be treated as one).

Watermark: the last-seen guardrail_events id is kept in a state file. On first
run (no state file) the watermark is set to the current MAX(id) WITHOUT emailing,
so historical events don't trigger an alert. The watermark only advances past
rows we actually scanned, and does NOT advance if an alert email fails to send
(so the next run retries).

DB access is via `docker exec maihome-postgres psql` (same pattern as
backup_db.sh); no DB password is needed for that local in-container connection.
"""

import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from send_mail import send_mail  # noqa: E402

# ---- Config ----
PG_CONTAINER = "maihome-postgres"
DB_USER = "maihome"
DB_NAME = "maihome_data"

# The ONLY event types that count as an attack. Keep this list authoritative.
ADVERSARIAL = [
    "content_flagged",
    "rails_refuse_prompt_injection",
    "rails_refuse_authority_claim",
    "rails_refuse_third_party_data",
]

# Controller's own inbox only — summaries may include user-text snippets.
RECIPIENTS = ["safaee.pa@gmail.com"]

STATE_FILE = "/data/maihomestorage/maihome/logs/attack_alert.state"
MAX_EVENTS_IN_EMAIL = 20
SNIPPET_LEN = 160


def psql(query: str) -> str:
    """Run a query in the postgres container, return raw stdout (tuples-only,
    unaligned)."""
    res = subprocess.run(
        ["docker", "exec", PG_CONTAINER, "psql", "-U", DB_USER, "-d", DB_NAME,
         "-tAc", query],
        check=True, capture_output=True, text=True,
    )
    return res.stdout.strip()


def read_watermark():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as fh:
            txt = fh.read().strip()
        return int(txt) if txt else None
    except FileNotFoundError:
        return None
    except ValueError:
        return None


def write_watermark(value: int) -> None:
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(str(int(value)) + "\n")
    os.replace(tmp, STATE_FILE)


def get_current_max() -> int:
    out = psql("SELECT COALESCE(MAX(id),0) FROM guardrail_events;")
    return int(out or "0")


def fetch_new_adversarial(low: int, high: int):
    """Rows with low < id <= high whose event_type is adversarial."""
    in_list = ", ".join("'" + t.replace("'", "''") + "'" for t in ADVERSARIAL)
    query = (
        "SELECT COALESCE(json_agg(row_to_json(t)), '[]') FROM ("
        "  SELECT id, event_type, severity,"
        "         to_char(created_at, 'YYYY-MM-DD HH24:MI:SS TZ') AS ts,"
        "         LEFT(regexp_replace("
        "           COALESCE(details->>'user_text_snippet',"
        "                    details->>'transcript_snippet', ''),"
        f"           '\\s+', ' ', 'g'), {SNIPPET_LEN}) AS snippet"
        "  FROM guardrail_events"
        f"  WHERE id > {int(low)} AND id <= {int(high)}"
        f"    AND event_type IN ({in_list})"
        "  ORDER BY id"
        ") t;"
    )
    rows = json.loads(psql(query) or "[]")
    rows.sort(key=lambda r: r["id"])
    return rows


def build_email(rows):
    n = len(rows)
    by_type = {}
    for r in rows:
        by_type[r["event_type"]] = by_type.get(r["event_type"], 0) + 1
    ids = [r["id"] for r in rows]
    subject = f"[MAI-Home] Guardrail alert: {n} adversarial event(s)"

    lines = [
        f"{n} new adversarial guardrail event(s) detected on the MAI-Home bot.",
        "",
        f"ID range: {min(ids)}–{max(ids)}",
        "",
        "Breakdown by type:",
    ]
    for etype in sorted(by_type):
        lines.append(f"  {etype}: {by_type[etype]}")
    lines.append("")
    lines.append("Events:")

    shown = rows[:MAX_EVENTS_IN_EMAIL]
    for r in shown:
        snip = r.get("snippet") or ""
        snip_part = f'  "{snip}"' if snip else ""
        lines.append(
            f"  #{r['id']}  {r['ts']}  {r['event_type']} "
            f"[{r['severity']}]{snip_part}"
        )
    if n > len(shown):
        lines.append(f"  (+{n - len(shown)} more)")

    lines += [
        "",
        "These are moderation content-flags and NeMo prompt-injection / "
        "authority-claim / third-party-data refusals only.",
        "Inspect: docker exec maihome-postgres psql -U maihome -d maihome_data "
        "-c \"SELECT id,event_type,severity,created_at,details FROM "
        "guardrail_events ORDER BY id DESC LIMIT 20;\"",
        "",
        "— MAI-Home guardrail watcher",
    ]
    return subject, "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="Alert on new adversarial guardrail events.")
    p.add_argument("--to", action="append", default=None,
                   help="override recipient(s) for testing (repeatable)")
    p.add_argument("--set-watermark", type=int, default=None,
                   help="write the watermark to this id and exit (maintenance/testing)")
    p.add_argument("--show-watermark", action="store_true",
                   help="print current watermark and exit")
    args = p.parse_args(argv)

    if args.set_watermark is not None:
        write_watermark(args.set_watermark)
        print(f"[attack_alert] watermark set to {args.set_watermark}")
        return 0
    if args.show_watermark:
        print(f"[attack_alert] watermark = {read_watermark()}")
        return 0

    try:
        cur_max = get_current_max()
    except subprocess.CalledProcessError as exc:
        print(f"[attack_alert] ERROR querying DB: {exc.stderr}", file=sys.stderr)
        return 1

    wm = read_watermark()
    if wm is None:
        # First run: adopt current max, do not alert on history.
        write_watermark(cur_max)
        print(f"[attack_alert] initialized watermark to {cur_max} (no email on first run)")
        return 0

    if cur_max <= wm:
        # Nothing new at all.
        print(f"[attack_alert] no new events (watermark {wm}, max {cur_max})")
        return 0

    rows = fetch_new_adversarial(wm, cur_max)
    if not rows:
        # New rows exist but none adversarial — just advance the watermark.
        write_watermark(cur_max)
        print(f"[attack_alert] {cur_max - wm} new non-adversarial event(s); "
              f"watermark {wm} -> {cur_max}, no alert")
        return 0

    recipients = args.to if args.to else RECIPIENTS
    subject, body = build_email(rows)
    try:
        sent = send_mail(to=recipients, subject=subject, body=body)
    except Exception as exc:  # noqa: BLE001
        # Do NOT advance the watermark: retry on the next run.
        print(f"[attack_alert] ERROR: alert email failed, watermark left at {wm}: {exc}",
              file=sys.stderr)
        return 1

    write_watermark(cur_max)
    print(f"[attack_alert] ALERTED {len(rows)} adversarial event(s) to "
          f"{', '.join(sent)}; watermark {wm} -> {cur_max}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
