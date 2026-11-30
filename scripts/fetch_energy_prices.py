#!/usr/bin/env python3
"""
MAI-Home day-ahead electricity price fetcher — ENTSO-E Transparency Platform.

Pulls the published day-ahead price curve (document type A44) for the Dutch and
Belgian bidding zones and upserts it into maihome_data.energy_prices, where n8n
reads it to tell a resident what power costs right now and when it gets cheaper.

WHY A CRON JOB AND NOT AN HTTP CALL INSIDE THE CHAT FLOW
    Day-ahead prices are published once a day (~13:00 CET, for the following
    day). Calling ENTSO-E on every chat message would add latency to a
    conversation, burn the token's rate limit, and re-fetch a curve that only
    changes once. So: fetch on a schedule, serve from Postgres.

NO TOKEN, NO PROBLEM
    Without an ENTSO-E token the script logs one line and exits 0. The table
    stays empty, and the n8n side is written to say nothing about prices when
    the table is empty. Nothing breaks while you wait for the key.

USAGE
    fetch_energy_prices.py                # fetch both zones, write to the DB
    fetch_energy_prices.py --check        # is the token valid / API alive? no writes
    fetch_energy_prices.py --dry-run      # parse and print the curve, no writes
    fetch_energy_prices.py --zone NL      # one zone only

TOKEN
    Installed by scripts/set_entsoe_token.sh into /etc/maihome/entsoe.env
    (root:root, 0600) as:  ENTSOE_API_TOKEN=<key>
    Env var ENTSOE_API_TOKEN overrides the file. The token is never printed,
    never logged, and never placed in argv — it only ever travels in a URL
    built in memory, and any error text is scrubbed of it before display.

GETTING A TOKEN (free)
    1. Register at https://transparency.entsoe.eu/
    2. Email transparency@entsoe.eu from that address asking for
       "Restful API access" — a human issues it, usually within ~3 working days.
    3. Web UI → account → "Web Api Security Token".
"""

import argparse
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta, timezone

API_URL = "https://web-api.tp.entsoe.eu/api"
DEFAULT_ENV_FILE = "/etc/maihome/entsoe.env"
TOKEN_KEY = "ENTSOE_API_TOKEN"

PG_CONTAINER = "maihome-postgres"
PG_USER = "maihome"
PG_DB = "maihome_data"

# ENTSO-E prices a market area, identified by an EIC code — not a country.
ZONES = {
    "NL": "10YNL----------L",
    "BE": "10YBE----------2",
}

# Keep roughly a week of history: enough to answer "cheaper than yesterday?",
# small enough that the table never needs thinking about.
RETENTION_DAYS = 7

HTTP_TIMEOUT = 30


# --------------------------------------------------------------------------
# token
# --------------------------------------------------------------------------

def _strip_quotes(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        return v[1:-1]
    return v


def load_token(env_file: str = DEFAULT_ENV_FILE):
    """Return the API token, or None if none is installed yet.

    Mirrors send_mail.py: read the root-only env file directly when we can, else
    via `sudo -n /bin/cat` so the unprivileged cron user can still get at it.
    """
    env_token = os.environ.get(TOKEN_KEY, "").strip()
    if env_token:
        return env_token

    text = None
    try:
        with open(env_file, "r", encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        return None
    except PermissionError:
        try:
            res = subprocess.run(
                ["sudo", "-n", "/bin/cat", env_file],
                check=True, capture_output=True, text=True,
            )
            text = res.stdout
        except Exception:  # noqa: BLE001
            return None

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        if key == TOKEN_KEY:
            return _strip_quotes(val) or None
    return None


def _scrub(text: str, token: str) -> str:
    """Never let the token reach a log line, however the error was raised."""
    if token and token in text:
        text = text.replace(token, "<token>")
    return text


# --------------------------------------------------------------------------
# fetch + parse
# --------------------------------------------------------------------------

def _tag(elem) -> str:
    """Local tag name, dropping the iec62325 namespace."""
    return elem.tag.rsplit("}", 1)[-1]


def _find(elem, name):
    for child in elem:
        if _tag(child) == name:
            return child
    return None


def _findall(elem, name):
    return [child for child in elem if _tag(child) == name]


def _text(elem, name, default=None):
    child = _find(elem, name)
    return child.text if child is not None and child.text is not None else default


def _parse_instant(s: str) -> datetime:
    """'2026-08-12T22:00Z' → aware UTC datetime."""
    return datetime.strptime(s.strip(), "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)


def _resolution_minutes(res: str) -> int:
    """'PT60M' → 60. Also handles PT15M/PT30M and the daily P1D."""
    res = (res or "").strip().upper()
    table = {"PT15M": 15, "PT30M": 30, "PT60M": 60, "PT1H": 60, "P1D": 1440}
    if res not in table:
        raise ValueError(f"unsupported ENTSO-E resolution {res!r}")
    return table[res]


def fetch_xml(token: str, zone: str, period_start: datetime, period_end: datetime) -> str:
    eic = ZONES[zone]
    params = {
        "securityToken": token,
        "documentType": "A44",          # day-ahead prices
        "in_Domain": eic,
        "out_Domain": eic,              # same zone in and out: this zone's own price
        "periodStart": period_start.strftime("%Y%m%d%H%M"),
        "periodEnd": period_end.strftime("%Y%m%d%H%M"),
    }
    url = f"{API_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "MAI-Home/1.0 (energy-price-fetcher)"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
        reason = _reason_from_ack(body) or body[:300]
        raise RuntimeError(
            _scrub(f"ENTSO-E HTTP {exc.code} for zone {zone}: {reason}", token)
        ) from None
    except urllib.error.URLError as exc:
        raise RuntimeError(_scrub(f"cannot reach ENTSO-E for zone {zone}: {exc.reason}", token)) from None


def _reason_from_ack(body: str):
    """ENTSO-E reports refusals as an Acknowledgement_MarketDocument, not a
    plain HTTP body. Pull the human-readable reason out of it."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return None
    for reason in root.iter():
        if _tag(reason) == "Reason":
            code = _text(reason, "code", "?")
            text = _text(reason, "text", "")
            return f"[{code}] {text}".strip()
    return None


def parse_prices(xml_text: str):
    """XML → {resolution_minutes: {utc_hour_start: price_eur_mwh}}.

    ENTSO-E omits repeated points: a position gap means "same price as the last
    stated position". Missing that rule silently drops most of the curve, so the
    carry-forward below is doing real work, not defensive padding.
    """
    root = ET.fromstring(xml_text)

    reason = _reason_from_ack(xml_text)
    if _tag(root) == "Acknowledgement_MarketDocument":
        raise RuntimeError(f"ENTSO-E returned no data: {reason or 'unspecified reason'}")

    by_resolution = defaultdict(dict)

    for series in root.iter():
        if _tag(series) != "TimeSeries":
            continue
        for period in _findall(series, "Period"):
            interval = _find(period, "timeInterval")
            if interval is None:
                continue
            start = _parse_instant(_text(interval, "start"))
            end = _parse_instant(_text(interval, "end"))
            step = _resolution_minutes(_text(period, "resolution"))
            slots = int((end - start).total_seconds() // (step * 60))

            stated = {}
            for point in _findall(period, "Point"):
                pos = _text(point, "position")
                amount = _text(point, "price.amount")
                if pos is None or amount is None:
                    continue
                stated[int(pos)] = float(amount)
            if not stated:
                continue

            carried = None
            for i in range(1, slots + 1):
                if i in stated:
                    carried = stated[i]
                if carried is None:
                    continue
                by_resolution[step][start + timedelta(minutes=(i - 1) * step)] = carried

    return by_resolution


def to_hourly(by_resolution):
    """Collapse whatever resolutions came back into one hourly curve.

    Day-ahead moved to a 15-minute market time unit in 2025, and a zone can
    publish both PT60M and PT15M for the same day. Hourly is the right grain for
    "should I run the dryer now", so: take PT60M when it exists, otherwise
    average the finest series up to the hour.
    """
    if not by_resolution:
        return {}
    if 60 in by_resolution:
        return dict(by_resolution[60])

    finest = min(by_resolution)
    buckets = defaultdict(list)
    for ts, price in by_resolution[finest].items():
        buckets[ts.replace(minute=0, second=0, microsecond=0)].append(price)
    return {hour: round(sum(vals) / len(vals), 4) for hour, vals in buckets.items()}


# --------------------------------------------------------------------------
# database
# --------------------------------------------------------------------------

def run_psql(sql: str) -> str:
    proc = subprocess.run(
        ["docker", "exec", "-i", PG_CONTAINER,
         "psql", "-U", PG_USER, "-d", PG_DB, "-v", "ON_ERROR_STOP=1", "-q", "-f", "-"],
        input=sql, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"psql failed: {(proc.stderr or proc.stdout).strip()[:500]}")
    return proc.stdout


def upsert(zone: str, hourly: dict) -> int:
    if not hourly:
        return 0
    rows = []
    for ts in sorted(hourly):
        price = hourly[ts]
        rows.append(
            "('{z}', '{s}'::timestamptz, '{e}'::timestamptz, {p}, 'entsoe:A44', now())".format(
                z=zone,
                s=ts.strftime("%Y-%m-%d %H:%M:%S+00"),
                e=(ts + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S+00"),
                p=repr(float(price)),
            )
        )
    sql = (
        "INSERT INTO energy_prices "
        "(bidding_zone, ts_start, ts_end, price_eur_mwh, source, fetched_at)\nVALUES\n"
        + ",\n".join(rows)
        + "\nON CONFLICT (bidding_zone, ts_start) DO UPDATE SET "
          "ts_end = EXCLUDED.ts_end, "
          "price_eur_mwh = EXCLUDED.price_eur_mwh, "
          "source = EXCLUDED.source, "
          "fetched_at = EXCLUDED.fetched_at;\n"
    )
    run_psql(sql)
    return len(rows)


def prune() -> None:
    run_psql(
        f"DELETE FROM energy_prices WHERE ts_end < now() - interval '{RETENTION_DAYS} days';\n"
    )


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}] {msg}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch ENTSO-E day-ahead prices for NL and BE.")
    ap.add_argument("--zone", choices=sorted(ZONES), action="append",
                    help="limit to one zone (repeatable); default is all")
    ap.add_argument("--check", action="store_true",
                    help="verify the token and the API, print what came back, write nothing")
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch and parse, print the curve, write nothing")
    ap.add_argument("--env-file", default=DEFAULT_ENV_FILE)
    args = ap.parse_args()

    token = load_token(args.env_file)
    if not token:
        log(f"no ENTSO-E token installed ({args.env_file}) — skipping, nothing to do. "
            f"Install one with scripts/set_entsoe_token.sh")
        return 0

    zones = args.zone or sorted(ZONES)
    # A day-ahead curve for "today and tomorrow": one hour of slack behind us so
    # the current hour is always covered, ~48h ahead to catch tomorrow once it
    # publishes. ENTSO-E simply returns less if less has been published.
    now = datetime.now(timezone.utc)
    period_start = (now - timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    period_end = period_start + timedelta(hours=49)

    failures = 0
    total = 0
    for zone in zones:
        try:
            xml_text = fetch_xml(token, zone, period_start, period_end)
            hourly = to_hourly(parse_prices(xml_text))
        except RuntimeError as exc:
            log(f"{zone}: FAILED — {exc}")
            failures += 1
            continue

        if not hourly:
            log(f"{zone}: no price points in the response (nothing published yet?)")
            continue

        first, last = min(hourly), max(hourly)
        cheapest = min(hourly, key=hourly.get)
        log(f"{zone}: {len(hourly)} hours {first:%Y-%m-%d %H:%M}Z → {last:%Y-%m-%d %H:%M}Z, "
            f"now-ish {hourly[first] / 1000:.4f} €/kWh, "
            f"cheapest {hourly[cheapest] / 1000:.4f} €/kWh at {cheapest:%H:%M}Z")

        if args.check or args.dry_run:
            if args.dry_run:
                for ts in sorted(hourly):
                    print(f"    {ts:%Y-%m-%d %H:%M}Z  {hourly[ts]:>10.2f} €/MWh  "
                          f"{hourly[ts] / 1000:>8.4f} €/kWh")
            continue

        total += upsert(zone, hourly)

    if args.check or args.dry_run:
        log("check complete — no database writes were made")
        return 1 if failures else 0

    if total:
        prune()
        counted = run_psql(
            "SELECT bidding_zone, count(*), min(ts_start), max(ts_start) "
            "FROM energy_prices GROUP BY 1 ORDER BY 1;\n"
        )
        log(f"wrote/updated {total} hourly rows")
        for line in counted.strip().splitlines():
            log(f"  db | {line.strip()}")

    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
