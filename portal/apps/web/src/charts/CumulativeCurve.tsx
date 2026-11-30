/* Cumulative participation curve, daily resolution.
 *
 * WHY A CURVE AND NOT BARS. The previous figure was one bar per month across
 * three bars. That is not a time series, it is three numbers, and it also
 * carried a rendering bug where a withheld month painted as the tallest fully
 * saturated bar on the chart.
 *
 * WHY CUMULATIVE AND NOT A DAILY COUNT. Sign-ups land on 5 days across a
 * 42-day window: 13, 1, 18, 6, 2 people. A per-day count publishes two cells
 * below the k floor, and the 37 empty days publish an exact zero that brackets
 * every respondent's join window. A running total has neither problem, and it
 * keeps that property at every disclosure setting, which is why the chart form
 * does not vary with the profile.
 *
 * WHAT THIS COMPONENT MUST NOT ASSERT. This comment used to claim the API's
 * rounding "makes a single-person day unrepresentable: 13 and 14 both round to
 * 15". Rounding never did that on its own — see the docstring on
 * panels.cumulative_series, where believing it was a bug caught by
 * test_a_single_person_day_is_not_representable — and the control that does,
 * the gate on the increment, is switched off entirely at k=1. Under the
 * research profile the API publishes 13, 14, 32, 38, 40 and the one person who
 * joined on 25 April is a visible step. So the curve draws what it is given and
 * says nothing about precision it cannot verify: `roundingBase` is required
 * rather than defaulted, and the caption lives with the caller, which knows the
 * profile.
 *
 * WHY MONOTONE INTERPOLATION. A cumulative series never decreases. A Catmull-Rom
 * or naive cubic through these points overshoots at the flat-to-steep corners
 * and dips BELOW the previous value, drawing a chart that says participation
 * fell — a statement that is not merely ugly but false. Fritsch-Carlson
 * constrains the tangents so the interpolant inherits the data's monotonicity.
 * That is the whole reason this is hand-rolled rather than a `d3.curveNatural`.
 */
import { useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useExact, useNum } from '../api/precision'

export type CurvePoint = { d: string; n: number }

const W = 760
const H = 260
const PAD = { top: 18, right: 54, bottom: 34, left: 44 }

/** Fritsch-Carlson monotone cubic tangents, then a cubic Bezier per segment. */
function monotonePath(xs: number[], ys: number[]): string {
  const n = xs.length
  if (n === 0) return ''
  if (n === 1) return `M${xs[0]},${ys[0]}`

  const dx: number[] = [], dy: number[] = [], slope: number[] = []
  for (let i = 0; i < n - 1; i++) {
    dx[i] = xs[i + 1] - xs[i]
    dy[i] = ys[i + 1] - ys[i]
    slope[i] = dx[i] === 0 ? 0 : dy[i] / dx[i]
  }

  // Initial tangents: one-sided at the ends, average of neighbours inside.
  const m: number[] = new Array(n)
  m[0] = slope[0]
  m[n - 1] = slope[n - 2]
  for (let i = 1; i < n - 1; i++) {
    m[i] = (slope[i - 1] * slope[i] <= 0) ? 0 : (slope[i - 1] + slope[i]) / 2
  }

  // The monotonicity constraint. Where the data is flat the tangent is forced
  // to zero, and elsewhere tangents are clamped into the Fritsch-Carlson circle
  // of radius 3, which is what prevents the overshoot described above.
  for (let i = 0; i < n - 1; i++) {
    if (slope[i] === 0) { m[i] = 0; m[i + 1] = 0; continue }
    const a = m[i] / slope[i], b = m[i + 1] / slope[i]
    const s = a * a + b * b
    if (s > 9) {
      const t = 3 / Math.sqrt(s)
      m[i] = t * a * slope[i]
      m[i + 1] = t * b * slope[i]
    }
  }

  let d = `M${xs[0].toFixed(2)},${ys[0].toFixed(2)}`
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3
    d += ` C${(xs[i] + h).toFixed(2)},${(ys[i] + m[i] * h).toFixed(2)}`
      + ` ${(xs[i + 1] - h).toFixed(2)},${(ys[i + 1] - m[i + 1] * h).toFixed(2)}`
      + ` ${xs[i + 1].toFixed(2)},${ys[i + 1].toFixed(2)}`
  }
  return d
}

function niceTicks(max: number, base: number): number[] {
  const target = 4
  let step = Math.max(base, Math.ceil(max / target / base) * base)
  const out: number[] = []
  for (let v = 0; v <= max + 1e-9; v += step) out.push(v)
  if (out[out.length - 1] < max) out.push(max)
  return out
}

export function CumulativeCurve({
  points, total, roundingBase,
}: {
  points: CurvePoint[]
  total: number
  roundingBase: number
}) {
  const { t, i18n } = useTranslation()
  const num = useNum()
  const exact = useExact()
  const uid = useId().replace(/:/g, '')
  const svgRef = useRef<SVGSVGElement>(null)
  const [hover, setHover] = useState<number | null>(null)

  const fmt = useMemo(() => new Intl.DateTimeFormat(
    i18n.language === 'nl' ? 'nl-NL' : 'en-GB',
    { day: 'numeric', month: 'short' }), [i18n.language])
  const fmtLong = useMemo(() => new Intl.DateTimeFormat(
    i18n.language === 'nl' ? 'nl-NL' : 'en-GB',
    { day: 'numeric', month: 'long', year: 'numeric' }), [i18n.language])

  const geom = useMemo(() => {
    const plotW = W - PAD.left - PAD.right
    const plotH = H - PAD.top - PAD.bottom
    const last = points.length - 1
    // Domain top is the rounded total, so the curve ends exactly on a gridline
    // rather than at an arbitrary fraction of a made-up maximum.
    const yMax = Math.max(roundingBase, total)
    const x = (i: number) => PAD.left + (last === 0 ? plotW / 2 : (i / last) * plotW)
    const y = (v: number) => PAD.top + plotH - (v / yMax) * plotH
    const xs = points.map((_, i) => x(i))
    const ys = points.map((p) => y(p.n))
    return {
      xs, ys, x, y, yMax, plotW, plotH,
      line: monotonePath(xs, ys),
      area: monotonePath(xs, ys)
        + ` L${xs[xs.length - 1].toFixed(2)},${(PAD.top + plotH).toFixed(2)}`
        + ` L${xs[0].toFixed(2)},${(PAD.top + plotH).toFixed(2)} Z`,
      ticks: niceTicks(yMax, roundingBase),
    }
  }, [points, total, roundingBase])

  // Roughly five date labels, always including the first and last day.
  const xTicks = useMemo(() => {
    const n = points.length
    if (n <= 1) return [0]
    const want = Math.min(5, n)
    const idx = new Set<number>([0, n - 1])
    for (let k = 1; k < want - 1; k++) idx.add(Math.round((k / (want - 1)) * (n - 1)))
    return [...idx].sort((a, b) => a - b)
  }, [points])

  function onMove(e: React.MouseEvent<SVGSVGElement>) {
    const svg = svgRef.current
    if (!svg || points.length === 0) return
    const r = svg.getBoundingClientRect()
    const px = ((e.clientX - r.left) / r.width) * W
    const last = points.length - 1
    const frac = (px - PAD.left) / (W - PAD.left - PAD.right)
    setHover(Math.max(0, Math.min(last, Math.round(frac * last))))
  }

  if (!points.length) return null
  const hp = hover != null ? points[hover] : null

  return (
    <div className="curve" onMouseLeave={() => setHover(null)}>
      <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} width="100%"
           style={{ display: 'block', overflow: 'visible' }}
           role="img"
           onMouseMove={onMove}
           /* "reaching about {{total}}" was the ≈ written out in words, and it
              stayed there when the sighted reader started getting an exact 40.
              A screen-reader user is owed the same precision, and the tilde
              itself cannot carry it — read aloud it is noise. Two keys, so the
              hedge appears only where it is true. */
           aria-label={t(exact ? 'timeline.a11y' : 'timeline.a11yRounded', {
             total,
             first: fmtLong.format(new Date(points[0].d + 'T00:00:00')),
             last: fmtLong.format(new Date(points[points.length - 1].d + 'T00:00:00')),
             defaultValue: exact
               ? `Cumulative participation from {{first}} to {{last}}, `
                 + `reaching {{total}} residents`
               : `Cumulative participation from {{first}} to {{last}}, `
                 + `reaching about {{total}} residents`,
           })}>
        <defs>
          <linearGradient id={`g${uid}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--series-1)" stopOpacity="0.28" />
            <stop offset="100%" stopColor="var(--series-1)" stopOpacity="0.02" />
          </linearGradient>
        </defs>

        {/* recessive gridlines, one per rounding step */}
        {geom.ticks.map((v) => (
          <g key={v}>
            <line x1={PAD.left} x2={W - PAD.right} y1={geom.y(v)} y2={geom.y(v)}
                  stroke="var(--grid)" strokeWidth="1" />
            <text x={PAD.left - 9} y={geom.y(v)} textAnchor="end" dominantBaseline="middle"
                  className="curve__axis num">{v}</text>
          </g>
        ))}

        <path d={geom.area} fill={`url(#g${uid})`} />
        <path d={geom.line} fill="none" stroke="var(--series-1)" strokeWidth="2"
              strokeLinecap="round" strokeLinejoin="round" />

        {/* x axis */}
        <line x1={PAD.left} x2={W - PAD.right} y1={H - PAD.bottom} y2={H - PAD.bottom}
              stroke="var(--border-strong)" strokeWidth="1" />
        {xTicks.map((i) => (
          <text key={i} x={geom.xs[i]} y={H - PAD.bottom + 16}
                textAnchor={i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}
                className="curve__axis num">
            {fmt.format(new Date(points[i].d + 'T00:00:00'))}
          </text>
        ))}

        {/* the end value, labelled directly rather than via a legend */}
        <g>
          <circle cx={geom.xs[geom.xs.length - 1]} cy={geom.ys[geom.ys.length - 1]} r="4"
                  fill="var(--series-1)" stroke="var(--surface-1)" strokeWidth="2" />
          <text x={geom.xs[geom.xs.length - 1] + 9}
                y={geom.ys[geom.ys.length - 1]} dominantBaseline="middle"
                className="curve__end num">{num(total)}</text>
        </g>

        {/* crosshair */}
        {hp && (
          <g pointerEvents="none">
            <line x1={geom.xs[hover!]} x2={geom.xs[hover!]} y1={PAD.top} y2={H - PAD.bottom}
                  stroke="var(--text-muted)" strokeWidth="1" strokeDasharray="3 3" />
            <circle cx={geom.xs[hover!]} cy={geom.ys[hover!]} r="5"
                    fill="var(--series-1)" stroke="var(--surface-1)" strokeWidth="2" />
          </g>
        )}
      </svg>

      {/* The tooltip sits on the side AWAY from the cursor. Pinned to the right
          it overlapped the end-of-curve value label, which is exactly where a
          rising cumulative puts its most important number. */}
      {hp && (
        <div className={`tooltip curve__tip curve__tip--${
               hover! > (points.length - 1) / 2 ? 'left' : 'right'}`} role="status">
          <strong>{fmtLong.format(new Date(hp.d + 'T00:00:00'))}</strong>
          <div className="num tooltip__big">{num(hp.n)}</div>
          <div className="tooltip__muted">{t('timeline.tipSub', {
            defaultValue: 'residents taking part by this date',
          })}</div>
        </div>
      )}
    </div>
  )
}
