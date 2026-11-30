import { createContext, useCallback, useContext, useMemo, useState } from 'react'

/* The selection lives above the router so that choosing it on the map changes
   every panel, which is what "filter the information for that region" has to
   mean.

   TWO AXES, and they compose. `region` is the published partition — country
   plus first postcode digit — and travels as a cohort key; an unlisted one 404s
   at the API, so this cannot be used to fabricate a query. `areas` is a set of
   four-digit postcodes and travels as the `area` query parameter, which the API
   validates against the same PC4 shape and caps at MAX_AREAS.

   Areas are a set rather than a single value because that is the question an
   association actually asks: not "how is region BE-2 doing" but "how are the
   eleven postcodes I hold stock in doing". The API narrows the cohort to
   exactly those people and re-derives every floor from the narrowed size, so
   the composition is safe as well as useful. */
type Ctx = {
  region: string | null
  setRegion: (r: string | null) => void
  /** Four-digit postcodes, sorted and unique. Empty means "the whole cohort". */
  areas: string[]
  setAreas: (a: string[]) => void
  toggleArea: (pc4: string) => void
  /** Both axes at once, for the "clear selection" affordances. */
  clearAll: () => void
  cohort: string
}
const C = createContext<Ctx>({
  region: null, setRegion: () => {}, areas: [], setAreas: () => {},
  toggleArea: () => {}, clearAll: () => {}, cohort: 'all',
})

export function CohortProvider({ children }: { children: React.ReactNode }) {
  const [region, setRegion] = useState<string | null>(null)
  const [areas, setAreasRaw] = useState<string[]>([])

  // Sorted and de-duplicated on the way in. The list becomes a query-string
  // value and a react-query cache key, and two clicks that select the same two
  // postcodes in a different order must not be two different requests.
  const setAreas = useCallback((next: string[]) => {
    setAreasRaw(Array.from(new Set(next)).sort())
  }, [])

  const toggleArea = useCallback((pc4: string) => {
    setAreasRaw((prev) => prev.includes(pc4)
      ? prev.filter((p) => p !== pc4)
      : Array.from(new Set([...prev, pc4])).sort())
  }, [])

  const clearAll = useCallback(() => { setRegion(null); setAreasRaw([]) }, [])

  const value = useMemo(
    () => ({
      region, setRegion, areas, setAreas, toggleArea, clearAll,
      cohort: region ? `region=${region}` : 'all',
    }),
    [region, areas, setAreas, toggleArea, clearAll])
  return <C.Provider value={value}>{children}</C.Provider>
}

export const useCohort = () => useContext(C)
