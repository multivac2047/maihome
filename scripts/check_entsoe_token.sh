#!/usr/bin/env bash
# check_entsoe_token.sh — prove an ENTSO-E Transparency Platform token works,
# and show the day-ahead price the bot would report right now.
#
# Usage:  ./scripts/check_entsoe_token.sh <YOUR-ENTSOE-TOKEN>
#
# Exit codes: 0 = token works, 1 = token rejected / no data, 2 = network error.
# The token is passed as an argument and is never written to disk.
#
# Parsing matches the n8n "Build Context" node exactly. Three things a naive
# parser gets wrong, verified against live NL/BE data on 2026-08-12:
#   1. resolution is PT15M — EU day-ahead settles in 15-minute MTUs, not hours
#   2. one response holds several <Period> blocks, each restarting <position> at 1
#   3. A44 uses implicit repetition — a missing position repeats the prior price

set -uo pipefail

TOKEN="${1:-}"
if [ -z "$TOKEN" ]; then
  echo "usage: $0 <ENTSOE_TOKEN>" >&2
  exit 2
fi

START="$(date -u +%Y%m%d)0000"
END="$(date -u -d 'tomorrow' +%Y%m%d)0000"

check_zone() {
  local label="$1" eic="$2"
  local url="https://web-api.tp.entsoe.eu/api?securityToken=${TOKEN}&documentType=A44"
  url="${url}&in_Domain=${eic}&out_Domain=${eic}&periodStart=${START}&periodEnd=${END}"

  local body curl_rc
  body="$(curl -sS --max-time 60 --retry 2 --retry-delay 3 "$url" 2>&1)"
  curl_rc=$?

  if [ "$curl_rc" -ne 0 ]; then
    # A timeout or DNS failure says nothing about the token — report it as such
    # rather than blaming the key. ENTSO-E throttles rapid repeat requests.
    printf '  %-12s NETWORK ERROR (curl %d) — %s\n' "$label" "$curl_rc" \
      "$(printf '%s' "$body" | head -1)"
    return 2
  fi

  if printf '%s' "$body" | grep -q 'Acknowledgement_MarketDocument'; then
    local reason
    reason="$(printf '%s' "$body" | grep -oP '(?<=<text>)[^<]+' | head -1)"
    printf '  %-12s REJECTED — %s\n' "$label" "${reason:-unknown reason}"
    return 1
  fi

  if ! printf '%s' "$body" | grep -q 'price.amount'; then
    printf '  %-12s no price data returned\n' "$label"
    return 1
  fi

  printf '%s' "$body" | LABEL="$label" python3 -c '
import sys, os, re, datetime

RES_MIN = {"PT15M": 15, "PT30M": 30, "PT60M": 60, "PT1H": 60, "P1D": 1440}
raw = sys.stdin.read()
label = os.environ["LABEL"]
now = datetime.datetime.now(datetime.timezone.utc)

def ts(s):
    return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%MZ").replace(
        tzinfo=datetime.timezone.utc)

for blk in re.findall(r"<Period>(.*?)</Period>", raw, re.S):
    ms = re.search(r"<start>([^<]+)</start>", blk)
    me = re.search(r"<end>([^<]+)</end>", blk)
    mr = re.search(r"<resolution>([^<]+)</resolution>", blk)
    if not (ms and me and mr):
        continue
    res = RES_MIN.get(mr.group(1))
    if not res:
        continue
    t0, t1 = ts(ms.group(1)), ts(me.group(1))
    if not (t0 <= now < t1):
        continue
    pts = {int(p): float(v) for p, v in re.findall(
        r"<position>(\d+)</position>\s*<price\.amount>(-?[\d.]+)</price\.amount>", blk)}
    n = int((t1 - t0).total_seconds() // 60 // res)
    slots, last = [], None
    for k in range(1, n + 1):
        if k in pts:
            last = pts[k]
        if last is not None:
            slots.append(last)
    if not slots:
        continue
    idx = int((now - t0).total_seconds() // 60 // res)
    if not (0 <= idx < len(slots)):
        continue
    lo, hi = min(slots), max(slots)
    cheap = t0 + datetime.timedelta(minutes=slots.index(lo) * res)
    print(f"  {label:<12} OK — now EUR {slots[idx]/1000:.4f}/kWh; "
          f"today EUR {lo/1000:.4f} to {hi/1000:.4f}; "
          f"cheapest {cheap:%H:%M}Z; {len(slots)} x {res}min slots")
    sys.exit(0)

print(f"  {label:<12} data returned but no period covers now")
sys.exit(1)
'
}

echo "ENTSO-E day-ahead check  ($START -> $END UTC)"
rc=0
check_zone "Netherlands" "10YNL----------L" || rc=$?
check_zone "Belgium"     "10YBE----------2" || { r2=$?; [ "$r2" -gt "$rc" ] && rc=$r2; }

echo
case "$rc" in
  0) echo "Token works. It belongs in n8n as a Query Auth credential:"
     echo "  http://127.0.0.1:5678 -> Credentials -> 'ENTSO-E API token'"
     echo "  Name = securityToken   Value = <the token>" ;;
  2) echo "Could not reach ENTSO-E — this says nothing about your token."
     echo "ENTSO-E throttles rapid repeat calls; wait a minute and re-run." ;;
  *) echo "Token was rejected or returned no data."
     echo "New tokens can take a few hours to activate after ENTSO-E emails you." ;;
esac
exit "$rc"
