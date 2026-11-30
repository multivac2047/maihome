#!/usr/bin/env python3
"""Verify the audit hash chain. A deleted or edited row breaks it at that id."""
import sys, json
from hashlib import sha256
from pathlib import Path
import psycopg
from dotenv import dotenv_values
ROOT = Path(__file__).resolve().parents[1]
E = dotenv_values(ROOT / ".env.portal")
DSN = dict(host="127.0.0.1", port=55432, dbname=E["PORTAL_DB_NAME"],
           user="portal_api", password=E["PORTAL_API_PASS"])
with psycopg.connect(**DSN) as c, c.cursor() as cur:
    cur.execute("""SELECT id, event_type, outcome, actor_account_id, detail,
                          prev_hash, hash FROM portal_auth.audit_event ORDER BY id""")
    rows = cur.fetchall()
prev = b""
for i, (rid, et, oc, acct, detail, ph, h) in enumerate(rows):
    payload = json.dumps({"event_type": et, "outcome": oc,
                          "account_id": str(acct) if acct else None,
                          "detail": detail or {}}, sort_keys=True).encode()
    if ph != prev or sha256(prev + payload).digest() != h:
        sys.exit(f"  CHAIN BROKEN at audit_event id={rid} (entry {i+1} of {len(rows)})")
    prev = h
print(f"  audit chain intact — {len(rows)} events verified")
