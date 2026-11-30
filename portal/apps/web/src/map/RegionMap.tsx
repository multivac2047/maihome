/* The plate. A province choropleth, one dot per resident at their postcode, and
 * a two-axis selection: region, and the set of postcode areas an association
 * actually holds stock in.
 *
 * ABOUT THE DOTS — this changed, and the change matters.
 *
 * They used to be a dot-density rendering: n pseudo-random points scattered
 * anywhere inside the PROVINCE, which put a Heerlen resident in the Ardennes.
 * They are now one dot per resident at the centroid of their four-digit
 * postcode, which is the granularity the study collected and the granularity
 * consent was given at. Three properties keep that safe, and all three matter:
 *
 *   1. A PC4 CENTROID IS NOT AN ADDRESS. It is the middle of a whole postcode
 *      area — a few thousand households — so the dot says "somewhere in
 *      Herentals". Reading it as a house is a misreading the plate must not
 *      invite, which is why dots are drawn at area scale and never as pins, and
 *      why the caption says so in both languages.
 *   2. The number of dots is the PUBLISHED count, so it makes exactly the same
 *      claim as the figure beside it. Under the association profile an area
 *      below K_CELL carries n === null and gets NO dots — it is drawn as a
 *      withheld marker instead, so its absence is visible rather than silent.
 *   3. The offsets that separate co-located dots are deterministic and cosmetic.
 *      They never move between renders and they carry no information: their only
 *      job is that five people in one area read as five people.
 *
 * ABOUT THE VOCABULARY. `places` is every postcode in the build, not the ones
 * the current selection touches. Emitting only the touched ones would make the
 * key set equal the support set — the zero-omission oracle that re-identified
 * six respondents here once already. The server holds that line; this component
 * must not undo it by hiding empty places.
 */
import { Fragment, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Cell } from '../api/types'
import { MAP } from './geography'
import { PLACES, PLACES_REGION_ONLY, PLACES_UNPLACED } from './places'
import { assertPublishable } from '../charts/assertPublishable'
import { useExact, useNum } from '../api/precision'
import { LockIcon } from '../components/icons'

const OTHER = 'OTHER'
const PC1: Record<string, readonly string[]> = MAP.pc1ToNuts as any
const PROV: Record<string, { d: string; name: string }> = MAP.provinces as any
const CENT: Record<string, readonly [number, number]> = MAP.centroids as any
/** x, y, rank, Dutch name. */
type City = readonly [number, number, number, string]
const CITIES: Record<string, City> = MAP.cities as any

/* What the province LAYER prints, which is not what the province is called.
 *
 * The names in geography.ts are the Eurostat NUTS2 strings, and those are
 * administrative identifiers: most of the Belgian ones carry a 'Prov. ' prefix
 * that says nothing on a map, and BE10's is the full bilingual 'Région de
 * Bruxelles-Capitale/ Brussels Hoofdstedelijk Gewest' — 113 viewBox units at
 * 2x, more than half the visible window, running off the left edge of the
 * drawing and printing through Vlaams-Brabant. Stripping the prefix with a
 * regex fixed the provinces that had one and left that one untouched.
 *
 * The full name is still what the tooltip, the legend and the aria-label say,
 * because there it has room and it is the name a reader can look up. Only the
 * label inside the drawing is shortened, and only because the drawing is where
 * space is scarce.
 *
 * Kept here rather than added to geography.ts: that file is generated, so a
 * hand-written field in it would be lost the next time it is regenerated. */
const PROV_LABEL: Record<string, string> = {
  BE10: 'Brussel',
  BE21: 'Antwerpen',
  BE22: 'Limburg (BE)',
  BE23: 'Oost-Vlaanderen',
  BE24: 'Vlaams-Brabant',
  BE25: 'West-Vlaanderen',
  BE31: 'Brabant Wallon',
  BE32: 'Hainaut',
  BE33: 'Liège',
  BE34: 'Luxembourg (BE)',
  BE35: 'Namur',
}
/* The Dutch provinces need no shortening, and a province the asset gains later
   should still get a name — the prefix strip is the fallback, not the rule. */
const provLabel = (pid: string) =>
  PROV_LABEL[pid] ?? PROV[pid].name.replace(/^Prov\. /, '')

/** Everything the map needs about a postcode area. Both the generated asset in
 *  places.ts and the API's `places` payload satisfy this. */
export interface MapPlace {
  cc: string
  pc4: string
  place: string
  x: number
  y: number
  /** Residents here, or null when the profile withholds a count this small. */
  n: number | null
}

const MIN_Z = 1
/* 8x puts about 37 km across the stage — Heerlen, Kerkrade and Oirsbeek in one
   view with their names on. Further in is not honest: the province outlines are
   Natural Earth 50m simplified to a couple of dozen vertices each, so past this
   the coastline is visibly a polygon.

   Nothing retires an outline. Past Z_CLOSE the province layer takes .is-receded
   — 42% opacity and a thinner stroke — and the province NAMES drop out, but the
   paths are still drawn, and .map__land and .map__context, which carry the
   coastline itself, are drawn at full weight at every zoom. Two separate things
   keep 8x tolerable and neither is a retirement: non-scaling-stroke, so the
   coast stays the same screen weight instead of growing into a nine-pixel band,
   and the recede, which stops the outline competing with the postcode layer.
   The straight segments are still there; they are just quiet. That is the
   reason for a ceiling here rather than a reason to raise it. */
const MAX_Z = 8

/* Level-of-detail thresholds, named so the intent survives tuning. Three
   thresholds, so four bands, and it is worth writing all four out because the
   only things these rules ever REMOVE are labels and badges:
     < 1.8  one landmass, the four largest cities, region totals.
     >= 1.8 second-rank cities and province names appear; graticule lines on.
     >= 2.4 postcode areas and their names carry the view; the region badges go
            away and the city layer goes quiet; graticule readings on.
     >= 4.0 the provinces recede to a wash — .is-receded, 42% opacity and a
            thinner stroke — and lose their names. The paths stay drawn, as do
            .map__land and .map__context beneath them. */
const Z_PROVINCE = 1.8
const Z_PLACE = 2.4
const Z_CLOSE = 4.0

/* Ground scale. MAP.scalePx / MAP.scaleKm is 1.358 viewBox units per km, which
   is the Mercator scale at 51.4°N — the middle of the study area, and within
   1.5% anywhere in it. The bar picks a round distance near a quarter of the
   visible width, so it stays between 13% and 24% of the stage at every zoom.
   The old bar was a fixed 50 km: at 6x it was wider than the visible map. */
/* ONE constant for the whole canvas, and that is a deliberate approximation
   rather than an oversight. In a Web Mercator the ground distance per unit
   varies with cos(latitude), so a single figure is exact at one parallel and
   slightly wrong everywhere else.

   Measured, using the inverse of the fit in pc4.py: the study area spans about
   50.3°N to 51.2°N, over which the scale varies by 2.0%. On a 50 km bar that is
   1 km — under the width of the bar's own end caps, and far under the error a
   reader makes eyeballing a distance against it.

   Correcting it would mean re-deriving the bar from the view's centre latitude
   on every pan, and MAP.scalePx does not record which parallel it was
   calibrated at, so the correction would rest on an assumed reference. A 2%
   approximation that is written down beats a 2% approximation dressed as
   precision. If the map ever extends beyond the Low Countries this stops being
   true and the bar must follow the centre latitude. */
const UNITS_PER_KM = (MAP.scalePx as number) / (MAP.scaleKm as number)
const NICE_KM = [1, 2, 5, 10, 20, 50, 100, 200]

function scaleFor(vw: number): { km: number; len: number } {
  const target = (vw / UNITS_PER_KM) * 0.26
  let km = NICE_KM[0]
  for (const k of NICE_KM) if (k <= target) km = k
  return { km, len: km * UNITS_PER_KM }
}

/* The graticule, derived from the projection rather than drawn by eye.
   pc4.py fits x = 94.298062·lon − 273.7763 and y = −5398.473608·mercator(lat) +
   6001.7771 against eleven cities already in geography.ts, worst residual
   0.81px. Repeating the two constants here is duplication, so
   tests/etl/test_map_projection.py reads them back out of this file and fails
   if they ever drift from pc4.py. */
const X_SCALE = 94.298062
const X_OFFSET = -273.7763
const Y_SCALE = -5398.473608
const Y_OFFSET = 6001.7771

const yOfLat = (lat: number) =>
  Y_SCALE * Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) + Y_OFFSET
const xOfLon = (lon: number) => X_SCALE * lon + X_OFFSET
const lonOfX = (x: number) => (x - X_OFFSET) / X_SCALE
const latOfY = (y: number) =>
  (360 / Math.PI) * Math.atan(Math.exp((y - Y_OFFSET) / Y_SCALE)) - 90

/* Degree spacing for the visible window. One degree is right for the country
   view and useless at city zoom, where a 37 km window holds a third of one —
   the grid would be a single line, or none. Pick the coarsest step that still
   puts two and a half lines across the window, so the graticule densifies as
   you go in and stays the same weight on screen. */
const GRAT_STEPS = [1, 0.5, 0.25, 0.1]
function gratStep(spanDeg: number): number {
  for (const s of GRAT_STEPS) if (spanDeg / s >= 2.5) return s
  return GRAT_STEPS[GRAT_STEPS.length - 1]
}
const gratFmt = (v: number, step: number, suffix: string) =>
  `${v.toFixed(step >= 1 ? 0 : step >= 0.25 ? 2 : 1).replace(/\.?0+$/, '')}°${suffix}`

function ticks(lo: number, hi: number, step: number): number[] {
  const out: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step)
    out.push(Math.round(v / step) * step)
  return out
}

/* Where each resident's dot sits inside their postcode area.
 *
 * pc4.jitter(), ported verbatim below, gives every area its own phase — so no
 * two clusters rhyme and none of them looks aligned to a grid. It does NOT
 * place the individual dots: seeded per person it returns points from a uniform
 * disk, and the five seeds for postcode 2200 come out 0.14 viewBox units apart,
 * which is a tenth of a pixel at maximum zoom. A cluster you cannot count is
 * the same failure as a single dot.
 *
 * So the n dots go on a RING of radius SPREAD, evenly spaced, starting at that
 * phase. They used to go on a golden-angle spiral, on the belief that the
 * spiral is "the arrangement that keeps n points furthest apart for any n". It
 * is not. A sunflower spreads points evenly over the AREA of a disc, which is
 * what a dot-density rendering of a large region wants and exactly the wrong
 * thing for a handful of points somebody has to count: it puts one dot on the
 * centroid and the next at half the radius, so the closest pair on the plate is
 * a pair the arrangement itself created. At n=5 it separated dots by 0.52 of
 * the spread where a ring separates them by 1.18 — which is the known optimum
 * for five points in a disc, as the ring is for every n up to eight, and within
 * 4% of it to ten. Measured on this build, postcode 2200 goes from 1.29 viewBox
 * units between its nearest two residents to 2.93.
 *
 * Past six a ring alone starts to lose to the interior, so the surplus goes to
 * the middle. Nothing here is near that: the largest postcode holds five.
 *
 * SPREAD is 2.6 units = 1.9 km, smaller than a typical four-digit postcode
 * area. The single-resident case sits exactly on the centroid, because there is
 * nothing to separate it from.
 *
 * 2.6 units was ALSO taken to mean a dot could never wander out of the area it
 * makes a claim about, and that part was untrue. Postcode areas are not all
 * typical: Heerlen 6412 and 6414 are 3.80 units apart, so a full-spread dot of
 * 6412 landed 2.87 units from its own centroid and 1.83 from 6414's — nearer
 * the wrong one, and reading the cluster by eye tallied the two areas' counts
 * backwards. So the spread is clamped per area to CROWDED of the way to the
 * nearest other centroid. With the 1.15 aspect below, the furthest dot then
 * sits at 0.40 of the gap: still on its own side of the halfway line, whatever
 * the ground does. The ring puts EVERY dot of an area at that distance rather
 * than one of them, so that bound now carries the whole cluster — which is why
 * tests/etl/test_map_projection.py holds it. */
const SPREAD = 2.6
const CROWDED = 0.35
/* Where the ring stops holding everybody and the surplus starts going inside
   it. Six is the last n whose optimal packing in a disc is all boundary. */
const RING_MAX = 6

/* WCAG 2.2 target size (minimum). The hit circle grows to this wherever the
   nearest neighbour leaves room for it. */
const HIT_MIN_PX = 24

/* The outer edge of the ink the plate puts on a centroid, before the 1/z: the
   withheld ring's 2.6 plus half its stroke. A resident's dot never exceeds it —
   a quarter unit under at full size, and further under wherever the cap below
   bites — and the name solver rounds up rather than carry two numbers. */
const MARK_R = 2.95

/* HOW BIG A DOT IS DRAWN, and why it is not simply DOT_R/z.
 *
 * A dot is DOT_R of fill inside a DOT_RING halo of background colour, both
 * over z so the mark stands for a person at the same size on screen at every
 * zoom. That is right for the mark and was decided with no reference to the
 * cluster the mark lands in, and at the DEFAULT view it made the plate
 * contradict its own key. A dot is 4.9 units across at 1x; the nearest two
 * residents of postcode 2200 are 2.93 units apart even on the ring above. Each
 * dot painted its halo through the one before it, so five people in Herentals
 * drew as four pieces — two whole dots, a crescent and a speck of 1.3 px² —
 * beside a caption reading 37 / 40 and a key reading "1 dot = 1 resident". The
 * name would have said "Herentals · 5", but names are not up below Z_PLACE:
 * the dots fail exactly where nothing else is speaking.
 *
 * So the dot is capped at half the pitch of the TIGHTEST cluster on the plate,
 * less DOT_AIR of ground that has to stay clear, and it grows back to full size
 * as zoom opens the clusters up — about 2.2x on this build. One cap for the
 * whole plate rather than one per cluster, and that is the point: dots of
 * different sizes make ink stand for something other than people, and sized per
 * cluster the five of Herentals would carry less ink between them than the one
 * of Vlodrop. Uniform dots keep ink proportional to residents, which is the
 * only reading the key licenses.
 *
 * And the cap only applies where it WORKS. It is a legibility rule, and how
 * legible a mark is depends on the screen rather than on the viewBox: the stage
 * is 538 px across a 1280 window, 309 px on a phone and 196 px in the compact
 * copy on a dashboard card, so the same 2.2 units of dot is 2.2 px, 1.4 px and
 * 0.9 px. Below DOT_MIN_INK the mark stops being a dot, and a cluster of
 * smudges is no more countable than a cluster of overlapping dots — the plate
 * would have spent its own subject and bought nothing. So where the cap cannot
 * land above that line the dot keeps its full size, and the zoom, which shrinks
 * nothing and opens every cluster, is what the reader has. */
const DOT_R = 2.45
const DOT_RING = 0.55
const DOT_AIR = 0.7
const DOT_MIN_INK = 1.5
/* The share of the radius that is ink. The halo is centred on the fill's edge,
   so half of it is painted over the disc it surrounds. */
const DOT_INK = 1 - DOT_RING / (2 * DOT_R)

/** pc4.jitter(seed, spread), verbatim. Exact in doubles for seed < 3.39e6;
 *  the seeds below are four-digit postcodes times 31, so ~310k at the top. */
function jitter(seed: number, spread: number): [number, number] {
  const a = (((seed * 2654435761) % 4294967296) / 4294967296) * (Math.PI * 2)
  const r = Math.sqrt(((seed * 40503) % 65536) / 65536) * spread
  return [Math.cos(a) * r, Math.sin(a) * r * 1.15]
}

/* Where a postcode's name may sit, in the order a cartographer tries them:
   above its own dots first, because that is the reading the plate has taught,
   then below, then to either side. There used to be only the first of these,
   so a name whose room was spoken for was simply lost — and, worse, the
   solver did not know the room was spoken for at all.

   The clearance from the centroid is in viewBox units, like the cluster it has
   to clear — scaling it by 1/√z put the name inside its own dots at high zoom,
   where the label glyphs then hid a resident. Only the last few pixels of air
   are screen-constant. Above and below use the full SPREAD, so the air reads
   the same whatever this area's clamped spread came out at; sideways follows
   the area's own cluster, because pushing a lone dot's name a fixed four units
   out puts it nearer the neighbour than the resident it names. */
type Anchor = 'middle' | 'start' | 'end'
interface NamePos { x: number; y: number; anchor: Anchor }

const namePositions = (
  x: number, y: number, z: number, fs: number, reach: number,
): NamePos[] => {
  const side = reach / 1.15 + MARK_R / z + 1
  return [
    { x, y: y - (SPREAD + 1.6) - 4 / z, anchor: 'middle' },
    // The mirror of the first: the box TOP lands where that baseline lands, so
    // the air between name and cluster is the same on both sides.
    { x, y: y + (SPREAD + 1.6) + 4 / z + fs * 1.2, anchor: 'middle' },
    { x: x + side, y: y + fs * 0.42, anchor: 'start' },
    { x: x - side, y: y + fs * 0.42, anchor: 'end' },
  ]
}

/* Boxes in viewBox units are how the name solver reasons about the plate. */
type Box = { x0: number; y0: number; x1: number; y1: number }
const overlaps = (a: Box, b: Box) =>
  a.x1 > b.x0 && a.x0 < b.x1 && a.y1 > b.y0 && a.y0 < b.y1
/** How far a point is from a box; zero inside it. */
const boxDist = (b: Box, x: number, y: number) =>
  Math.hypot(Math.max(b.x0 - x, 0, x - b.x1), Math.max(b.y0 - y, 0, y - b.y1))

/* A text's box, taken from its baseline and its anchor. The numbers are
   measured off the rendered faces rather than guessed: the widest postcode
   name this face draws advances 0.45em per character and its halo covers most
   of the rest of the 0.52 default, while the province style adds .04em of
   letter-spacing on top of the same face. Ascent 1.2em and descent 0.36em are
   within a percent of the real box at every size the plate uses. */
const textBox = (text: string, at: NamePos, fs: number, em = 0.52): Box => {
  const w = text.length * fs * em
  const x0 = at.anchor === 'middle' ? at.x - w / 2 : at.anchor === 'start' ? at.x : at.x - w
  return { x0, y0: at.y - fs * 1.2, x1: x0 + w, y1: at.y + fs * 0.36 }
}

/* Case and diacritics fall away, so the province BE33 and the city label that
   already names the same ground compare equal however each was spelled. */
const fold = (s: string) =>
  s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()

function dotOffset(pc4: string, i: number, n: number, spread: number): [number, number] {
  if (n <= 1) return [0, 0]
  // Only the ANGLE of the jitter is taken, and an angle does not scale, so the
  // area's phase is the same whether or not its spread was clamped.
  const [jx, jy] = jitter(Number(pc4) * 31 + 1, SPREAD)
  const k = n <= RING_MAX ? n : n - 1
  // The odd one out, once the ring is full, and the only dot that ever sits on
  // the centroid in a crowd.
  if (i >= k) return [0, 0]
  const a = Math.atan2(jy, jx) + (i * 2 * Math.PI) / k
  // The 1.15 on y is pc4.jitter's own aspect correction: the projection is
  // Mercator, so a degree of latitude covers more viewBox than a degree of
  // longitude and a circular spread would draw as an ellipse.
  return [Math.cos(a) * spread, Math.sin(a) * spread * 1.15]
}

/* Why the people the map does not draw are not drawn, split the way the Method
   page splits it, because they are two different things and summing them made
   the caption state a falsehood about one of them.

   `region_only` gave a four-digit postcode that resolved to a region but that
   GeoNames has no centroid for. They HAVE a postcode, they ARE in the
   region legend, and only the dot is missing — which is exactly the gap a
   reader sees when Limburg (NL) reads 9 and eight dots land in it. `unplaced`
   gave no postcode at all ('/start', a sentence) and is in no region either.
   Printing both as "3 without a usable postcode" both libelled the first group
   and left the legend discrepancy unexplained, while the Method page in this
   same app was already reporting the split correctly.

   A category with nobody in it says nothing: a build where every postcode
   resolves must not caption itself "0 without a usable postcode". */
function undrawn(regionOnly: number, unplaced: number, nl: boolean): string[] {
  const lines: string[] = []
  if (regionOnly > 0)
    lines.push(nl ? `${regionOnly} zonder centroïde voor die postcode`
                  : `${regionOnly} with no centroid for that postcode`)
  if (unplaced > 0)
    lines.push(nl ? `${unplaced} zonder bruikbare postcode`
                  : `${unplaced} without a usable postcode`)
  return lines
}

/** One postcode zone's claim on a province, and what that zone published. */
interface ProvZone { cell: Cell; n: number; selectable: boolean }

/* Dividing a province two zones both hold postcodes in.
 *
 * The plate has no polygon for a postcode zone — a zone is a country and a
 * first digit, and nobody publishes its outline — so a zone's count is painted
 * onto the provinces it reaches. Where two zones reach the same province, one
 * of them used to take the whole thing on no rule at all. Splitting it down a
 * fixed diagonal would only replace an arbitrary owner with an arbitrary
 * border: a 45° line through Vlaams-Brabant would claim the 1xxx/3xxx boundary
 * runs north-west to south-east, and it does not.
 *
 * So the divide is taken from the respondents themselves. Each claimant stands
 * at its own published postcode nearest this province, and the province is cut
 * along the perpendicular bisector of those points — the ground each zone's
 * people are actually nearer to. For Vlaams-Brabant that puts BE-1 west (its
 * nearest postcode is 1090 Jette) and BE-3 east (3200 Aarschot), which is where
 * 1xxx and 3xxx really lie. It is an INFERRED line, not an administrative one,
 * and the stylesheet draws it dashed to say so.
 *
 * HALF_R only has to exceed the 400x611 viewBox from anywhere inside it. */
const HALF_R = 4000

/** The quad covering every point nearer to `a` than to `b`, as clip geometry. */
function halfPlane(a: readonly [number, number], b: readonly [number, number]): string {
  const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2
  const len = Math.hypot(a[0] - b[0], a[1] - b[1]) || 1
  const nx = (a[0] - b[0]) / len, ny = (a[1] - b[1]) / len
  return ([[-1, 0], [1, 0], [1, 1], [-1, 1]] as const)
    .map(([s, t]) => `${mx + HALF_R * (-ny * s + nx * t)},${my + HALF_R * (nx * s + ny * t)}`)
    .join(' ')
}

type Hover =
  /** `zone` indexes the province's claimants; absent when none claim it. */
  | { kind: 'prov'; id: string; zone?: number }
  | { kind: 'place'; id: string }
  | null

export function RegionMap({
  cells, selected, onSelect,
  places = PLACES, areas = [], onAreas,
  regionVocab,
  compact = false, aside,
}: {
  cells: Cell[]
  selected: string | null
  onSelect: (region: string | null) => void
  /** Every region in the BUILD, from /api/filters, unnarrowed by the selection.
   *  The legend needs it for the same reason the postcode layer needs `places`:
   *  choosing a region makes region_partition unpublishable (it requires two
   *  regions and one is left), `cells` comes back empty, and the legend the
   *  reader just clicked disappears — taking with it the only way to pick a
   *  different region or to deselect from the drawing. A control may not vanish
   *  because it was used. */
  regionVocab?: Record<string, { n: number; publishable: boolean }>
  /** Every postcode in the build. Defaults to the generated build-time asset so
   *  the plate still draws if /api/filters has not answered yet. */
  places?: MapPlace[]
  /** Selected four-digit postcodes. Omitting onAreas makes the layer read-only. */
  areas?: string[]
  onAreas?: (next: string[]) => void
  compact?: boolean
  aside?: React.ReactNode
}) {
  const { i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const num = useNum()
  const exact = useExact()
  const [hover, setHover] = useState<Hover>(null)
  const [view, setView] = useState({ x: 0, y: 0, z: 1 })
  const [query, setQuery] = useState('')
  const drag = useRef<{ x: number; y: number; vx: number; vy: number; moved: number } | null>(null)
  // Set on pointerup and consumed by the next click, because pointerup fires
  // first and clears `drag` before the click handler could read it.
  const dragged = useRef(false)
  const svgRef = useRef<SVGSVGElement>(null)
  /* Clip ids have to be unique per instance — two plates on one page would
     otherwise share the first one's geometry. useId's colons are legal in an
     id but not in a CSS selector, and these are only ever url(#…) references;
     stripping them keeps the ids usable either way. */
  const uid = `ps${useId().replace(/[^a-zA-Z0-9]/g, '')}`

  /* How wide the drawing actually is, in CSS pixels. The dot size below is the
     one decision on the plate that cannot be made in viewBox units alone: it
     asks whether a mark is still legible, and that depends on how big this copy
     of the stage got — the stylesheet caps the compact one at 300 px tall and
     the window sets the rest. Measured rather than assumed, and re-measured on
     resize, because the answer changes when the reader turns their phone. */
  const [stagePx, setStagePx] = useState(0)
  useLayoutEffect(() => {
    const el = svgRef.current
    if (!el) return
    const read = () => setStagePx(el.getBoundingClientRect().width)
    read()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(read)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  /* Which postcode zones claim each province — ALL of them, not the last one
     seen.

     MAP.pc1ToNuts is an overlap list, not a function. A zone is a country plus
     a first digit, and a first digit does not respect a provincial boundary:
     Vlaams-Brabant holds both Halle-Vilvoorde (1xxx, zone BE-1) and Leuven
     (3xxx, zone BE-3), and five of the asset's twenty-three provinces are
     claimed by two zones each. This loop used to collapse that with an unconditional
     assignment, so whichever claimant it saw last took the province's tint, its
     aria-label, its tooltip and its click target outright — and nothing chose
     it but the order the cells arrived in. The result was a province that
     BE-1's own legend entry names, painted and click-routed wholly as BE-3,
     unreachable from BE-1 anywhere on the plate.

     Sorted by zone key on the way out, so the parts a shared province is drawn
     in are indexed the same whatever order the API returns cells in. WHERE each
     claimant's share of the ink goes is settled geometrically below; this is
     only the claim. */
  const { plotted, pooled, provinceOf, max } = useMemo(() => {
    const pub = cells.filter((c) => c.key !== OTHER && assertPublishable(c) && (c.n ?? 0) > 0)
    const map: Record<string, ProvZone[]> = {}
    for (const c of pub) for (const p of PC1[c.key] ?? [])
      (map[p] ??= []).push({ cell: c, n: c.n!, selectable: (c as any).selectable !== false })
    for (const zs of Object.values(map)) zs.sort((a, b) => a.cell.key.localeCompare(b.cell.key))
    return {
      plotted: pub, pooled: cells.find((c) => c.key === OTHER), provinceOf: map,
      max: Math.max(1, ...pub.map((c) => c.n ?? 0)),
    }
  }, [cells])

  /* The pieces each province is actually drawn in, one per claimant, and the
     clip geometry that puts each piece on its own ground. See halfPlane above
     for why the cut is where it is.
     A claimant with no located postcode anywhere cannot be given ground — there
     is nothing to measure the cut from — so a province is only divided between
     the claimants that have one. That leaves the province whole for a zone all
     of whose respondents are region-only, which the caption already reports as
     people the plate is not drawing; inventing a border for them would be worse
     than the collapse this replaced. */
  const { provParts, clipDefs, dividers } = useMemo(() => {
    const clips: { id: string; poly?: string; d?: string; parent?: string }[] = []
    const cuts: { id: string; clipId: string; x1: number; y1: number; x2: number; y2: number }[] = []
    const parts: Record<string, { zone: ProvZone; clipId?: string }[]> = {}

    for (const [pid, zones] of Object.entries(provinceOf)) {
      const c = CENT[pid]
      // Each zone stands at its own published postcode nearest this province.
      // Ties break on the code so two equidistant postcodes cannot swap the cut
      // between builds.
      const sites = !c ? [] : zones.map((z) => {
        let best: MapPlace | undefined, bd = Infinity
        for (const p of places) {
          if (`${p.cc.toUpperCase()}-${p.pc4[0]}` !== z.cell.key) continue
          const d = Math.hypot(p.x - c[0], p.y - c[1])
          if (d < bd || (d === bd && best && p.pc4 < best.pc4)) { bd = d; best = p }
        }
        return best && ([best.x, best.y] as [number, number])
      })
      const live = zones.map((z, i) => ({ z, at: sites[i] }))
                        .filter((e): e is { z: ProvZone; at: [number, number] } => !!e.at)
      if (live.length < 2) {
        const only = live[0]?.z ?? zones[0]
        parts[pid] = only ? [{ zone: only }] : []
        continue
      }

      // A claimant's share is the province intersected with every half-plane
      // that puts it nearer than a rival. Two claimants is one half-plane each;
      // more chain, because a clipPath may itself be clipped.
      parts[pid] = live.map((e, i) => {
        let parent: string | undefined
        live.forEach((o, j) => {
          if (i === j) return
          const id = `${uid}-${pid}-${i}-${j}`
          clips.push({ id, poly: halfPlane(e.at, o.at), parent })
          parent = id
        })
        return { zone: e.z, clipId: parent }
      })

      // The cut itself, drawn only where it is a real edge between two shares:
      // clipped to the province and to the half-planes that neither of the pair
      // is on the wrong side of.
      live.forEach((e, i) => live.forEach((o, j) => {
        if (j <= i) return
        let parent: string | undefined
        live.forEach((m, k) => {
          if (k === i || k === j) return
          const id = `${uid}-${pid}-c${i}${j}-${k}`
          clips.push({ id, poly: halfPlane(e.at, m.at), parent })
          parent = id
        })
        const clipId = `${uid}-${pid}-c${i}${j}`
        clips.push({ id: clipId, d: PROV[pid].d, parent })
        const mx = (e.at[0] + o.at[0]) / 2, my = (e.at[1] + o.at[1]) / 2
        const len = Math.hypot(e.at[0] - o.at[0], e.at[1] - o.at[1]) || 1
        const tx = -(e.at[1] - o.at[1]) / len, ty = (e.at[0] - o.at[0]) / len
        cuts.push({ id: clipId, clipId,
                    x1: mx - tx * HALF_R, y1: my - ty * HALF_R,
                    x2: mx + tx * HALF_R, y2: my + ty * HALF_R })
      }))
    }
    return { provParts: parts, clipDefs: clips, dividers: cuts }
  }, [provinceOf, places, uid])

  /* How much room each area actually has. Every piece of geometry drawn around
     a centroid — the dot cluster, the ring round it, the click target — used to
     be a fixed number of viewBox units, which is only safe while the centroids
     are further apart than those numbers. Heerlen 6412 and 6414 are 3.80 units
     apart, and at that spacing the fixed numbers broke: the 2.6-unit cluster
     crossed the midpoint between the two, and the 4.6-unit target swallowed the
     neighbour's centre outright — so at 1x 6412 could not be picked anywhere on
     the map, and the click meant for it filtered the page to a different
     resident. Measuring the gap once, here, is what lets all three follow the
     ground instead of assuming it. */
  const geom = useMemo(() => {
    const g: Record<string, { spread: number; reach: number; gap: number }> = {}
    for (const p of places) {
      // A lone place has no neighbour to keep clear of, and Infinity is the
      // honest value for that: every Math.min below then falls through to the
      // constant it is guarding.
      let gap = Infinity
      for (const q of places)
        if (q !== p) gap = Math.min(gap, Math.hypot(q.x - p.x, q.y - p.y))
      const spread = Math.min(SPREAD, CROWDED * gap)
      // How far the outermost dot of this area actually gets, aspect included.
      g[`${p.cc}${p.pc4}`] = { spread, gap, reach: (p.n ?? 0) > 1 ? spread * 1.15 : 0 }
    }
    return g
  }, [places])

  /* One dot per resident. `drawn` and `withheld` are what the caption reports:
     the plate has to be able to say how many people it is not showing, because
     a map that quietly omits three of forty is a map that lies by 7.5%.

     `pitch` is the closest any two dots of one area come, over the whole plate,
     and it is measured off the dots actually generated rather than derived from
     SPREAD and n. That is deliberate: it is the arrangement's own answer, so if
     dotOffset changes again the size below follows it without being told. */
  const { dots, drawn, withheld, byPc4, pitch } = useMemo(() => {
    const d: { pc4: string; cc: string; x: number; y: number }[] = []
    const idx: Record<string, MapPlace[]> = {}
    let held = 0
    let tight = Infinity
    for (const p of places) {
      ;(idx[p.pc4] ??= []).push(p)
      if (p.n == null) { held++; continue }
      const mine: [number, number][] = []
      for (let i = 0; i < p.n; i++) {
        const [dx, dy] = dotOffset(p.pc4, i, p.n, geom[`${p.cc}${p.pc4}`].spread)
        d.push({ pc4: p.pc4, cc: p.cc, x: p.x + dx, y: p.y + dy })
        mine.push([dx, dy])
      }
      for (let i = 0; i < mine.length; i++)
        for (let j = i + 1; j < mine.length; j++)
          tight = Math.min(tight, Math.hypot(mine[i][0] - mine[j][0], mine[i][1] - mine[j][1]))
    }
    // Infinity when no area holds two people: nothing to keep apart, so the cap
    // below falls through to the dot's own size.
    return { dots: d, drawn: d.length, withheld: held, byPc4: idx, pitch: tight }
  }, [places, geom])

  const chosen = useMemo(() => new Set(areas), [areas])

  /* 6412 and 6414 are both called Heerlen, and two dots labelled "Heerlen" 3.8
     units apart look like a rendering fault rather than two postcode areas of
     one city. Names that repeat carry their code; names that do not stay clean. */
  const label = useMemo(() => {
    const seen = new Map<string, number>()
    for (const p of places) seen.set(p.place, (seen.get(p.place) ?? 0) + 1)
    return (p: MapPlace) => (seen.get(p.place)! > 1 ? `${p.place} ${p.pc4}` : p.place)
  }, [places])
  /* The legend draws from the selection when there is one to draw, and from
     the build vocabulary when the selection has emptied it. `n` is dropped in
     the fallback: those counts describe the whole build, not what the reader is
     looking at, and printing them beside a filtered page would be a quiet lie.
     The entry stays clickable, which is the point. */
  const legendCells: Cell[] = useMemo(() => {
    if (plotted.length) return plotted
    if (!regionVocab) return []
    return Object.entries(regionVocab)
      .filter(([, v]) => v.publishable)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([key]) => ({
        key, label_en: key, label_nl: key,
        n: null, denominator: 0, state: 'published', reason: 'none',
      } as unknown as Cell))
  }, [plotted, regionVocab])

  const shade = (n: number) => 0.2 + (n / max) * 0.52

  const W = MAP.width as number, H = MAP.height as number
  const vw = W / view.z, vh = H / view.z
  const vx = Math.max(0, Math.min(W - vw, view.x))
  const vy = Math.max(0, Math.min(H - vh, view.y))
  const z = view.z
  const bar = scaleFor(vw)

  /* The dot, sized against the tightest cluster it has to stay countable inside
     — see DOT_R above for why the plate wears one size rather than one per
     area, and why it wears its own size instead when the cap would take the
     mark below the size of a mark. The halo keeps its share, so a capped dot is
     a small dot rather than a full-sized ring with nothing in it. */
  const capped = Math.min(DOT_R / z, (pitch - DOT_AIR / z) / 2)
  const unitPx = stagePx / vw
  const dotR = !unitPx || 2 * capped * DOT_INK * unitPx >= DOT_MIN_INK ? capped : DOT_R / z
  const dotSw = (DOT_RING / DOT_R) * dotR

  /* The radius the rings round an area are hung off. Sized in viewBox units and
     off this area's OWN clamped spread, so a ring keeps enclosing the cluster it
     belongs to as that cluster spreads on screen without reaching over a close
     neighbour. Selection wears this; focus wears it one step further out, from
     the same expression so the two cannot drift into each other. */
  const ringR = (p: MapPlace) => geom[`${p.cc}${p.pc4}`].spread + 1.4 + 2.5 / z

  /* The furniture's own ground, in viewBox units, with the elements' transforms
     resolved: scale plate bottom left, north point top left. Two layers have to
     know where it is — the name solver claims it, the graticule labels below
     step out of it — and it lived as a hand-copied literal in the first of
     them. That is how the graticule came to be printed under the plate: the
     labels were written against the same two corners with nothing to ask. */
  const furniture = useMemo<Box[]>(() => [
    { x0: vx + 5 / z, y0: vy + vh - 31 / z,
      x1: vx + 5 / z + bar.len + 14 / z, y1: vy + vh - 6 / z },
    { x0: vx + 12 / z, y0: vy + 6.5 / z, x1: vx + 24 / z, y1: vy + 41 / z },
  ], [vx, vy, vh, z, bar.len])

  const grat = useMemo(() => {
    const lonStep = gratStep(lonOfX(vx + vw) - lonOfX(vx))
    // Latitude is not linear in y under Mercator, so the span is measured from
    // the window's own edges rather than from a constant.
    const latStep = gratStep(latOfY(vy) - latOfY(vy + vh))
    return {
      lonStep, latStep,
      lons: ticks(lonOfX(vx), lonOfX(vx + vw), lonStep),
      lats: ticks(latOfY(vy + vh), latOfY(vy), latStep),
    }
  }, [vx, vy, vw, vh])


  /* Zoom about a point, keeping that point where it already is on screen.
     It used to RECENTRE on the point instead, so every wheel notch threw the
     thing you were aiming at into the middle and the next notch aimed at
     something else — three notches and you were fifty kilometres away. */
  const zoomBy = (f: number, cx = vx + vw / 2, cy = vy + vh / 2) => {
    const fx = vw ? (cx - vx) / vw : 0.5
    const fy = vh ? (cy - vy) / vh : 0.5
    setView((v) => {
      const nz = Math.max(MIN_Z, Math.min(MAX_Z, v.z * f))
      return { z: nz, x: cx - fx * (W / nz), y: cy - fy * (H / nz) }
    })
  }

  const flyTo = (cx: number, cy: number, nz: number) =>
    setView({ z: nz, x: cx - (W / nz) / 2, y: cy - (H / nz) / 2 })

  const focusZone = (zone: string | null) => {
    onSelect(zone)
    if (!zone) { setView({ x: 0, y: 0, z: 1 }); return }
    const provs = (PC1[zone] ?? []).filter((p) => CENT[p])
    if (!provs.length) return
    flyTo(provs.reduce((a, p) => a + CENT[p][0], 0) / provs.length,
          provs.reduce((a, p) => a + CENT[p][1], 0) / provs.length, 2.4)
  }

  /* Area selection is by postcode, not by (country, postcode), because that is
     what the API's `area` filter matches on. Belgian and Dutch four-digit codes
     share a number space, so toggling one toggles every place carrying that
     code — today none collide, and the plate would be lying if it showed one
     selected and filtered on both. */
  const toggleArea = (pc4: string) => {
    if (!onAreas) return
    onAreas(chosen.has(pc4) ? areas.filter((a) => a !== pc4) : [...areas, pc4].sort())
  }

  const shownPlaces = useMemo(() => {
    const q = query.trim().toLowerCase()
    const list = [...places].sort((a, b) =>
      (b.n ?? 0) - (a.n ?? 0) || a.place.localeCompare(b.place))
    if (!q) return list
    return list.filter((p) => p.pc4.includes(q) || p.place.toLowerCase().includes(q))
  }, [places, query])

  const selectedN = useMemo(
    () => places.filter((p) => chosen.has(p.pc4)).reduce((a, p) => a + (p.n ?? 0), 0),
    [places, chosen])

  const hoverPlace = hover?.kind === 'place' ? byPc4[hover.id]?.[0] : undefined
  const hoverProv = hover?.kind === 'prov' ? PROV[hover.id] : undefined
  /* Which share of the province the pointer is over, and whether the province
     has more than one — a count on shared ground has to say whose it is. */
  const hoverShares = hover?.kind === 'prov' ? provParts[hover.id] ?? [] : []
  const hoverShare = hover?.kind === 'prov' && hover.zone !== undefined
    ? hoverShares[hover.zone] : undefined

  /* Region totals, pushed off their own dots. A region badge belongs at the
     region's centre; its residents cluster in two or three towns inside it, and
     at 1x the badge landed squarely on them — the summary covering the thing it
     summarises. Displacing it away from its own cluster is what a cartographer
     does with a colliding label, and it keeps the badge inside its region.

     Worked out before the names, because the names have to know where it went. */
  const badges = useMemo(() => plotted.map((c) => {
    const provs = (PC1[c.key] ?? []).filter((p) => CENT[p])
    if (!provs.length) return null
    const cx = provs.reduce((a, p) => a + CENT[p][0], 0) / provs.length
    const cy = provs.reduce((a, p) => a + CENT[p][1], 0) / provs.length
    const mine = places.filter((p) => `${p.cc.toUpperCase()}-${p.pc4[0]}` === c.key)
    if (!mine.length) return { cell: c, cx, cy }
    const px = mine.reduce((a, p) => a + p.x, 0) / mine.length
    const py = mine.reduce((a, p) => a + p.y, 0) / mine.length
    const len = Math.hypot(cx - px, cy - py)
    // Coincident centres have no direction to flee in, so fall back to north.
    const [ux, uy] = len < 1 ? [0, -1] : [(cx - px) / len, (cy - py) / len]
    return { cell: c, cx: cx + ux * 17, cy: cy + uy * 17 }
  }).filter(Boolean) as { cell: Cell; cx: number; cy: number }[],
  [plotted, places])

  /* Which names the plate draws, and where. Three layers want the same room —
     postcode areas, cities, provinces — and only one of them used to ask. The
     postcode names ran the solver below; the cities and the provinces were
     emitted one <text> per entry with no collision handling whatever. So at 2x
     "Hasselt" and "Limburg (BE)" printed through each other across 82% of the
     city name, the province name landed on "Sint-Lambrechts-Herk · 5" at 2.7x,
     and Utrecht the city and Utrecht the province wrote the same word twice,
     nine pixels apart, which reads as a rendering fault rather than as two
     things.

     They are solved together now, in one pass over one list of claimed boxes,
     in the order the plate has always claimed and never enforced: the postcode
     names carry the data, the cities orient the reader, the province names are
     the wash behind both. Whoever asks first keeps the room, and a layer that
     cannot fit yields — which is why the province name is the thing that goes
     when it meets a count, rather than being an obstacle a count has to bend
     around.

     THE POSTCODE NAMES. Twenty-five of them at once produced "Herenthout" and
     "Herentals · 5" printed through each other; a name you cannot read is worse
     than no name, because it also destroys its neighbour. Greedy in descending
     count, so the places carrying the most people keep their names and the
     singletons yield. Boxes are in viewBox units, so zooming in shrinks them
     and more names earn their place — which is the level-of-detail behaviour
     the plate wants anyway.

     A name only ever yielded to another NAME, though, and that is not what the
     plate is made of. Everything drawn after these names painted straight over
     them — a resident's dot landed inside "Kortessem", "Zonhoven" and
     "Eindhoven 5611" at 2.7x, and the scale plate swallowed "Jette" whole,
     leaving its glyphs at 1.3:1 against their own background. Ink is occupancy
     whatever shape it has, so all of it is seeded below.

     A name that cannot go above its dots is now tried below and beside them
     before it is dropped, because seeding all that ink and keeping the single
     position cost a third of the names at the very zoom they are meant to be
     carrying the view. The two chrome layers get the same courtesy — a ring of
     positions round the thing they name, then they yield — and each ring is
     sized by what that layer is allowed to move: a city name may go round its
     dot, a province name may only go up or down. */
  const labelled = useMemo(() => {
    const areas = new Map<string, NamePos>()
    const cities = new Map<string, NamePos & { fs: number }>()
    const provs = new Map<string, NamePos & { fs: number; text: string }>()

    /* Seeded with the furniture, which is screen-anchored to two corners of the
       window and drawn last of anything on the plate. The graticule is the one
       thing deliberately absent: it is hairlines under a halo, and a name reads
       straight through it. Its READINGS are type and cannot be read through,
       but they are placed after this and step around what it commits — the
       reverse would cost names, and the names are how the plate is read. */
    const taken: Box[] = [...furniture]
    // The residents. Off each area's OWN clamped spread, so a crowded area
    // reserves no more room than its dots actually take. `reach` is the y half
    // extent, which carries the cluster's 1.15 aspect; x is that much narrower.
    for (const p of places) {
      const g = geom[`${p.cc}${p.pc4}`]
      const r = MARK_R / z
      taken.push({ x0: p.x - g.reach / 1.15 - r, x1: p.x + g.reach / 1.15 + r,
                   y0: p.y - g.reach - r, y1: p.y + g.reach + r })
    }
    // The region badges, for as long as they are up. Their plate is 86% opaque,
    // so a name that lands under one is not dimmed by it, it is gone.
    if (z < Z_PLACE)
      for (const b of badges) {
        const r = (compact ? 11 : 13) / Math.sqrt(z)
        taken.push({ x0: b.cx - r, y0: b.cy - r, x1: b.cx + r, y1: b.cy + r })
      }

    if (z >= Z_PLACE) {
      const fs = 8.4 / z
      const visible = places.filter((p) =>
        p.x > vx - 20 && p.x < vx + vw + 20 && p.y > vy - 20 && p.y < vy + vh + 20)
      visible.sort((a, b) =>
        Number(chosen.has(b.pc4)) - Number(chosen.has(a.pc4)) ||
        (b.n ?? 0) - (a.n ?? 0) || a.pc4.localeCompare(b.pc4))
      for (const p of visible) {
        const text = label(p) + ((p.n ?? 0) > 1 ? ` · ${p.n}` : '')
        for (const at of namePositions(p.x, p.y, z, fs, geom[`${p.cc}${p.pc4}`].reach)) {
          const box = textBox(text, at, fs)
          if (taken.some((q) => overlaps(box, q))) continue
          /* Free plate is not enough: the name still has to READ as this area's.
             Above the dots is the convention, so a name moved off that position
             can end up nearer somebody else's cluster — "Geel · 2" placed below
             landed 4.6 units from Oevel's centroid and 5.8 from Geel's, which is
             the plate putting two residents in the wrong town. That is a worse
             failure than a missing name, so the name goes rather than the claim. */
          const own = boxDist(box, p.x, p.y)
          if (!places.every((q) => q === p || boxDist(box, q.x, q.y) > own)) continue
          taken.push(box)
          areas.set(`${p.cc}${p.pc4}`, at)
          break
        }
      }
    }

    /* The cities, majors first: where both ranks are up, the rank-1 name is the
       one doing the orienting and it should not lose its room to Hasselt.

       Right of the marker as the plate has always drawn them, then the other
       three sides of it, then the same four a step further out. Every position
       is the same distance from the marker on SCREEN at any zoom, so a name
       that moves still reads as that marker's — and it takes all eight. Four
       cost Maastricht its name at 2x, where it sits inside its own respondent
       cluster and the postcode names are not up yet to say what the dots are;
       the near ring alone cost Brussels its name at 1x, boxed in by the BE-3
       badge to the east and by the Jette resident to the west.

       The marker stays whatever happens to the name: it goes on saying a city
       is here, which is the half of the job that never collided with
       anything. */
    const spoken: string[] = []
    for (const [name, city] of Object.entries(CITIES).sort((a, b) => a[1][2] - b[1][2])) {
      const [cx, cy, rank, nameNl] = city
      if (rank > 1 && z < Z_PROVINCE) continue
      const text = nl ? nameNl : name
      const fs = (rank === 1 ? 10 : 8.6) / z
      for (const at of [3.4, 9].flatMap((d) => [
        { x: cx + d / z, y: cy + 2.6 / z, anchor: 'start' as Anchor },
        { x: cx - d / z, y: cy + 2.6 / z, anchor: 'end' as Anchor },
        { x: cx, y: cy - d / z, anchor: 'middle' as Anchor },
        { x: cx, y: cy + d / z + fs * 1.2, anchor: 'middle' as Anchor },
      ])) {
        const box = textBox(text, at, fs)
        if (taken.some((q) => overlaps(box, q))) continue
        taken.push(box)
        cities.set(name, { ...at, fs })
        spoken.push(fold(text))
        break
      }
    }

    /* The provinces last, and five of the twenty-three do not get as far as
       being placed: they are named after a city the plate has just labelled,
       and printing both is the duplicate Utrecht. The test is a prefix rather
       than equality because the pairs are 'Antwerp'/'Antwerpen' and
       'Brussels'/'Brussel'. A province whose name is dropped is still named in
       the tooltip, which is the layer's own fallback and always was.

       Below the centroid as before, else above it. Vertical only, and by less
       than the label's own height: a province name walked sideways ends up over
       the neighbour it is not naming, which is a worse fault than a missing
       name.

       In the asset's own order, which is south to north. Nothing better is
       available and nothing better is needed: with the duplicates gone these
       names compete with the layers above them, not with each other, and no
       province has a claim on a neighbour's room. */
    if (z >= Z_PROVINCE && z < Z_CLOSE)
      for (const pid of Object.keys(PROV)) {
        if (!CENT[pid]) continue
        const text = provLabel(pid)
        const f = fold(text)
        if (spoken.some((c) => f.startsWith(c) || c.startsWith(f))) continue
        const fs = 8.5 / z
        for (const at of [
          { x: CENT[pid][0], y: CENT[pid][1] + 14 / z, anchor: 'middle' as Anchor },
          { x: CENT[pid][0], y: CENT[pid][1] - 14 / z, anchor: 'middle' as Anchor },
        ]) {
          const box = textBox(text, at, fs, 0.56)
          if (taken.some((q) => overlaps(box, q))) continue
          taken.push(box)
          provs.set(pid, { ...at, fs, text })
          break
        }
      }

    // `taken` goes out too: it is everything on the plate that a later layer
    // must not print through, and the graticule readings are that later layer.
    return { areas, cities, provs, taken }
  }, [places, geom, label, chosen, badges, compact, nl, z, vx, vy, vw, vh,
      furniture])

  /* Where the readings go, decided LAST because they are the junior layer.
     Pinned to the window's edges they are pinned to the furniture: the scale
     plate buried 92% of "51.25°N" at 5.4x and took the top third off "4.75°E",
     and the north point wrote itself through "52°N" — at every zoom the
     readings exist, in both themes, because the furniture is emitted last and
     the plate is 82% opaque rather than a mask. They step around the names on
     the same terms, since the readings became legible type: "Zuid-Holland"
     printed across "52°N" left neither one readable. Making the NAMES yield
     instead was tried and cost three of them, "Diepenbeek · 2" among them —
     the wrong way round, because a name is how the plate is read and a reading
     only says where the reader is.

     A reading may only slide ALONG the line it names: the parallel's runs right
     past the obstacle, the meridian's lifts above it. The other axis is not
     free — moved across its line, a reading is against a line that is not the
     one it states, which is worse than an unreadable one because it is wrong.
     Boxes come from the solver's textBox, which is a shade generous for this
     face, so a reading that clears the plate by a hair still steps aside. */
  const gratLabels = useMemo(() => {
    const fs = 7 / z
    const gap = 2 / z
    const inWindow = (b: Box) =>
      b.x0 >= vx && b.x1 <= vx + vw && b.y0 >= vy && b.y1 <= vy + vh
    /* `past` is handed the CURRENT box, and moves by how far that box actually
       reaches into the obstacle. Moving the baseline to `f.y0 - gap` instead
       looks equivalent and is not: textBox allows 0.36em of descent below the
       baseline and gap is only 0.29em, so the reading kept 0.07em inside the
       piece it had just stepped past, `find` returned that same piece again,
       and the walk sat on a fixed point until the loop ran out. It cleared the
       scale plate anyway — digits have no descenders, so the residue was empty
       box — but against a name it stopped with "4.75°E" printed through
       "Herentals · 5". Both steps now move strictly, by more than gap, which is
       also what makes the walk terminate. */
    const place = (text: string, at: NamePos,
                   past: (f: Box, a: NamePos, b: Box) => NamePos) => {
      let cur = at
      // One pass per obstacle is the bound: every step clears the piece it
      // found and only ever moves one way, so the walk cannot run forever.
      for (let i = 0; i < labelled.taken.length; i++) {
        const box = textBox(text, cur, fs)
        const f = labelled.taken.find((q) => overlaps(box, q))
        if (!f) break
        cur = past(f, cur, box)
      }
      // Stepping aside past the window edge is not a step aside, it is a
      // deletion. Back to the pin, where it is at worst as legible as it was.
      if (!inWindow(textBox(text, cur, fs))) cur = at
      return { text, x: cur.x, y: cur.y }
    }
    return {
      lats: grat.lats.map((lat) => ({
        key: lat,
        ...place(gratFmt(lat, grat.latStep, 'N'),
                 { x: vx + 3 / z, y: yOfLat(lat) - 2 / z, anchor: 'start' as Anchor },
                 (f, a, b) => ({ ...a, x: a.x + (f.x1 - b.x0) + gap })),
      })),
      lons: grat.lons.map((lon) => ({
        key: lon,
        ...place(gratFmt(lon, grat.lonStep, 'E'),
                 { x: xOfLon(lon) + 2 / z, y: vy + vh - 3 / z, anchor: 'start' as Anchor },
                 (f, a, b) => ({ ...a, y: a.y - (b.y1 - f.y0) - gap })),
      })),
    }
  }, [grat, labelled, vx, vy, vw, vh, z])

  return (
    <div className={`map${compact ? ' map--compact' : ''}`}>
      <div className="map__stage">
        <svg ref={svgRef} viewBox={`${vx} ${vy} ${vw} ${vh}`} className="map__svg"
             role="img" aria-label={nl ? 'Kaart van residentgebieden' : 'Map of resident areas'}
             onWheel={(e) => {
               e.preventDefault()
               const r = svgRef.current!.getBoundingClientRect()
               const px = vx + ((e.clientX - r.left) / r.width) * vw
               const py = vy + ((e.clientY - r.top) / r.height) * vh
               zoomBy(e.deltaY < 0 ? 1.22 : 1 / 1.22, px, py)
             }}
             onPointerDown={(e) => {
               drag.current = { x: e.clientX, y: e.clientY, vx, vy, moved: 0 }
               ;(e.target as Element).setPointerCapture?.(e.pointerId)
             }}
             onPointerMove={(e) => {
               if (!drag.current) return
               const r = svgRef.current!.getBoundingClientRect()
               const dx = e.clientX - drag.current.x, dy = e.clientY - drag.current.y
               drag.current.moved = Math.max(drag.current.moved, Math.abs(dx) + Math.abs(dy))
               setView((v) => ({
                 ...v,
                 x: drag.current!.vx - (dx / r.width) * vw,
                 y: drag.current!.vy - (dy / r.height) * vh,
               }))
             }}
             onPointerUp={() => {
               dragged.current = (drag.current?.moved ?? 0) > 4
               drag.current = null
             }}
             onPointerLeave={() => { drag.current = null; setHover(null) }}
             /* A pan that ends over a province used to select it. Swallow the
                click when the pointer travelled more than a few pixels. */
             onClickCapture={(e) => {
               if (dragged.current) { e.stopPropagation(); dragged.current = false }
             }}
             style={{ cursor: drag.current ? 'grabbing' : 'grab' }}>
          <defs>
            <pattern id="nodataHatch" width="5" height="5"
                     patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
              <rect width="5" height="5" fill="var(--map-land)" />
              <line x1="0" y1="0" x2="0" y2="5"
                    stroke="var(--map-coast)" strokeWidth="0.7" opacity="0.5" />
            </pattern>
            <filter id="mapGlow" x="-40%" y="-40%" width="180%" height="180%">
              <feGaussianBlur stdDeviation="4" result="b" />
              <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
            </filter>
            {/* One clip per share of a shared province, and per stretch of the
                line between two shares. A clipPath that carries a clip-path of
                its own intersects with it, which is how a third claimant would
                chain on without any polygon arithmetic here. */}
            {clipDefs.map((c) => (
              <clipPath key={c.id} id={c.id}
                        clipPath={c.parent ? `url(#${c.parent})` : undefined}>
                {c.poly ? <polygon points={c.poly} /> : <path d={c.d} />}
              </clipPath>
            ))}
          </defs>

          {/* Sea. There was none: the drawing sat straight on the card, so in
              the light theme open water, foreign land and the panel behind them
              were within 1.02:1 of each other and the coast did not exist. */}
          <rect className="map__sea" x={0} y={0} width={W} height={H} />

          <g className="map__context">
            {Object.entries(MAP.context).map(([k, d]) => <path key={k} d={d as string} />)}
          </g>

          {/* The landmass, drawn once and whole beneath the choropleth, so that
              a province holding two residents is a tint ON land rather than the
              only thing on the plate that is not the card colour. */}
          <g className="map__land">
            {Object.entries(PROV).map(([pid, p]) => <path key={pid} d={p.d} />)}
          </g>

          {/* Graticule LINES: the projection's own grid, not decoration. They
              appear with the province layer and are the reason the scale bar is
              believable — 1° of longitude here is 94.3 viewBox units by
              construction. Hairlines belong under the tint; the readings that
              name them do not, and are emitted separately below. */}
          {z >= Z_PROVINCE && (
            <g className="map__grat" aria-hidden="true">
              {grat.lons.map((lon) => (
                <line key={`m${lon}`} x1={xOfLon(lon)} y1={vy} x2={xOfLon(lon)} y2={vy + vh} />
              ))}
              {grat.lats.map((lat) => (
                <line key={`p${lat}`} x1={vx} y1={yOfLat(lat)} x2={vx + vw} y2={yOfLat(lat)} />
              ))}
            </g>
          )}

          {/* The choropleth. `cells` is empty when the region partition is not
              publishable for the current selection — narrow to one postcode and
              it stops being. In that state NO province is hatched: the hatch
              means "in the study, nobody here", and painting it over the whole
              map because the partition was withheld would be the plate stating
              something false about forty people. */}
          <g className={`map__provinces${z >= Z_CLOSE ? ' is-receded' : ''}${plotted.length ? '' : ' is-blank'}`}>
            {/* A province with two claimants is emitted once per claimant, each
                clipped to its own share, so the tint, the label, the focus stop
                and the click target all follow the ground rather than whichever
                cell the loop saw last. */}
            {Object.entries(PROV).flatMap(([pid, p]) => {
              const shares = provParts[pid] ?? []
              if (!shares.length) return [
                <path key={pid} d={p.d} className="map__prov" tabIndex={-1}
                      onMouseEnter={() => setHover({ kind: 'prov', id: pid })}
                      onMouseLeave={() => setHover(null)} />,
              ]
              const split = shares.length > 1
              return shares.map((s, i) => {
                const on = selected === s.zone.cell.key
                const dim = selected !== null && !on
                return (
                  <path key={`${pid}:${s.zone.cell.key}`} d={p.d}
                        clipPath={s.clipId ? `url(#${s.clipId})` : undefined}
                        className={`map__prov has-data${on ? ' is-on' : ''}${dim ? ' is-dim' : ''}`}
                        style={{ fillOpacity: shade(s.zone.n) }}
                        tabIndex={0} role="button"
                        aria-label={split
                          ? `${p.name} — ${nl ? s.zone.cell.label_nl : s.zone.cell.label_en}: ${num(s.zone.n)}`
                          : `${p.name}: ${num(s.zone.n)}`}
                        onMouseEnter={() => setHover({ kind: 'prov', id: pid, zone: i })}
                        onMouseLeave={() => setHover(null)}
                        onClick={() => s.zone.selectable && focusZone(on ? null : s.zone.cell.key)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault(); focusZone(on ? null : s.zone.cell.key)
                          }
                        }} />
                )
              })
            })}

            {/* Where one province's two shares meet. Dashed, and only here:
                every other boundary on the plate is somebody's published
                outline, and this one is read off two postcode centroids. */}
            {dividers.length > 0 && (
              <g className="map__provSplit" aria-hidden="true">
                {dividers.map((d) => (
                  <line key={d.id} clipPath={`url(#${d.clipId})`}
                        x1={d.x1} y1={d.y1} x2={d.x2} y2={d.y2} />
                ))}
              </g>
            )}
          </g>

          {/* Water sits ABOVE the provinces. Drawn beneath them it was painted
              over, leaving only the stretch of Rhine that runs through Germany —
              water rendering exclusively outside the study area. */}
          <g className="map__water">
            {(MAP.lakes as readonly string[]).map((d, i) => <path key={`l${i}`} d={d} />)}
            {(MAP.rivers as readonly string[]).map((d, i) => (
              <path key={`r${i}`} d={d} className="map__river"
                    strokeWidth={1.15 / Math.sqrt(z)} />
            ))}
          </g>

          {/* Graticule READINGS, above the tint and the rivers rather than
              under them. Emitted with their lines they were painted over by the
              choropleth, and 8.7px type under 72%-opaque ochre measured 1.23:1
              in light and 1.15:1 in dark — a coordinate the reader cannot read
              is not a coordinate. They stay BELOW the place names and the dots,
              which is the plate's standing order: orientation yields to data.
              A halo (in the stylesheet) does the rest. */}
          {z >= Z_PLACE && (
            <g className="map__gratLabels" aria-hidden="true">
              {gratLabels.lats.map((l) => (
                <text key={`pl${l.key}`} x={l.x} y={l.y} style={{ fontSize: `${7 / z}px` }}>
                  {l.text}
                </text>
              ))}
              {gratLabels.lons.map((l) => (
                <text key={`ml${l.key}`} x={l.x} y={l.y} style={{ fontSize: `${7 / z}px` }}>
                  {l.text}
                </text>
              ))}
            </g>
          )}

          {/* Cities: orientation only, and they yield to the data — which they
              now do by moving or going quiet rather than by printing through
              it. Rank 1 from the start, rank 2 once the province layer is up,
              and both fade out of the way of the postcode names at close
              range. */}
          <g className={`map__cities${z >= Z_PLACE ? ' is-quiet' : ''}`}>
            {Object.entries(CITIES).map(([name, [cx, cy, rank, nameNl]]) => {
              if (rank > 1 && z < Z_PROVINCE) return null
              const at = labelled.cities.get(name)
              return (
                <g key={name} className={rank === 1 ? 'is-major' : ''}>
                  <circle cx={cx} cy={cy} r={(rank === 1 ? 1.9 : 1.3) / Math.sqrt(z)} />
                  {at && (
                    <text x={at.x} y={at.y}
                          style={{ fontSize: `${at.fs}px`, textAnchor: at.anchor }}>
                      {nl ? nameNl : name}
                    </text>
                  )}
                </g>
              )
            })}
          </g>

          {/* Province names: what the solver left room for, at the baseline it
              left room at. The level-of-detail band lives in the solver now,
              because a name it did not place has no box and no position. */}
          {labelled.provs.size > 0 && (
            <g className="map__provLabels">
              {[...labelled.provs].map(([pid, at]) => (
                <text key={pid} x={at.x} y={at.y} style={{ fontSize: `${at.fs}px` }}>
                  {at.text}
                </text>
              ))}
            </g>
          )}

          {/* Region totals, BELOW the dots. Above them the badge hid the very
              respondents it was counting; below, a dot that lands on one still
              reads because the badge is a pale plate and the dot is ink. */}
          {z < Z_PLACE && (
            <g className="map__badges">
              {badges.map(({ cell, cx, cy }) => {
                const on = selected === cell.key
                const r = (compact ? 11 : 13) / Math.sqrt(z)
                return (
                  <g key={cell.key} className={`map__badge${on ? ' is-on' : ''}`}
                     onClick={() => (cell as any).selectable !== false && focusZone(on ? null : cell.key)}>
                    <circle cx={cx} cy={cy} r={r} filter={on ? 'url(#mapGlow)' : undefined} />
                    <text x={cx} y={cy} style={{ fontSize: `${11 / Math.sqrt(z)}px` }}>
                      {num(cell.n)}
                    </text>
                  </g>
                )
              })}
            </g>
          )}

          {/* Postcode names, drawn BEFORE the dots. A name and a resident that
              want the same pixels is a contest the resident wins: the label is
              how you read the plate, the dot is what the plate is about. That
              tie-break kept every resident visible and left the names in
              pieces, so the solver above hands each surviving name a position
              it can be read at — above its own dots, below them, or beside. */}
          <g className="map__areaLabels">
            {places.map((p) => {
              const on = chosen.has(p.pc4)
              const at = labelled.areas.get(`${p.cc}${p.pc4}`)
              if (!at) return null
              return (
                <text key={`t${p.cc}${p.pc4}`}
                      className={`map__areaLabel${on ? ' is-on' : ''}`}
                      x={at.x} y={at.y}
                      /* textAnchor has to come through style: the stylesheet
                         sets text-anchor on this class, and a stylesheet beats
                         a presentation attribute. */
                      style={{ fontSize: `${8.4 / z}px`, textAnchor: at.anchor }}>
                  {label(p)}{(p.n ?? 0) > 1 ? ` · ${num(p.n)}` : ''}
                </text>
              )
            })}
          </g>

          {/* The selection ring, under the dots so it never covers a person. */}
          <g className="map__areaRings" aria-hidden="true">
            {places.filter((p) => chosen.has(p.pc4)).map((p) => (
              <circle key={`${p.cc}${p.pc4}`} cx={p.x} cy={p.y}
                      r={ringR(p)} strokeWidth={1.6 / z} />
            ))}
          </g>

          <g className="map__dots">
            {dots.map((d, i) => {
              const on = chosen.has(d.pc4)
              const dim = (selected !== null && !inZone(d.pc4, selected, places)) ||
                          (chosen.size > 0 && !on)
              return (
                <circle key={`${d.cc}${d.pc4}-${i}`} cx={d.x} cy={d.y} r={dotR}
                        strokeWidth={dotSw}
                        className={`map__dot${on ? ' is-on' : ''}${dim ? ' is-dim' : ''}`} />
              )
            })}
          </g>

          {/* Areas withheld by the profile still occupy their slot — an empty
              ring where the dots would be. Under `research` there are none. */}
          <g className="map__held" aria-hidden="true">
            {places.filter((p) => p.n == null).map((p) => (
              <circle key={`h${p.cc}${p.pc4}`} cx={p.x} cy={p.y} r={2.6 / z}
                      strokeWidth={0.7 / z} strokeDasharray={`${1.4 / z} ${1.2 / z}`} />
            ))}
          </g>

          {/* Hit targets for the postcode areas, on top of everything so a click
              anywhere on a cluster picks the area rather than the province
              underneath it. Two bounds decide the radius and both are load
              bearing. It never exceeds half the distance to the nearest other
              centroid, so targets are tangent at worst and a click resolves to
              the area it is actually inside instead of to whichever circle
              painted last — that overlap is what made Heerlen 6412 unpickable
              at 1x and handed its clicks to 6414. And it never shrinks inside
              its own cluster, so zooming in cannot strand an outlying dot
              outside the only target that would select it. Between the two it
              is screen-constant, as it always was. */}
          <g className="map__areas">
            {places.map((p) => {
              const on = chosen.has(p.pc4)
              const g = geom[`${p.cc}${p.pc4}`]
              return (
                <Fragment key={`a${p.cc}${p.pc4}`}>
                  <circle className={`map__areaHit${on ? ' is-on' : ''}${onAreas ? '' : ' is-static'}`}
                          cx={p.x} cy={p.y}
                          /* The floor is in SCREEN pixels, not viewBox units.
                             `4.6 / z` is constant in units and therefore
                             constant on screen too, which pinned the target at
                             11.4px across — under half the 24px WCAG 2.2
                             minimum, and the plate is a pointing instrument
                             before it is anything else. HIT_MIN_PX converts
                             through the live scale so the target is a real
                             24px wherever the geometry allows.

                             The `gap / 2` clamp still wins, and must: two
                             neighbouring areas cannot both grow past half the
                             distance between them without one swallowing
                             clicks meant for the other. Where postcodes sit
                             close together the target stays small and zooming
                             is the answer — that is geometry, not a defect. */
                          r={Math.min(g.gap / 2,
                                      Math.max(unitPx ? HIT_MIN_PX / 2 / unitPx : 4.6 / z,
                                               g.reach))}
                          tabIndex={onAreas ? 0 : -1} role={onAreas ? 'button' : undefined}
                          aria-pressed={onAreas ? on : undefined}
                          aria-label={`${p.place} ${p.pc4}: ${num(p.n)}`}
                          onMouseEnter={() => setHover({ kind: 'place', id: p.pc4 })}
                          onMouseLeave={() => setHover(null)}
                          onClick={() => toggleArea(p.pc4)}
                          onDoubleClick={() => flyTo(p.x, p.y, Math.max(z, 5))}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault(); toggleArea(p.pc4)
                            }
                          }} />
                  {/* The focus ring, and it is the target's own sibling because
                      the stylesheet turns it on with `:focus-visible +`. It has
                      to be drawn rather than outlined: an outline is a box round
                      this circle's 9px bbox, so it printed THROUGH the cluster —
                      over three of Herentals' five dots and most of the teal
                      selection ring the click had just drawn. A stroke outside
                      `ringR` is a ring round the cluster instead, at every zoom,
                      because it is sized in viewBox units like everything else
                      here. The 3 clears the selection ring's own 1.6-unit
                      stroke and leaves 1.2 units of air between the two — that
                      is 1.5 screen px at any zoom, since both terms carry the
                      /z, and without it the two rings read as one band. */}
                  <circle className="map__areaFocus" aria-hidden="true"
                          cx={p.x} cy={p.y} r={ringR(p) + 3 / z}
                          strokeWidth={2 / z} />
                </Fragment>
              )
            })}
          </g>

          {/* MAP FURNITURE. The scale bar, the north point and the interaction
              hint used to be drawn into the same 300x30 strip at the bottom left
              and overprinted each other in every screenshot. They are now three
              separate things in three separate places: north at top left, scale
              at bottom left on its own plate, and the hint is a caption in the
              DOM below the drawing where it cannot collide with anything.

              Not colliding with EACH OTHER was only half of it: these two are
              emitted last and the plate is a wash, not a mask, so they printed
              over the graticule readings pinned to the same two edges. Each
              declares its ground in the `furniture` memo, which the readings
              and the name solver both step around — a fourth piece belongs
              there before it belongs here. */}
          <g className="map__north" aria-hidden="true"
             transform={`translate(${vx + 18 / z} ${vy + 20 / z}) scale(${1.5 / z})`}>
            <path className="map__northArrow" d="M0,-9 L4,4 L0,1.2 L-4,4 Z" />
            <text y={12} style={{ fontSize: '8px' }}>N</text>
          </g>

          <g className="map__scaleG" aria-hidden="true"
             transform={`translate(${vx + 12 / z} ${vy + vh - 14 / z}) scale(${1 / z})`}>
            <rect className="map__scalePlate" x={-7} y={-17} width={bar.len * z + 14} height={25}
                  rx={2} />
            <line x1={0} y1={0} x2={bar.len * z} y2={0} strokeWidth={1.3} />
            <line x1={0} y1={-3.6} x2={0} y2={3.6} strokeWidth={1.3} />
            <line x1={bar.len * z} y1={-3.6} x2={bar.len * z} y2={3.6} strokeWidth={1.3} />
            <text x={(bar.len * z) / 2} y={-6} style={{ fontSize: '8.5px' }}>{bar.km} km</text>
          </g>
        </svg>

        <div className="map__zoom">
          <button onClick={() => zoomBy(1.4)} aria-label="Zoom in">+</button>
          <button onClick={() => zoomBy(1 / 1.4)} aria-label="Zoom out">−</button>
          <button onClick={() => setView({ x: 0, y: 0, z: 1 })}
                  aria-label={nl ? 'Terugzetten' : 'Reset view'}>⤾</button>
        </div>
        <span className="map__zoomRead num" aria-hidden="true">{z.toFixed(1)}×</span>

        {/* The hover card lives INSIDE the stage. As a sibling of it, with no
            positioned ancestor in the card, it escaped to the viewport and drew
            itself over the site header, a thousand pixels from the place it was
            describing. Bottom right is the one corner of the drawing no other
            furniture claims: north is top left, the zoom is top right, the scale
            bar is bottom left. */}
        {(hoverProv || hoverPlace) && (
          <div className="tooltip tooltip--map" role="status">
            {hoverPlace ? (
              <>
                <strong>{hoverPlace.place}</strong>
                <div className="tooltip__muted num">
                  {hoverPlace.cc.toUpperCase()} {hoverPlace.pc4}
                </div>
                <div className="num tooltip__big">{num(hoverPlace.n)}</div>
                <div className="tooltip__muted">
                  {/* Singular matters here more than it usually would: most
                      postcode areas in this cohort hold exactly one person, so
                      "1 residents" was the common case, not the edge one. */}
                  {hoverPlace.n === 1
                    ? (nl ? 'bewoner in dit postcodegebied' : 'resident in this postcode area')
                    : (nl ? 'bewoners in dit postcodegebied' : 'residents in this postcode area')}
                </div>
              </>
            ) : (
              <>
                <strong>{hoverProv!.name}</strong>
                {hoverShare ? (
                  <>
                    {/* On a shared province the zone has to be named. "13 in
                        this postcode zone" over ground the reader is looking at
                        because it is Vlaams-Brabant says the province holds 13,
                        and it does not — the ZONE does, most of it next door. */}
                    {hoverShares.length > 1 && (
                      <div className="tooltip__muted">
                        {nl ? hoverShare.zone.cell.label_nl : hoverShare.zone.cell.label_en}
                      </div>
                    )}
                    <div className="num tooltip__big">{num(hoverShare.zone.n)}</div>
                    <div className="tooltip__muted">
                      {nl ? 'in deze postcodezone' : 'in this postcode zone'}
                    </div>
                    {hoverShares.length > 1 && (
                      <div className="tooltip__muted">
                        {nl ? 'provincie gedeeld met een andere zone'
                            : 'province shared with another zone'}
                      </div>
                    )}
                  </>
                ) : (
                  <div className="tooltip__muted">
                    {nl ? 'geen residenten in dit onderzoek' : 'no residents in this study'}
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </div>

      {/* The caption strip. Everything the drawing cannot say about itself:
          how to work it, and how many people it is not showing. */}
      <p className="map__caption">
        <span>{nl ? 'Scroll om te zoomen · sleep om te verschuiven · klik een plaats om dat gebied te kiezen'
                  : 'Scroll to zoom · drag to pan · click a place to select that area'}</span>
        {/* How many people the drawing is NOT showing. A map that silently
            omits three of forty is a map that is 7.5% wrong and says nothing
            about it.

            The denominator only appears when every area carries a count. Under
            the association profile the small areas come back as null, so the
            people in them are real and uncounted — printing "10 / 13" there
            would assert a cohort of thirteen, which is a bigger lie than the
            one this line exists to prevent. */}
        {/* num(), not the bare integer: these are sums of published counts, and
            under the association profile every term is rounded to 5. A sum of
            approximations written without the tilde claims a precision none of
            its parts has. */}
        <span className="map__census num">
          {withheld > 0
            ? num(drawn)
            : `${num(drawn)} / ${num(drawn + PLACES_REGION_ONLY + PLACES_UNPLACED)}`}
          {withheld > 0
            ? <small>{nl ? `plus ${withheld} gebieden te klein om te tonen`
                         : `plus ${withheld} areas too small to draw`}</small>
            : undrawn(PLACES_REGION_ONLY, PLACES_UNPLACED, nl)
                .map((line) => <small key={line}>{line}</small>)}
        </span>
      </p>

      <div className="map__side">
        {(selected || areas.length > 0) && (
          <div className="map__sel">
            <div className="map__selHead">
              {nl ? 'Selectie' : 'Selection'}
              <button className="map__selClear"
                      onClick={() => { onSelect(null); onAreas?.([]); setView({ x: 0, y: 0, z: 1 }) }}>
                {nl ? 'Alles wissen' : 'Clear all'}
              </button>
            </div>
            <div className="map__chips">
              {selected && (
                <button className="map__chip" onClick={() => onSelect(null)}>
                  {selected}<span aria-hidden="true">×</span>
                </button>
              )}
              {areas.map((a) => (
                <button key={a} className="map__chip map__chip--area" onClick={() => toggleArea(a)}>
                  {byPc4[a]?.[0]?.place ?? a} {a}<span aria-hidden="true">×</span>
                </button>
              ))}
            </div>
            {areas.length > 0 && (
              <p className="map__selNote">
                {nl ? `${areas.length} ${areas.length === 1 ? 'gebied' : 'gebieden'} · ${num(selectedN)} ${selectedN === 1 ? 'bewoner' : 'bewoners'}`
                    : `${areas.length} ${areas.length === 1 ? 'area' : 'areas'} · ${num(selectedN)} ${selectedN === 1 ? 'resident' : 'residents'}`}
              </p>
            )}
          </div>
        )}

        {/* The area picker. This is the thing an association came for: the list
            of postcodes it can tick off against its own stock. The map is the
            faster way in for someone who knows the ground; this is the reliable
            way in for someone reading off a spreadsheet. */}
        {onAreas && (
          <div className="map__picker">
            <div className="map__pickerHead">
              {nl ? 'Postcodegebieden' : 'Postcode areas'}
              <span className="num">{places.length}</span>
            </div>
            <input className="map__search" type="search" value={query}
                   onChange={(e) => setQuery(e.target.value)}
                   placeholder={nl ? 'zoek postcode of plaats' : 'search postcode or place'}
                   aria-label={nl ? 'Zoek postcodegebied' : 'Search postcode area'} />
            <ul className="map__places">
              {shownPlaces.map((p) => {
                const on = chosen.has(p.pc4)
                return (
                  <li key={`${p.cc}${p.pc4}`}>
                    <button className={`map__placeItem${on ? ' is-on' : ''}`} aria-pressed={on}
                            onMouseEnter={() => setHover({ kind: 'place', id: p.pc4 })}
                            onMouseLeave={() => setHover(null)}
                            onClick={() => {
                              // Fly only when ADDING. The camera used to travel
                              // to an area the click had just removed, zooming
                              // in on somewhere the reader has stopped caring
                              // about and losing the view they were building.
                              const adding = !on
                              toggleArea(p.pc4)
                              if (adding) flyTo(p.x, p.y, Math.max(z, 3.2))
                            }}>
                      <span className="map__placeTick" aria-hidden="true" />
                      <span className="map__placeName">{p.place}
                        <small className="num">{p.cc.toUpperCase()} {p.pc4}</small>
                      </span>
                      <span className="map__placeN num">{num(p.n)}</span>
                    </button>
                  </li>
                )
              })}
              {shownPlaces.length === 0 && (
                <li className="map__placesNone">{nl ? 'niets gevonden' : 'nothing found'}</li>
              )}
            </ul>
          </div>
        )}

        <ul className="map__legend">
          {legendCells.map((c) => {
            const on = selected === c.key
            const sel = (c as any).selectable !== false
            const provs = (PC1[c.key] ?? []).map((p) => PROV[p]?.name).filter(Boolean)
            return (
              <li key={c.key}>
                <button className={`map__legendItem${on ? ' is-on' : ''}${sel ? '' : ' is-locked'}`}
                        aria-pressed={on} disabled={!sel}
                        title={sel ? undefined
                          : (nl ? 'Te weinig residenten om apart te tonen'
                                : 'Too few residents to break out on its own')}
                        onClick={() => sel && focusZone(on ? null : c.key)}>
                  <span className="map__legendDot" style={{ opacity: shade(c.n ?? 0) + 0.35 }} />
                  <span className="map__legendName">
                    {nl ? c.label_nl : c.label_en}
                    {provs.length > 0 && <small>{provs.join(' · ')}</small>}
                  </span>
                  <span className="map__legendNum num">{num(c.n)}</span>
                </button>
              </li>
            )
          })}
        </ul>

        {pooled && assertPublishable(pooled) && (pooled.n ?? 0) > 0 && (
          <div className="map__pooled map__pooled--static">
            <span className="map__pooledNum num">{num(pooled.n)}</span>
            <span>
              {nl ? 'Overige gebieden, samengevoegd' : 'Other areas, pooled'}
              <small>{nl ? 'niet op de kaart, en niet te selecteren, elk te klein'
                         : 'not on the map, and not selectable, each too small'}</small>
            </span>
          </div>
        )}

        <div className="map__key">
          <span className="map__keyRow">
            <span className="map__keySw" style={{ opacity: 0.34 }} />
            <span className="map__keySw" style={{ opacity: 0.68 }} />
            <span>{nl ? 'meer residenten' : 'more residents'}</span>
          </span>
          <span className="map__keyRow">
            <span className="map__keyDot" />
            <span>{exact ? (nl ? '1 stip = 1 resident' : '1 dot = 1 resident')
                          : (nl ? '1 stip ≈ 1 resident' : '1 dot ≈ 1 resident')}</span>
          </span>
          <span className="map__keyRow">
            <span className="map__keyHatch" />
            <span>{nl ? 'in beeld, geen residenten' : 'in study, none here'}</span>
          </span>
        </div>

        <p className="map__why">
          <LockIcon />
          {exact
            ? (nl ? 'Eén stip per resident, exact, op het midden van het viercijferige postcodegebied. Dat gebied telt enkele duizenden huishoudens: een stip is nooit een adres. Stippen binnen hetzelfde gebied staan uit elkaar zodat je ze kunt tellen, verder niets.'
                  : 'One dot per resident, exactly, at the centre of their four-digit postcode area. That area covers a few thousand households: a dot is never an address. Dots inside one area are spread apart only so you can count them.')
            : (nl ? 'Elke stip staat voor ongeveer één resident, op het midden van het viercijferige postcodegebied, nooit een adres. Gebieden met minder dan 5 residenten krijgen geen stippen.'
                  : 'Each dot stands for about one resident, at the centre of their four-digit postcode area, never an address. Areas with fewer than 5 residents get no dots at all.')}
        </p>
      </div>

      {aside && <div className="map__aside">{aside}</div>}

    </div>
  )
}

/** Whether a postcode falls in the currently selected region zone. The region
 *  partition is country + first digit, which is exactly what PC1's keys encode
 *  ('BE-2' is Belgian postcodes 2000-2999), so this is a prefix test and not a
 *  second geography that could disagree with the server's. */
function inZone(pc4: string, zone: string, places: MapPlace[]): boolean {
  const p = places.find((q) => q.pc4 === pc4)
  if (!p) return false
  return `${p.cc.toUpperCase()}-${pc4[0]}` === zone
}
