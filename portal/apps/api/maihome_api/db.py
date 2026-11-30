"""psycopg pool for the portal database. ONE DSN — there is no second."""
from __future__ import annotations
from contextlib import contextmanager
import psycopg
from psycopg_pool import ConnectionPool
from maihome_api.config import settings

_pool: ConnectionPool | None = None


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        s = settings()
        _pool = ConnectionPool(
            conninfo=psycopg.conninfo.make_conninfo(**s.dsn),
            min_size=1, max_size=8, open=True, timeout=10)
    return _pool


@contextmanager
def cursor():
    with pool().connection() as conn, conn.cursor() as cur:
        yield cur


def live_build_id() -> int | None:
    with cursor() as cur:
        cur.execute("SELECT id FROM portal_agg.build WHERE is_live LIMIT 1")
        r = cur.fetchone()
        return r[0] if r else None


def assert_cannot_reach_source() -> None:
    """PRIV-18. Enumerate what this process can actually see and assert the
    participant tables are not among them. Run at startup; a deployment that
    can reach chat_history must not boot."""
    with cursor() as cur:
        cur.execute("""SELECT table_schema||'.'||table_name
                         FROM information_schema.tables
                        WHERE table_schema NOT IN ('pg_catalog','information_schema')""")
        visible = {r[0] for r in cur.fetchall()}
    forbidden = {t for t in visible
                 if t.split(".")[-1] in ("chat_history", "answers", "users",
                                          "consent_status", "guardrail_events")}
    if forbidden:
        raise RuntimeError(
            f"Refusing to start — the API can see participant tables: {sorted(forbidden)}")
