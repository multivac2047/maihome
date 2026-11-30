import type { Cell } from '../api/types'
import { kFloor } from '../api/precision'

/** Fail-closed client gate (PRIV-17).
 *
 *  The server already suppresses, so this is redundant — which is the point.
 *  If a payload ever arrives carrying a sub-threshold numerator, whether from a
 *  bug, a stale cache, or tampering, the chart must render the suppressed state
 *  and the number must never touch the DOM. Redundant safety checks are cheap;
 *  the failure they guard against is not.
 *
 *  THE FLOOR IS NOT A CONSTANT. It was hardcoded to 5, which is right for the
 *  association profile and silently wrong for research: the gate dropped every
 *  cell under five from every chart, so the map drew three areas when the server
 *  had published six and the three it hid were precisely the small ones the
 *  controller had asked to see. A redundant guard that disagrees with the server
 *  is not extra safety, it is a second source of truth.
 *
 *  It stays fail-closed. kFloor() defaults to 5 and only moves when the server
 *  states otherwise on /api/me, so a payload arriving before that, or from a
 *  server that says nothing, is still judged strictly.
 */
export function assertPublishable(cell: Cell): boolean {
  if (cell.state === 'zero') return true          // a genuine zero is safe
  if (cell.state !== 'published') return false
  if (cell.n == null) return false
  if (cell.n !== 0 && cell.n < kFloor()) {
    if (import.meta.env.DEV) {
      console.error('[privacy] sub-threshold cell rejected by client gate', cell.key)
    }
    return false
  }
  return true
}

/** The two groups a figure's cells fall into once the gate has run.
 *
 *  `published` is everything the reader is entitled to see, structural zeros
 *  INCLUDED. A measured zero is a finding, not an absence: suppress.py states it
 *  as its own state ("a genuine 0 — safe, and NOT the same as suppressed")
 *  precisely so the reader can be told which of the two happened. `withheld`
 *  counts only what the server actually withdrew.
 *
 *  The split lives here, beside the gate that decides it, because every chart
 *  had been re-deriving it with `assertPublishable(c) && c.n > 0` — which drops
 *  the zeros AND then reports them as suppressed, asserting a withholding the
 *  server never performed.
 *
 *  Sorted descending, because a ranking is what makes these charts readable.
 *  Array#sort is stable, so ties keep the server's order instead of jittering
 *  between renders. */
export function splitCells(cells: Cell[]): { published: Cell[]; withheld: number } {
  const published = cells.filter(assertPublishable)
    .sort((a, b) => (b.n ?? 0) - (a.n ?? 0))
  return { published, withheld: cells.length - published.length }
}
