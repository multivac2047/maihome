"""The source-database DSN, assembled from the environment rather than embedded.

WHY THIS EXISTS. Five test modules and the ETL CLI each carried

    dict(host="127.0.0.1", port=5432, dbname="maihome_data",
         user="maihome", password="<the literal, spelled out>")

with the password written out. Four of those files are tracked, so the password
of the database holding every participant's messages was in git history. It is a
weak development password on a host whose firewall only opens 5432, which is why
it survived so long — but "the credential is weak" is an argument for rotating
it, not for committing it, and a rotation could not be done without editing six
files and hoping none was missed.

Nothing in this file, or in anything that imports it, may name the value. A
docstring is as committed as an assignment.

WHERE IT COMES FROM, in order:

  1. `SOURCE_DB_*` in the process environment. This is the override a CI runner
     or a rotated deployment uses, and it is checked first so nothing on disk
     can shadow it.
  2. `POSTGRES_USER` / `POSTGRES_PASSWORD` out of `compose/.env` — the file the
     container itself is started from, and therefore the one place on this host
     where the value is definitionally correct. It is gitignored (see the repo
     root `.gitignore`, `compose/.env`).

There is deliberately NO fallback literal. If neither source has a password the
DSN carries an empty one, `psycopg.connect` raises `OperationalError`, and every
caller here already treats that as "source database unreachable" and skips. A
default that happened to be right would put the literal back in git; a default
that happened to be wrong would look exactly like a rotated password. Skipping
loudly is better than either.

`dbname` is `maihome_data` rather than `POSTGRES_DB`: the compose variable names
the database n8n was bootstrapped with, and the participant data lives in a
second database on the same server.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The repo root is the portal's parent, and the compose stack sits beside it.
# Overridable so a checkout somewhere else, or a test, can point at its own.
COMPOSE_ENV = Path(os.environ.get(
    "MAIHOME_COMPOSE_ENV", ROOT.parent / "compose" / ".env"))

SOURCE_DB_NAME = "maihome_data"


def read_env_file(path: Path = COMPOSE_ENV) -> dict[str, str]:
    """`KEY=value` pairs out of a dotenv file, or `{}` if it is not there.

    Deliberately not `dotenv_values`: this reads a file holding live secrets on
    a machine where the tests may be running as a different user, and a missing
    or unreadable file must degrade to "no credentials" rather than raise in a
    module-level constant.
    """
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def source_dsn(**overrides) -> dict:
    """Keyword arguments for `psycopg.connect` against `maihome_data`."""
    env = read_env_file()
    dsn = dict(
        host=os.environ.get("SOURCE_DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("SOURCE_DB_PORT", "5432")),
        dbname=os.environ.get("SOURCE_DB_NAME", SOURCE_DB_NAME),
        user=(os.environ.get("SOURCE_DB_USER")
              or env.get("POSTGRES_USER") or "maihome"),
        # No `or "..."` tail. See the module docstring.
        password=(os.environ.get("SOURCE_DB_PASS")
                  or env.get("POSTGRES_PASSWORD") or ""),
    )
    dsn.update(overrides)
    return dsn
