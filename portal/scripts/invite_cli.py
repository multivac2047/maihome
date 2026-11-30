#!/usr/bin/env python3
"""Invite code administration CLI (spec §6.1).

    invite_cli.py bootstrap [--tenant SLUG]   generate exactly 10 codes
    invite_cli.py generate --count N [...]    generate N codes
    invite_cli.py list                        show status; never shows plaintext
    invite_cli.py revoke --prefix XXXX        revoke an unredeemed code

Plaintext codes are printed ONCE, here, and never stored or logged. If they are
lost, revoke and reissue — there is no recovery path, by design.
"""
from __future__ import annotations

import argparse
import base64
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from maihome_api.auth.invites import (  # noqa: E402
    code_prefix, generate_code, hash_code, normalise,
)

DEFAULT_EXPIRY_DAYS = 90


def load_env() -> dict:
    env = dotenv_values(ROOT / ".env.portal")
    missing = [k for k in ("PORTAL_API_PASS", "INVITE_PEPPER", "PORTAL_DB_NAME") if not env.get(k)]
    if missing:
        sys.exit(f"missing in .env.portal: {', '.join(missing)}")
    return env


def connect(env: dict) -> psycopg.Connection:
    return psycopg.connect(
        host=env.get("PORTAL_DB_HOST", "127.0.0.1"),
        port=int(env.get("PORTAL_DB_PORT", 55432)),
        dbname=env["PORTAL_DB_NAME"],
        user="portal_api",
        password=env["PORTAL_API_PASS"],
    )


def pepper(env: dict) -> bytes:
    return base64.b64decode(env["INVITE_PEPPER"])


def ensure_tenant(conn, slug: str, display: str) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM portal_auth.tenant WHERE slug=%s", (slug,))
        row = cur.fetchone()
        if row:
            return str(row[0])
        cur.execute(
            "INSERT INTO portal_auth.tenant (slug, display_name) VALUES (%s,%s) RETURNING id",
            (slug, display),
        )
        return str(cur.fetchone()[0])


def cmd_generate(args, env) -> None:
    conn = connect(env)
    conn.autocommit = False
    pep = pepper(env)
    tenant_id = ensure_tenant(conn, args.tenant, args.tenant_name)
    expires = datetime.now(timezone.utc) + timedelta(days=args.expires)

    issued = []
    with conn.cursor() as cur:
        for i in range(args.count):
            code = generate_code()
            label = args.label or f"{args.tenant} seat {i + 1}"
            cur.execute(
                """INSERT INTO portal_auth.invite_code
                     (code_hash, code_prefix, label, granted_role, tenant_id,
                      status, expires_at)
                   VALUES (%s,%s,%s,%s,%s,'issued',%s)""",
                (hash_code(code, pep), code_prefix(code), label,
                 args.role, tenant_id, expires),
            )
            issued.append((code, label))
    conn.commit()
    conn.close()

    print()
    print("=" * 64)
    print(f"  {len(issued)} INVITE CODES — shown once, never recoverable")
    print("=" * 64)
    for code, label in issued:
        print(f"  {code}    {label}")
    print("=" * 64)
    print(f"  Role      : {args.role}")
    print(f"  Tenant    : {args.tenant}")
    print(f"  Expires   : {expires:%Y-%m-%d} ({args.expires} days)")
    print("  Each code registers exactly ONE account, then dies.")
    print("=" * 64)
    print()


def cmd_list(args, env) -> None:
    conn = connect(env)
    with conn.cursor() as cur:
        cur.execute(
            """SELECT i.code_prefix, i.label, i.status, i.granted_role,
                      t.slug, i.expires_at, i.redeemed_at, a.email_display
                 FROM portal_auth.invite_code i
                 LEFT JOIN portal_auth.tenant  t ON t.id = i.tenant_id
                 LEFT JOIN portal_auth.account a ON a.id = i.redeemed_by
             ORDER BY i.created_at"""
        )
        rows = cur.fetchall()
    conn.close()
    if not rows:
        print("no invite codes issued")
        return
    print(f"{'PREFIX':<8}{'STATUS':<10}{'ROLE':<20}{'LABEL':<26}{'REDEEMED BY':<28}EXPIRES")
    print("-" * 108)
    for p, label, status, role, slug, exp, red_at, email in rows:
        mark = {"issued": "·", "redeemed": "✔", "revoked": "✘", "expired": "⌛"}.get(status, "?")
        print(f"{p:<8}{mark} {status:<8}{role:<20}{(label or '')[:24]:<26}"
              f"{(email or '—')[:26]:<28}{exp:%Y-%m-%d}" if exp else "")
    print()
    total = len(rows)
    live = sum(1 for r in rows if r[2] == "issued")
    print(f"{total} total · {live} still usable · {total - live} spent/revoked")


def cmd_revoke(args, env) -> None:
    conn = connect(env)
    with conn.cursor() as cur:
        cur.execute(
            """UPDATE portal_auth.invite_code
                  SET status='revoked', revoked_at=now()
                WHERE code_prefix=%s AND status='issued'
            RETURNING code_prefix, label""",
            (normalise(args.prefix + "0" * 11)[:4] if len(args.prefix) == 4 else args.prefix,),
        )
        row = cur.fetchone()
    conn.commit()
    conn.close()
    print(f"revoked {row[0]} ({row[1]})" if row else "no matching unredeemed code")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_gen(p, default_count):
        p.add_argument("--count", type=int, default=default_count)
        p.add_argument("--tenant", default="pilot")
        p.add_argument("--tenant-name", default="Pilot housing association")
        p.add_argument("--role", default="association_user",
                       choices=["admin", "association_admin", "association_user"])
        p.add_argument("--label", default=None)
        p.add_argument("--expires", type=int, default=DEFAULT_EXPIRY_DAYS)

    add_gen(sub.add_parser("bootstrap", help="generate exactly 10 codes"), 10)
    add_gen(sub.add_parser("generate", help="generate N codes"), 1)
    sub.add_parser("list", help="show issued codes (never plaintext)")
    rv = sub.add_parser("revoke", help="revoke an unredeemed code")
    rv.add_argument("--prefix", required=True)

    args = ap.parse_args()
    env = load_env()
    {"bootstrap": cmd_generate, "generate": cmd_generate,
     "list": cmd_list, "revoke": cmd_revoke}[args.cmd](args, env)


if __name__ == "__main__":
    main()
