export type CellState = 'published' | 'suppressed' | 'zero' | 'line_unpublishable'

export interface Cell {
  key: string
  label_en: string
  label_nl: string
  n: number | null
  denominator: number
  state: CellState
  reason: string
  pct?: number
  ci_low?: number
  ci_high?: number
  approx_low?: number
  approx_high?: number
}

export interface Figure {
  key: string
  title_en: string
  title_nl: string
  cells: Cell[]
  denominator: number
  suppressed: boolean
  reason: string
  note_en: string
  note_nl: string
}

/* One four-digit postcode area on the map, counted for the current selection.
 *
 * `x`/`y` are the CENTROID of the whole postcode area in the map's 400x611
 * viewBox — a few thousand households, not an address. `n` is null when the
 * area holds too few people to report on, which under the association profile
 * is true of most areas in this cohort; `state` says which of the
 * suppression rules withheld it. The set of places is fixed by the build and
 * does not shrink with the selection, so a place with n === 0 means nobody
 * selected lives there, not that it was hidden. */
export interface Place {
  cc: string
  pc4: string
  place: string
  x: number
  y: number
  n: number | null
  state: CellState
  reason: string
}

export interface PanelResponse {
  cohort_suppressed: boolean
  reason_code?: string
  cohort_n?: number
  cohort_key?: string
  /** The postcode areas this response was narrowed to; empty means all. */
  areas?: string[]
  demonstration?: boolean
  figures: Figure[]
  places?: Place[]
  message_en?: string
  message_nl?: string
}
