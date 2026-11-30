"""maihome-portal ETL CLI.  refresh | status | places"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "etl"))

from maihome_etl.pc4 import render_places_ts                 # noqa: E402
from maihome_etl.refresh import refresh                      # noqa: E402
from packages.privacy.rounding import round_count            # noqa: E402
from packages.privacy.thresholds import (                    # noqa: E402
    K_CELL, PROFILE, assert_safe,
)
from packages.source_db import source_dsn                    # noqa: E402

PLACES_TS = ROOT / "apps" / "web" / "src" / "map" / "places.ts"

E = dotenv_values(ROOT / ".env.portal")

DST = dict(host=E.get("PORTAL_DB_HOST","127.0.0.1"), port=int(E.get("PORTAL_DB_PORT",55432)),
           dbname=E["PORTAL_DB_NAME"], user="portal_loader", password=E["PORTAL_LOADER_PASS"])
# The ETL is the ONLY component holding both DSNs (spec C8). The source
# credentials come from the environment or from compose/.env — see
# packages/source_db.py for why there is no literal fallback. `.env.portal` may
# still override the password, which is the documented way to point this at a
# copy of the source database.
SRC = source_dsn()
if E.get("SOURCE_DB_PASS"):
    SRC["password"] = E["SOURCE_DB_PASS"]

def write_places(dsn: dict = DST, path: Path = PLACES_TS) -> tuple[int, int]:
    """Regenerate apps/web/src/map/places.ts from the LIVE build.

    Read from the published cube rather than from a fresh ETL pass, so the file
    the web app ships can never describe a cohort the API is not serving.

    Counts are suppressed and rounded HERE, under the profile this process runs
    as, for the same reason the API does it: a committed file is the one artefact
    that outlives the process that made it, and a file carrying exact
    single-person counts would still be exact months after the profile changed.
    """
    with psycopg.connect(**dsn) as c, c.cursor() as cur:
        cur.execute("SELECT id FROM portal_agg.build WHERE is_live")
        row = cur.fetchone()
        if row is None:
            raise SystemExit("  no live build — run `make etl` first")
        build_id = row[0]
        cur.execute("""SELECT p.cc, p.pc4, p.place, p.x, p.y,
                              count(r.rid) FILTER (WHERE r.place_name IS NOT NULL)
                         FROM portal_agg.dim_place p
                    LEFT JOIN portal_agg.respondent_dim r
                           ON r.build_id = p.build_id AND r.pc4 = p.pc4
                          AND lower(r.country) = p.cc
                        WHERE p.build_id = %s
                     GROUP BY 1,2,3,4,5 ORDER BY 1,2""", (build_id,))
        places = [{"cc": cc, "pc4": pc, "place": place,
                   "x": float(x), "y": float(y),
                   # Suppress first, then round — a 3 is withheld, never
                   # published as 5. Same order as packages.privacy.
                   "n": None if n < K_CELL else round_count(int(n))}
                  for cc, pc, place, x, y, n in cur.fetchall()]
        cur.execute("""SELECT count(*) FILTER (WHERE place_name IS NULL AND region IS NOT NULL),
                              count(*) FILTER (WHERE region IS NULL)
                         FROM portal_agg.respondent_dim WHERE build_id = %s""",
                    (build_id,))
        region_only, unplaced = cur.fetchone()

    path.write_text(render_places_ts(places, profile=PROFILE, build_id=build_id,
                                     unplaced=unplaced, region_only=region_only),
                    encoding="utf-8")
    return len(places), sum(1 for p in places if p["n"] is not None)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh"); r.add_argument("--force", action="store_true")
    r.add_argument("--mode", default="real", choices=["real","synthetic"])
    r.add_argument("--trigger", default="manual")
    sub.add_parser("status")
    sub.add_parser("places", help="regenerate apps/web/src/map/places.ts")
    args = ap.parse_args()
    assert_safe()

    if args.cmd == "refresh":
        rep = refresh(SRC, DST, trigger=args.trigger, source_mode=args.mode,
                      force_publish=args.force)
        print(f"  outcome      : {rep.outcome}")
        print(f"  cohort_n     : {rep.cohort_n}")
        print(f"  cohort_delta : {rep.cohort_delta}")
        print(f"  build_id     : {rep.build_id}")
        print(f"  detail       : {rep.detail}")
        print(f"  duration     : {rep.duration_ms} ms")
        if rep.outcome == "published":
            # The asset describes the LIVE cube, so it is regenerated exactly
            # when the live cube moves. Left to a separate command it drifts,
            # and a stale map is indistinguishable from a correct one.
            n, shown = write_places()
            print(f"  places.ts    : {n} areas, {shown} with a publishable count")
        sys.exit(0 if rep.outcome not in ("failed",) else 1)

    if args.cmd == "places":
        n, shown = write_places()
        print(f"  wrote {PLACES_TS.relative_to(ROOT)}")
        print(f"  areas        : {n}")
        print(f"  with a count : {shown}   (profile={PROFILE}, k={K_CELL})")

    if args.cmd == "status":
        with psycopg.connect(**DST) as c, c.cursor() as cur:
            cur.execute("""SELECT last_chat_id, staged_build_id, published_build_id,
                                  published_cohort_n, consecutive_failures,
                                  breaker_open_until, last_success_at
                             FROM portal_agg.refresh_state WHERE id=true""")
            k = ("last_chat_id","staged_build","published_build","published_cohort_n",
                 "failures","breaker_open_until","last_success")
            for name, val in zip(k, cur.fetchone()): print(f"  {name:<22} {val}")
            cur.execute("""SELECT at, trigger, outcome, cohort_n, cohort_delta, detail
                             FROM portal_agg.refresh_log ORDER BY at DESC LIMIT 8""")
            print("\n  recent:")
            for at,tr,oc,n,d,det in cur.fetchall():
                print(f"    {at:%H:%M:%S} {tr:<9} {oc:<14} n={n} d={d}  {(det or '')[:60]}")

if __name__ == "__main__":
    main()
