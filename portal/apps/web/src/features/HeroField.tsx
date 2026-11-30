/* The landing page's one moving element: the cohort becoming groups.
 *
 * THE IDEA. One dot per consented resident. They drift apart as individuals,
 * gather into groups of five, hold, and disperse again. Five is not a
 * decorative number: it is K_CELL, the floor below which the product refuses to
 * publish anything. So the animation states the thesis of the whole portal
 * without a caption — you can watch individuals stop being individuals and
 * become the smallest thing we are willing to show. A faint ring closes around
 * each group as it forms, which is the shape the reader will meet again on the
 * map.
 *
 * THE COUNT IS NOT THE COHORT, AND THAT IS THE POINT. It was, twice over: a
 * literal 40, then a live figure fetched from /api/meta/auth-policy so it could
 * never go stale. Both were wrong for a reason neither version noticed — this
 * screen is served BEFORE anyone signs in, so a field of one dot per consented
 * resident hands the participant count to any reader who cares to count, and it
 * does so in the disarming shape of decoration. A sentence stating the number
 * sat beside it. Controller instruction, 2026-08-08: neither belongs here.
 *
 * So the dots are illustrative now. Nothing on this page reports the size of
 * the study, and the API no longer offers it to an unauthenticated caller.
 *
 * THE REMAINDER IS THE ARGUMENT. DOTS is not a multiple of five. The dots that
 * cannot make a group NEVER join a ring — they keep drifting alone at a dimmer
 * step while the groups settle around them. That is not a shortfall in the
 * animation, it is the rule being obeyed in public: the product will not draw a
 * too-small group as a publishable thing. Keeping a non-empty remainder is why
 * the constant is 43 and not a tidy 45.
 *
 * WHY NOT THE USUAL. The default for a page like this is an ambient gradient
 * or a drifting particle mesh, which says nothing about the subject and would
 * look identical on a fintech landing page. This is the same cost in code and
 * it is about the actual data.
 *
 * IMPLEMENTATION. Positions are mutated straight onto the DOM nodes inside one
 * requestAnimationFrame loop. Driving forty circles through React state would
 * reconcile forty elements per frame for no benefit; the dots carry no
 * semantics, so there is nothing for React to own. Colour stays in CSS, so the
 * field themes itself with the rest of the page.
 *
 * Seeded, never Math.random: the layout must be identical on every load and
 * every render, or the page flickers into a different arrangement on a
 * re-mount.
 */
import { useEffect, useMemo, useRef } from 'react'

/* K_CELL as a housing association receives it, and deliberately a constant
 * rather than the live floor. This build runs the `research` profile where k is
 * 1, and no association ever receives that build; the sign-in page describes the
 * product, not the local mode, and "forty groups of one" states nothing at all. */
const GROUP = 5
const CYCLE = 17000          // ms; slow enough to be ambient, not a demo

/* How many dots the field draws, and NOT how many people took part.
 *
 * It used to be exactly that, fetched live. Controller instruction, 2026-08-08:
 * the sign-in page must not point out the number of users. A dot-per-resident
 * field is a disclosure that happens to be pretty — someone can count it, and
 * this page is served before anyone authenticates.
 *
 * 43 rather than a round 45 so that the remainder is not empty: three dots can
 * never make a group and keep drifting alone, which is the rule the portal
 * actually obeys. That argument was worth keeping; the census was not. */
const DOTS = 43

/* The choreography, as fractions of one cycle. Groups no longer move in
 * unison: each one leaves for its ring a little after the last, so the field
 * forms as a sequence rather than snapping in a single beat, and lets go in the
 * reverse order so the whole thing reads as one breath in and out. */
const IN0 = 0.24             // the first group starts gathering here
const OUT0 = 0.70            // the last group starts letting go here
const RAMP = 0.13            // how long one group's own travel takes
const SPREAD = 0.10          // total lead between the first group and the last

/** Mulberry32 — small, fast, deterministic. */
function rng(seed: number) {
  return () => {
    seed |= 0; seed = (seed + 0x6D2B79F5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function smootherstep(t: number) {
  const x = Math.min(1, Math.max(0, t))
  return x * x * x * (x * (x * 6 - 15) + 10)
}

type Dot = {
  sx: number; sy: number       // where it drifts as an individual
  cx: number; cy: number       // the centre of the ring it belongs to
  ra: number; rx: number; ry: number   // its seat on that ring, in polar
  bow: number                  // signed perpendicular swing on the way in
  ph: number; amp: number      // idle drift
  g: number                    // group index, or -1 when it is the remainder
}

// The field is confined to its own column. Letting it roam the whole panel put
// dots on top of the headline, and a moving mark under running text loses every
// time: the reader tracks the motion instead of the sentence. FIELD_X0 is where
// the text column ends.
const FIELD_X0 = 42
const FIELD_X1 = 97

/** Ring centres per row, for any number of groups.
 *
 *  Rows of at most three, with the surplus dealt to alternate rows so the
 *  arrangement never resolves into a grid. Eight groups yields 3-2-3, which is
 *  the lattice this field has always had and the reason it was written as a
 *  literal; the literal only ever described one cohort size. */
function lattice(groups: number): number[] {
  if (groups <= 0) return []
  const rows = Math.ceil(groups / 3)
  const out = new Array(rows).fill(Math.floor(groups / rows))
  let extra = groups % rows
  const order: number[] = []
  for (let i = 0; i < rows; i += 2) order.push(i)
  for (let i = 1; i < rows; i += 2) order.push(i)
  for (const i of order) { if (extra <= 0) break; out[i]++; extra-- }
  return out
}

function layout(n: number) {
  const r = rng(20260806)
  const groups = Math.floor(n / GROUP)
  const cols = lattice(groups)
  const rows = cols.length
  const span = FIELD_X1 - FIELD_X0

  const rings: { x: number; y: number }[] = []
  cols.forEach((count, row) => {
    const y = rows === 1 ? 50 : 20 + (row * 60) / (rows - 1)
    for (let c = 0; c < count; c++) {
      rings.push({
        x: FIELD_X0 + (span / (count + 1)) * (c + 1) + (r() - 0.5) * 2.5,
        y: y + (r() - 0.5) * 4,
      })
    }
  })

  // Groups crowd as the cohort grows, so the ring and its seats shrink with the
  // square root of the count. At eight groups this is exactly 1 and the drawing
  // is unchanged; at thirty the field still fits its column.
  const scale = Math.min(1, Math.sqrt(8 / Math.max(1, groups)))

  const dots: Dot[] = []
  for (let i = 0; i < n; i++) {
    // The draw order here is load-bearing: it is the order the original had, so
    // a forty-person cohort lays out identically to the version this replaces.
    const seat = ((i % GROUP) / GROUP) * Math.PI * 2 + r() * 0.5
    const rad = (2.7 + r() * 0.9) * scale
    const sx = FIELD_X0 + r() * span      // scattered, but never over the copy
    const sy = 8 + r() * 84
    const ph = r() * Math.PI * 2          // drift phase, so nothing pulses in step
    const amp = 0.5 + r() * 0.9
    const bow = (r() - 0.5) * 0.34
    const g = i < groups * GROUP ? Math.floor(i / GROUP) : -1
    const ring = g >= 0 ? rings[g] : { x: sx, y: sy }
    dots.push({ sx, sy, cx: ring.x, cy: ring.y, ra: seat, rx: rad, ry: rad * 1.15,
                bow, ph, amp, g })
  }

  const ringR = 5.4 * scale
  /* A remainder dot must never come to rest inside a ring. A dim sixth dot in a
   * circle of five reads as a member of that group, which says the exact
   * opposite of what it is there to say — and the seeded scatter put one there
   * on the first cohort size that had a remainder at all. Resample until it
   * clears every ring by the ring's radius plus its own drift.
   *
   * This runs AFTER the main loop and only when there is a remainder, so it
   * draws no random numbers on a cohort that divides evenly and the forty-
   * person layout is untouched. */
  const clear = ringR + 2.6
  for (const d of dots) {
    if (d.g >= 0) continue
    for (let tries = 0; tries < 40; tries++) {
      if (rings.every((c) => Math.hypot(d.sx - c.x, d.sy - c.y) >= clear)) break
      d.sx = FIELD_X0 + r() * span
      d.sy = 8 + r() * 84
    }
    d.cx = d.sx; d.cy = d.sy
  }

  return { dots, rings, groups, ringR, dotR: Math.max(0.55, 0.85 * scale), scale }
}

/* Deliberately NOT the cohort size. See the DOTS comment above: this screen is
 * pre-authentication, so a countable dot-per-resident field published the
 * participant count to anyone who loaded the page. A fixed, illustrative count
 * keeps the argument the animation is making — individuals become the smallest
 * group we will publish — without disclosing anything. */
export function HeroField({ n = DOTS }: { n?: number }) {
  const wrap = useRef<SVGSVGElement>(null)
  const L = useMemo(() => layout(n), [n])

  useEffect(() => {
    const svg = wrap.current
    if (!svg) return
    const circles = Array.from(svg.querySelectorAll<SVGCircleElement>('.hf__dot'))
    const ringEls = Array.from(svg.querySelectorAll<SVGCircleElement>('.hf__ring'))
    const { dots, groups, ringR, scale } = L

    /** How far group `i` has gathered at cycle position `p`. 0 scattered, 1 formed. */
    const gatherOf = (p: number, i: number) => {
      const lead = groups > 1 ? (i / (groups - 1)) * SPREAD : 0
      const inAt = IN0 + lead
      const outAt = OUT0 + (SPREAD - lead)   // reverse order out: one breath
      if (p < inAt) return 0
      if (p < inAt + RAMP) return smootherstep((p - inAt) / RAMP)
      if (p < outAt) return 1
      if (p < outAt + RAMP) return 1 - smootherstep((p - outAt) / RAMP)
      return 0
    }

    /** Paint one frame. `at` is the cycle position, `t` milliseconds elapsed. */
    const paint = (at: number, t: number) => {
      const drift = t / 2600
      // A formed group turns as one body, once in roughly two minutes. This is
      // what replaced the per-dot jitter that used to survive into the held
      // state: a group whose members still wobble individually has not actually
      // stopped being five people, which is the opposite of what it must say.
      const spin = t / 18000

      const gs: number[] = []
      for (let i = 0; i < groups; i++) gs.push(gatherOf(at, i))

      for (let i = 0; i < circles.length; i++) {
        const d = dots[i]
        const g = d.g < 0 ? 0 : gs[d.g]

        const ang = d.ra + spin
        const tx = d.cx + Math.cos(ang) * d.rx
        const ty = d.cy + Math.sin(ang) * d.ry
        const dx = tx - d.sx, dy = ty - d.sy

        // A perpendicular bow that peaks at the midpoint of the travel, so a dot
        // swings into its group rather than sliding along a ruler.
        const swing = Math.sin(Math.PI * g) * d.bow
        // Idle drift, and it goes to nothing as the ring closes.
        const w = d.amp * (1 - g)
        const x = d.sx + dx * g - dy * swing + Math.sin(drift + d.ph) * w
        const y = d.sy + dy * g + dx * swing + Math.cos(drift * 0.8 + d.ph) * w

        circles[i].setAttribute('cx', x.toFixed(2))
        circles[i].setAttribute('cy', y.toFixed(2))
        // The remainder never brightens. While everyone is still an individual
        // it is indistinguishable from its neighbours; it is only as the groups
        // close that it is revealed as the part we will not publish.
        circles[i].setAttribute('opacity', (d.g < 0 ? 0.26 : 0.30 + g * 0.5).toFixed(3))
      }

      for (let i = 0; i < ringEls.length; i++) {
        const g = gs[i] ?? 0
        ringEls[i].setAttribute('opacity', (Math.max(0, g - 0.45) * 0.5).toFixed(3))
        ringEls[i].setAttribute('r', (ringR + (1 - g) * 3.5 * scale).toFixed(2))
      }
    }

    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)')
    if (reduced?.matches) {
      // Respecting the preference still deserves a composed image, so render the
      // held state — the one that carries the meaning. Read at the middle of the
      // hold so every group is closed regardless of its lead, and at t=0 so the
      // groups sit un-rotated and the remainder sits on its drift origin.
      paint((OUT0 + SPREAD + IN0 + RAMP) / 2, 0)
      return
    }

    let raf = 0
    const t0 = performance.now()
    const tick = (now: number) => {
      const t = now - t0
      paint((t % CYCLE) / CYCLE, t)
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [L])

  return (
    <svg ref={wrap} className="hf" viewBox="0 0 100 100" preserveAspectRatio="xMidYMid slice"
         aria-hidden="true" focusable="false">
      {L.rings.map((c, i) => (
        <circle key={`r${i}`} className="hf__ring" cx={c.x} cy={c.y} r={L.ringR}
                fill="none" opacity="0" />
      ))}
      {L.dots.map((_, i) => (
        <circle key={i} className="hf__dot" r={L.dotR} opacity="0.3" />
      ))}
    </svg>
  )
}
