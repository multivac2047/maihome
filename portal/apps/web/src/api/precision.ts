/* Whether published counts are exact, and how to write one.
 *
 * The tilde is not decoration. Under the `association` profile every count is
 * rounded to a multiple of 5, so "≈15" is the honest rendering of a true value
 * somewhere in 13–17. Under `research` the counts ARE the true counts, and a
 * tilde would understate data the reader is entitled to read precisely.
 *
 * Getting this backwards is a correctness bug in either direction: a tilde on
 * an exact figure hides precision, and a bare number on a rounded one is a
 * false claim of it. So no component decides for itself. The server states the
 * profile on /api/me, App sets it once at boot, and every figure asks here.
 *
 * A module-level flag rather than context because it is read inside deeply
 * nested chart internals that have no business taking a provider, and
 * useSyncExternalStore keeps the reads correct when it flips after boot.
 */
import { useSyncExternalStore } from 'react'

let exact = false
let floor = 5
const subscribers = new Set<() => void>()

export function setExact(v: boolean) {
  if (v === exact) return
  exact = v
  subscribers.forEach((f) => f())
}

/* The client-side k floor used by the fail-closed gate in assertPublishable.
 *
 * It was a hardcoded 5, which is correct for the association profile and wrong
 * for research: the gate silently dropped every cell under five from every
 * chart, so the map showed three areas when the server had published six, and
 * the missing three were exactly the small ones. The server had done nothing
 * wrong; the client was censoring data it had been given.
 *
 * The default stays 5 and the setter only accepts a positive integer, so the
 * gate is still fail-closed: a payload that arrives before /api/me, or a server
 * that says nothing, is judged by the strict floor. */
export function setFloor(v: unknown) {
  const k = typeof v === 'number' && Number.isInteger(v) && v > 0 ? v : 5
  if (k === floor) return
  floor = k
  subscribers.forEach((f) => f())
}

export function kFloor(): number {
  return floor
}

function subscribe(f: () => void) {
  subscribers.add(f)
  return () => { subscribers.delete(f) }
}

const snapshot = () => exact

export function useExact(): boolean {
  return useSyncExternalStore(subscribe, snapshot, snapshot)
}

/** A formatter for published counts. `10` when exact, `≈10` when rounded. */
export function useNum(): (v: number | null | undefined) => string {
  const isExact = useExact()
  return (v) => (v == null ? '—' : isExact ? `${v}` : `≈${v}`)
}
