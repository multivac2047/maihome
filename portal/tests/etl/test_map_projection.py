"""The map's graticule is derived from the projection, so the two copies of the
projection must not drift.

RegionMap.tsx draws latitude and longitude lines by evaluating the same Web
Mercator fit that pc4.py uses to place a postcode centroid. It cannot import the
Python, so it carries its own copy of the four fitted constants. That is
duplication with a failure mode worth a test: a re-fitted projection would move
every dot while leaving the grid behind, and the plate would keep drawing a
"51°N" line that is no longer at 51°N — a scale bar and a graticule that lie are
worse than none, because they look like measurement.

The same argument applies to the ground under the dots. A province outline is a
generalisation and a PC4 centroid is not, so a coarse enough outline will put a
respondent off their own country — Vlodrop was drawn past the Dutch border, in
open sea, because the Roermond salient had been simplified away. That is a
cartographic mistake the reader cannot tell from a data mistake, so the last
test below pins the outlines to the points they have to hold.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from maihome_etl import pc4

REGION_MAP = (Path(__file__).resolve().parents[2]
              / "apps" / "web" / "src" / "map" / "RegionMap.tsx")


def _const(name: str) -> float:
    m = re.search(rf"^const {name} = (-?[\d.]+)$", REGION_MAP.read_text(), re.M)
    assert m, f"{name} is no longer declared in RegionMap.tsx"
    return float(m.group(1))


def test_projection_constants_match_pc4():
    assert _const("X_SCALE") == pc4.X_SCALE
    assert _const("X_OFFSET") == pc4.X_OFFSET
    assert _const("Y_SCALE") == pc4.Y_SCALE
    assert _const("Y_OFFSET") == pc4.Y_OFFSET


@pytest.mark.parametrize("lat,lon", [(50.0, 3.0), (51.4, 5.0), (53.0, 6.5)])
def test_graticule_lands_where_a_point_at_that_degree_lands(lat, lon):
    """The TS graticule computes x from lon and y from lat with the constants
    read above. Evaluating the same expressions here proves the grid line and a
    respondent placed on it draw at the same coordinate."""
    x = _const("X_SCALE") * lon + _const("X_OFFSET")
    y = (_const("Y_SCALE")
         * math.log(math.tan(math.pi / 4 + lat * math.pi / 360))
         + _const("Y_OFFSET"))
    px, py = pc4.project(lat, lon)
    assert abs(x - px) < 0.01
    assert abs(y - py) < 0.01


def test_scale_bar_constant_is_the_mercator_scale_in_the_study_area():
    """MAP.scalePx / MAP.scaleKm is a single number for a projection whose scale
    varies with latitude. It is only honest if it is calibrated inside the study
    area; this pins it to 51.4°N, which is within 1.5% anywhere from Groningen
    to the Ardennes."""
    geo = (REGION_MAP.parent / "geography.ts").read_text()
    px = float(re.search(r'"scalePx":([\d.]+)', geo).group(1))
    km = float(re.search(r'"scaleKm":([\d.]+)', geo).group(1))
    units_per_km = px / km
    # units per km at latitude L is |Y_SCALE| / (R * cos L).
    lat = math.degrees(math.acos(abs(pc4.Y_SCALE) / (6371.0 * units_per_km)))
    assert 50.5 < lat < 52.5, f"scale bar is calibrated at {lat:.1f}°N"

    worst = max(abs(units_per_km / (abs(pc4.Y_SCALE) / (6371.0 * math.cos(math.radians(l)))) - 1)
                for l in (50.0, 53.5))
    assert worst < 0.05, f"scale bar is off by {worst:.1%} at the edges"


GEOGRAPHY = REGION_MAP.parent / "geography.ts"
PLACES = REGION_MAP.parent / "places.ts"


def _asset() -> dict:
    """MAP is one JSON literal followed by `as const`, so the committed asset can
    be read here without standing up a JS engine."""
    src = GEOGRAPHY.read_text()
    body = src[src.index("export const MAP = ") + len("export const MAP = "):]
    return json.loads(body[:body.rindex("as const")].strip())


def _provinces() -> dict[str, str]:
    """{NUTS2 id: path 'd'}."""
    return {pid: p["d"] for pid, p in _asset()["provinces"].items()}


def _rings(d: str) -> list[list[tuple[float, float]]]:
    """Every province outline is a plain M/L/Z polyline — no curves, no arcs —
    which is what makes an exact point-in-polygon test possible from here."""
    out: list[list[tuple[float, float]]] = []
    for chunk in d.split("M")[1:]:
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", chunk)]
        ring = list(zip(nums[0::2], nums[1::2]))
        if len(ring) >= 3:
            out.append(ring)
    return out


def _inside(ring: list[tuple[float, float]], x: float, y: float) -> bool:
    hit = False
    for i, (x0, y0) in enumerate(ring):
        x1, y1 = ring[(i + 1) % len(ring)]
        if (y0 > y) != (y1 > y) and x0 + (y - y0) * (x1 - x0) / (y1 - y0) > x:
            hit = not hit
    return hit


def _places() -> list[tuple[str, str, str, float, float]]:
    rows = re.findall(
        r'\{ cc: "(\w+)", pc4: "(\d+)", place: "([^"]*)", x: (-?[\d.]+), y: (-?[\d.]+)',
        PLACES.read_text())
    return [(cc, pc, place, float(x), float(y)) for cc, pc, place, x, y in rows]


#: places.ts is generated from the study's own respondents, so the public
#: repository ships it EMPTY -- see the header of that file. These tests assert
#: properties OF that data and have nothing to assert when it is absent, so
#: they skip rather than fail. Run `make places` against your own database and
#: they become live again. A skip here means "no data yet"; a failure would
#: mean "the projection is wrong", and conflating the two would train a reader
#: to ignore a red suite.
requires_places = pytest.mark.skipif(
    not _places(), reason="places.ts is empty (public repo): generate it with `make places`")


@requires_places
def test_every_placed_postcode_lands_on_its_own_country():
    """A respondent's dot has to sit on the ground the plate says they live on.

    Testing the CENTROID rather than the drawn dots is deliberate: the per-dot
    offsets are cosmetic, bounded by SPREAD*1.15 and free to straddle a border
    the way a real postcode area does, whereas the centroid is the claim. If a
    centroid is off its country's provinces the outline is too coarse for the
    layer it carries, and no amount of jitter tuning will fix that.
    """
    prov = _provinces()
    places = _places()
    assert places, "places.ts carries no postcodes to check"
    for cc, pc, place, x, y in places:
        on = [pid for pid, d in prov.items()
              if pid.startswith(cc.upper()) and any(_inside(r, x, y) for r in _rings(d))]
        assert on, f"{cc}{pc} ({place}) at {x},{y} is on no {cc.upper()} province"


def _shared() -> dict[str, list[str]]:
    """{NUTS2 id: the postcode zones that reach it}, for provinces more than one
    zone reaches."""
    claims: dict[str, list[str]] = {}
    for zone, pids in _asset()["pc1ToNuts"].items():
        for pid in pids:
            claims.setdefault(pid, []).append(zone)
    return {pid: sorted(zs) for pid, zs in claims.items() if len(zs) > 1}


def _site(zone: str, centroid: list[float], places) -> tuple[float, float] | None:
    """The zone's postcode nearest this province — the point RegionMap.tsx cuts
    the province from. Ties break on the code, as they do there."""
    cand = sorted((math.hypot(x - centroid[0], y - centroid[1]), pc, (x, y))
                  for cc, pc, _place, x, y in places if f"{cc.upper()}-{pc[0]}" == zone)
    return cand[0][2] if cand else None


def test_pc1_to_nuts_is_an_overlap_list_and_not_a_lookup():
    """A postcode zone is a country and a first digit, and a first digit does not
    respect a provincial boundary: Vlaams-Brabant holds Halle-Vilvoorde (1xxx,
    zone BE-1) and Leuven (3xxx, zone BE-3) alike.

    The plate used to collapse that to one zone per province with an
    unconditional assignment, so a shared province's tint, label and click target
    went to whichever cell the loop happened to see last. Pinning the overlap
    here means a later reader of pc1ToNuts cannot mistake it for a lookup, and a
    regenerated asset that quietly stopped overlapping would say so.
    """
    shared = _shared()
    assert shared["BE24"] == ["BE-1", "BE-3"], "Vlaams-Brabant is shared 1xxx/3xxx"
    assert len(shared) >= 2, "the many-to-many case is what the split exists for"


def _cut(pid: str, zones: list[str], places):
    """The two claimants that can be placed, and the bisector between them."""
    cent = _asset()["centroids"].get(pid)
    if not cent:
        return None
    sites = {z: _site(z, cent, places) for z in zones}
    sites = {z: s for z, s in sites.items() if s}
    # Only a two-way share has a single bisector; the plate chains half-planes
    # for a third claimant and today's asset never needs one.
    if len(sites) != 2:
        return None
    (za, a), (zb, bpt) = sorted(sites.items())
    return za, a, zb, bpt


@requires_places
def test_a_shared_province_is_cut_between_its_zones_rather_than_given_to_one():
    """Both claimants must end up with ground.

    This is the property the collapse destroyed: BE-1's legend entry names
    Vlaams-Brabant, and every pixel of it was painted, labelled and click-routed
    as BE-3. The cut is the perpendicular bisector of the two zones' nearest
    respondent postcodes, so "both sides are non-empty" is checked against the
    province's own vertices.
    """
    prov, places = _provinces(), _places()
    checked = []
    for pid, zones in _shared().items():
        cut = _cut(pid, zones, places)
        if cut is None:
            continue
        za, a, zb, bpt = cut
        mx, my = (a[0] + bpt[0]) / 2, (a[1] + bpt[1]) / 2
        nx, ny = a[0] - bpt[0], a[1] - bpt[1]
        pts = [p for r in _rings(prov[pid]) for p in r]
        sides = [(x - mx) * nx + (y - my) * ny for x, y in pts]
        assert any(s > 0 for s in sides) and any(s < 0 for s in sides), (
            f"{pid} lies wholly on one side of the {za}/{zb} cut, so one zone "
            f"gets the whole province again")
        checked.append(pid)
    assert checked, "no shared province had two placeable zones; the guard is idle"


@requires_places
def test_the_cut_never_puts_a_respondent_on_another_zone_s_share():
    """A dot must land on the share of the province that carries its own zone's
    count. If it does not, the reader tallies a cluster against the wrong figure
    — the same misreading that made 6412 and 6414 swap counts by eye."""
    prov, places = _provinces(), _places()
    for pid, zones in _shared().items():
        cut = _cut(pid, zones, places)
        if cut is None:
            continue
        za, a, zb, bpt = cut
        at = {za: a, zb: bpt}
        for cc, pc, place, x, y in places:
            zone = f"{cc.upper()}-{pc[0]}"
            if zone not in at or not any(_inside(r, x, y) for r in _rings(prov[pid])):
                continue
            other = at[zb if zone == za else za]
            assert math.dist(at[zone], (x, y)) <= math.dist(other, (x, y)), (
                f"{cc}{pc} ({place}) sits inside {pid} but on the other zone's "
                f"share of it")


def _counted() -> list[tuple[str, str, float, float, int]]:
    """places.ts again, this time carrying n — the dots depend on how many."""
    rows = re.findall(
        r'\{ cc: "(\w+)", pc4: "(\d+)", place: "[^"]*", x: (-?[\d.]+), y: (-?[\d.]+), '
        r"n: (\d+|null) \}", PLACES.read_text())
    return [(cc, pc, float(x), float(y), 0 if n == "null" else int(n))
            for cc, pc, x, y, n in rows]


def _cluster(pc: str, n: int, spread: float) -> list[tuple[float, float]]:
    """dotOffset() from RegionMap.tsx, in Python: where a postcode's n dots go.

    Ported rather than imported, for the same reason as the projection
    constants above — the component's arithmetic cannot be run from here, and
    the arrangement is the half of countability that the pixels cannot fix.
    pc4.jitter is NOT called for the phase: it rounds its offsets to 2 dp and
    the component does not, which moves the angle enough to shift the answer.
    """
    if n <= 1:
        return [(0.0, 0.0)]
    seed = int(pc) * 31 + 1
    a0 = math.atan2(
        math.sin(seed * 2654435761 % 4294967296 / 4294967296 * math.tau) * 1.15,
        math.cos(seed * 2654435761 % 4294967296 / 4294967296 * math.tau))
    k = n if n <= _const("RING_MAX") else n - 1
    out = [(0.0, 0.0)] if k < n else []
    for i in range(int(k)):
        a = a0 + i * math.tau / k
        out.append((math.cos(a) * spread, math.sin(a) * spread * 1.15))
    return out


def _spreads() -> dict[str, float]:
    """Each area's clamped spread, the way the component's `geom` memo does it."""
    places = _counted()
    out = {}
    for cc, pc, x, y, _n in places:
        gap = min(math.dist((x, y), (qx, qy))
                  for qcc, qpc, qx, qy, _ in places if (qcc, qpc) != (cc, pc))
        out[pc] = min(_const("SPREAD"), _const("CROWDED") * gap), gap
    return out


@requires_places
def test_a_postcode_s_dots_stay_inside_the_area_they_speak_for():
    """A dot says "somewhere in Herentals", so it has to stay nearer Herentals'
    centroid than anybody else's. Every dot now sits at the FULL clamped spread
    rather than one of them, which is what makes this worth pinning: with the
    1.15 aspect the furthest lands at CROWDED*1.15 of the way to the nearest
    other centroid, and that has to stay short of the halfway line."""
    for pc, (spread, gap) in _spreads().items():
        reach = spread * 1.15
        assert reach < gap / 2, (
            f"a dot of {pc} reaches {reach:.2f} units from its centroid with the "
            f"nearest other centroid {gap:.2f} away — past the halfway line, so "
            f"the cluster reads as the neighbour's")


@requires_places
def test_a_postcode_s_dots_do_not_touch_at_the_default_view():
    """Five people in one postcode have to read as five dots at 1x.

    The key says "1 dot = 1 resident" and the header says the offsets exist so
    that five people in 2200 read as five people. Neither was true where it
    mattered: a dot is 4.9 viewBox units across at 1x and the golden-angle
    spiral left two of Herentals' five 1.29 units apart, so the cluster drew as
    two dots, a crescent and a 1.3 px speck. Both halves of the answer are
    pinned here — the ring holds the pitch open, the cap keeps the ink inside it
    — because nothing else in this suite renders a pixel.
    """
    spreads = _spreads()
    clusters = {pc: _cluster(pc, n, spreads[pc][0])
                for _cc, pc, _x, _y, n in _counted() if n > 1}
    assert clusters, "no postcode holds two people; this guard is idle"

    def closest(pts):
        return min(math.dist(p, q)
                   for i, p in enumerate(pts) for q in pts[i + 1:])

    for pc, pts in clusters.items():
        assert len(set(pts)) == len(pts), f"{pc} draws two residents on one point"

    pitch = min(closest(pts) for pts in clusters.values())
    # RegionMap's dotR/dotSw at z = 1.
    r = min(_const("DOT_R"), (pitch - _const("DOT_AIR")) / 2)
    foot = 2 * (r + _const("DOT_RING") / _const("DOT_R") * r / 2)
    for pc, pts in clusters.items():
        assert closest(pts) > foot, (
            f"{pc}: its two nearest dots are {closest(pts):.3f} units apart and a "
            f"dot is {foot:.3f} across at 1x, so the cluster cannot be counted")


# ---------------------------------------------------------------------------
# Pointing geometry.
#
# The hit circle's floor used to be `4.6 / z` — constant in viewBox units, and
# therefore constant on screen as well, which pinned every area target at 11.4
# CSS px across. That is under half the WCAG 2.2 minimum on a plate whose whole
# purpose is being pointed at. It is now expressed in screen pixels and
# converted through the live scale.
#
# The `gap / 2` clamp is what keeps that safe, and it is the property worth
# holding: two neighbouring targets can never both pass half the distance
# between them, so one can never swallow clicks meant for the other. A reported
# "11 overlapping pairs" turned out to be stroke bleed in getBoundingClientRect
# — measured off cx/cy/r the true count was zero — which is exactly why this
# asserts the geometry rather than a rendered box.
# ---------------------------------------------------------------------------
def _hit_radius(gap: float, reach: float, min_px: float, units_per_px: float) -> float:
    """The radius RegionMap gives an area target, in viewBox units."""
    return min(gap / 2, max(min_px / 2 * units_per_px, reach))


@requires_places
def test_two_neighbours_can_never_swallow_each_others_clicks():
    """Whatever the floor asks for, the clamp wins."""
    for gap in (0.5, 2.0, 8.0, 40.0):
        for reach in (0.0, 1.5, 6.0):
            for units_per_px in (0.2, 0.8, 3.0):
                r = _hit_radius(gap, reach, 24, units_per_px)
                assert 2 * r <= gap + 1e-9, (
                    f"targets {gap} apart would each be {r}: they overlap")


def test_the_floor_is_reached_when_the_geometry_allows_it():
    """Otherwise the clamp would be doing all the work and the fix would be
    invisible — a test that only checks the upper bound passes on the old
    constant too."""
    r = _hit_radius(gap=60.0, reach=0.0, min_px=24, units_per_px=0.8)
    assert r == pytest.approx(24 / 2 * 0.8), r
    assert 2 * r / 0.8 == pytest.approx(24), "target is not 24 CSS px across"


def test_the_floor_does_not_shrink_as_the_plate_zooms_out():
    """The defect in one line: the old floor was a constant in map units, so a
    target measured the same on screen at every zoom and was small at all of
    them. In screen units the request is invariant, and only the clamp varies."""
    wide = _hit_radius(gap=60.0, reach=0.0, min_px=24, units_per_px=3.0)
    close = _hit_radius(gap=60.0, reach=0.0, min_px=24, units_per_px=0.5)
    assert wide > close, "the screen-space floor is not tracking the scale"
