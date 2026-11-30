/* A published count that TRAVELS to its new value.
 *
 * WHY. Selecting an area on the map recomputes every panel on the page at once.
 * When the figures snap, the reader cannot tell which of them moved, and the
 * one thing that must never be mistaken for the previous selection's figure is
 * the n on a plate. Half a second of counting from the old value to the new one
 * names the change without a caption, and it names it in the place the change
 * happened rather than in a banner at the top.
 *
 * ON MOUNT IT SNAPS. A number that counts up every time its card appears reads
 * as a loading state, and there is nothing honest to count up FROM. The
 * exception is the KPI strip, which asks for `countUpOnMount` because it is the
 * headline and arrives once.
 *
 * DISCIPLINE. The tween writes textContent straight onto the node inside one
 * rAF, exactly as the hero field mutates its circles. Driving a page of figures
 * through React state would reconcile the whole tree sixty times a second to
 * produce text that React does not own.
 *
 * Formatting goes through useNum(), so a rounded profile keeps its ≈ on every
 * intermediate frame as well as on the last one. `format` overrides it for
 * figures that are NOT counts of residents — the measures library, guardrail
 * events, per-figure denominators — because the tilde is a statement that a
 * count of PEOPLE has been coarsened, and it would be a lie on anything else.
 */
import { useLayoutEffect, useRef } from 'react'
import { useNum } from '../api/precision'

const DUR = 520

/* Figures that have already performed their entrance, for the life of the tab.
 *
 * `countUpOnMount` seeds the tween at zero, so every REMOUNT replayed it: the
 * KPI strip walked up from zero each time the reader came back from Measures or
 * Method. An entrance animation is a greeting, and a greeting repeated on every
 * return is a tic. Worse, the reader is usually coming back to compare a figure
 * they just saw, and it is unreadable for half a second exactly when they look.
 *
 * Keyed by `countUpKey`, module-level rather than in state so it survives the
 * unmount that causes the problem. Never cleared: "already greeted" stays true
 * for as long as the tab is open, which is the whole intent. A figure whose
 * VALUE changes still animates — that tween starts from the previous value, not
 * from zero, and it is the one that carries meaning. */
const greeted = new Set<string>()

function prefersReducedMotion(): boolean {
  // Read at tween time rather than at module load: the preference can be
  // toggled while the page is open, and a test harness sets it before the first
  // frame either way.
  return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}

export function Num({ value, className, countUpOnMount = false, countUpKey,
                     format, title }: {
  value: number | null | undefined
  className?: string
  countUpOnMount?: boolean
  /** Identity for the count-up-once rule. Without one the entrance replays on
   *  every remount, which is what it used to do. */
  countUpKey?: string
  format?: (v: number | null | undefined) => string
  title?: string
}) {
  const num = useNum()
  const fmt = format ?? num
  const el = useRef<HTMLSpanElement>(null)
  // What the node currently READS, not what it was last asked for: an
  // interrupted tween must continue from where the reader can see it.
  const firstVisit = countUpOnMount && !(countUpKey && greeted.has(countUpKey))
  if (countUpOnMount && countUpKey) greeted.add(countUpKey)
  const shown = useRef<number | null>(firstVisit ? 0 : null)
  const fmtRef = useRef(fmt)
  fmtRef.current = fmt

  useLayoutEffect(() => {
    const node = el.current
    if (!node) return
    const to = typeof value === 'number' && Number.isFinite(value) ? value : null
    if (to == null) {
      shown.current = null
      node.textContent = fmtRef.current(value)
      return
    }
    const from = shown.current
    if (from == null || from === to || prefersReducedMotion()) {
      shown.current = to
      node.textContent = fmtRef.current(to)
      return
    }
    let raf = 0
    const t0 = performance.now()
    const step = (now: number) => {
      /* Clamped at BOTH ends, and the lower clamp is not defensive padding.
         A rAF callback receives the frame's start time, which can precede the
         performance.now() captured a moment earlier when the effect ran; p then
         comes out slightly negative, the easing with it, and the first frame
         renders 41 on a figure travelling from 40 down to 1. A published count
         must never show a value the data never held, not even for 16ms. */
      const p = Math.min(1, Math.max(0, (now - t0) / DUR))
      const e = 1 - Math.pow(1 - p, 3)     // decelerating: it arrives, it does not stop
      const v = Math.round(from + (to - from) * e)
      shown.current = v
      node.textContent = fmtRef.current(v)
      if (p < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
    // fmt is deliberately not a dependency: it changes identity when the
    // disclosure profile resolves at boot, which must not restart a tween. The
    // ref above keeps the formatter current for the frames still to come.
  }, [value])

  return <span ref={el} className={className} title={title} />
}

/** Figures that are not counts of residents. Never wears a ≈, and carries a
 *  thousands separator because the advice library runs to five digits. */
export const tally = (v: number | null | undefined) =>
  v == null ? '—' : v.toLocaleString()

/** A denominator. Rendered plainly, as it always has been: `n=` already says
 *  what it is, and the portal states its rounding policy once rather than on
 *  every badge. */
export const plain = (v: number | null | undefined) => (v == null ? '—' : `${v}`)
