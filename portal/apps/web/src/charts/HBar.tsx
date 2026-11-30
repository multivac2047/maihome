/* Horizontal bar — rebuilt.
 *
 * Four defects in the first version, all visible in a screenshot and none
 * caught by a type-checker:
 *
 * 1. WHISKER OVERFLOW. The Wilson interval is a proportion of `denominator`,
 *    but the bar is scaled against `scaleMax` (the largest count). When the
 *    interval's upper bound exceeded the largest bar — routine at n=40, where
 *    a count of 10 has an upper bound near 21 — the whisker ran off the plot
 *    and collided with the next card. The domain must cover the widest thing
 *    drawn, not just the tallest bar.
 * 2. TOFU. The lock was an emoji, and this machine has no emoji font, so every
 *    suppressed row read "□ Withheld". Icons are inline SVG now.
 * 3. TRUNCATION. Labels were cut at 29 characters mid-word. They wrap instead,
 *    in foreignObject, with the full text always present for screen readers.
 * 4. NOISE. Eight rows of hatching looks broken and teaches nothing. Suppressed
 *    rows now collapse into one honest summary line beneath the chart.
 * 5. A ZERO IS NOT A SECRET. Cells the server published as structural zeros were
 *    dropped with `c.n > 0` and then counted into that summary line, so the
 *    chart told the reader a figure had been withheld for privacy when the
 *    server had published it as an exact 0. They are drawn now, and the line
 *    counts only what was genuinely withdrawn — at kFloor(), not a literal 5.
 *
 * Rows are sorted descending, which is what makes a ranking readable — and
 * because rounding to 5 flattens neighbouring values, ties keep their input
 * order rather than jittering between renders.
 */
import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Cell } from '../api/types'
import { kFloor, useNum } from '../api/precision'
import { splitCells } from './assertPublishable'
import { InfoIcon, LockIcon } from '../components/icons'

const ROW_H = 40
const LABEL_W = 240
const VALUE_W = 58
const WIDTH = 720

export function HBar({
  cells, denominator, colorVar = '--series-1',
}: {
  cells: Cell[]
  denominator: number
  colorVar?: string
}) {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const num = useNum()
  const [hover, setHover] = useState<string | null>(null)
  const uid = useId().replace(/:/g, '')

  const { shown, hiddenCount, allZero, domain } = useMemo(() => {
    const { published, withheld } = splitCells(cells)
    // The domain must cover every drawn element — bars AND whisker ends —
    // otherwise the interval escapes the plot. This is defect 1.
    const upper = published.map((c) =>
      c.ci_high != null ? c.ci_high * denominator : (c.n ?? 0))
    const dom = Math.max(1, ...published.map((c) => c.n ?? 0), ...upper)
    return {
      shown: published,
      hiddenCount: withheld,
      allZero: published.length > 0 && published.every((c) => (c.n ?? 0) === 0),
      domain: dom,
    }
  }, [cells, denominator])

  const plotW = WIDTH - LABEL_W - VALUE_W
  const x = (v: number) => LABEL_W + (v / domain) * plotW

  if (!shown.length) {
    return (
      <div className="chartEmpty">
        <LockIcon />
        <p>{t('state.allWithheld')}</p>
        <small>{t('state.suppressedHelp')}</small>
      </div>
    )
  }

  const height = shown.length * ROW_H + 6

  return (
    <div className="hbar" onMouseLeave={() => setHover(null)}>
      <svg viewBox={`0 0 ${WIDTH} ${height}`} width="100%" role="list"
           style={{ display: 'block' }}
           aria-label={t('figure.residents', { count: denominator })}>
        {/* recessive scale ticks — orientation without competing with the data */}
        {[0.25, 0.5, 0.75, 1].map((f) => (
          <line key={f} x1={x(domain * f)} x2={x(domain * f)} y1={0} y2={height - 6}
                stroke="var(--grid)" strokeWidth="1" />
        ))}

        {shown.map((c, i) => {
          const y = i * ROW_H
          const label = nl ? c.label_nl : c.label_en
          // The 3px floor keeps the smallest publishable count visible. A zero
          // gets no floor: a sliver of ink where nothing was measured reads as
          // a small something, which is the opposite of what a zero says.
          const barW = c.n === 0 ? 0 : Math.max(3, x(c.n!) - LABEL_W)
          const on = hover === c.key
          const lo = c.ci_low != null ? x(c.ci_low * denominator) : null
          const hi = c.ci_high != null ? x(c.ci_high * denominator) : null

          return (
            <g key={c.key} role="listitem" tabIndex={0}
               onMouseEnter={() => setHover(c.key)}
               onFocus={() => setHover(c.key)}
               onBlur={() => setHover(null)}
               aria-label={`${label}: ${t('figure.approx', { n: c.n })} ${t('figure.of')} ${denominator}`}>
              <rect x="0" y={y + 1} width={WIDTH} height={ROW_H - 2} rx="7"
                    fill={on ? 'var(--surface-sunken)' : 'transparent'} />

              {/* full label, wrapped — never truncated */}
              <foreignObject x="0" y={y + 4} width={LABEL_W - 14} height={ROW_H - 8}>
                <div className="hbar__label" title={label}>{label}</div>
              </foreignObject>

              <rect x={LABEL_W} y={y + ROW_H / 2 - 8} width={plotW} height={16}
                    rx="4" fill="var(--surface-sunken)" />
              <rect x={LABEL_W} y={y + ROW_H / 2 - 8} width={barW} height={16}
                    rx="4" fill={`var(${colorVar})`} />

              {lo != null && hi != null && (
                <g stroke="var(--text-secondary)" strokeWidth="1.5"
                   opacity={on ? 0.95 : 0.55} strokeLinecap="round">
                  <line x1={lo} x2={hi} y1={y + ROW_H / 2} y2={y + ROW_H / 2} />
                  <line x1={lo} x2={lo} y1={y + ROW_H / 2 - 5} y2={y + ROW_H / 2 + 5} />
                  <line x1={hi} x2={hi} y1={y + ROW_H / 2 - 5} y2={y + ROW_H / 2 + 5} />
                </g>
              )}

              <text x={WIDTH - 8} y={y + ROW_H / 2} textAnchor="end"
                    dominantBaseline="middle" className="hbar__value">
                {num(c.n)}
              </text>
            </g>
          )
        })}
      </svg>

      {/* Defect 5: a chart of nothing but empty tracks looks like a chart that
          failed to load. Say once, without a lock, that it is a measurement. */}
      {allZero && (
        <p className="hbar__note">
          <InfoIcon />
          {t('state.allZeroHelp')}
        </p>
      )}

      {/* Defect 4: one honest line instead of a wall of hatching. */}
      {hiddenCount > 0 && (
        <p className="hbar__withheld">
          <LockIcon />
          {t('state.nWithheld', { count: hiddenCount, k: kFloor() })}
        </p>
      )}

      {hover && <Tip cell={shown.find((c) => c.key === hover)!} />}
    </div>
  )
}

function Tip({ cell }: { cell: Cell }) {
  const { t, i18n } = useTranslation()
  const num = useNum()
  return (
    <div className="tooltip" role="status">
      <strong>{i18n.language === 'nl' ? cell.label_nl : cell.label_en}</strong>
      <div className="num tooltip__big">{num(cell.n)}</div>
      {cell.approx_low != null && (
        <div className="tooltip__muted num">
          {t('figure.range', { low: cell.approx_low, high: cell.approx_high })}
        </div>
      )}
      {cell.ci_low != null && (
        <div className="tooltip__muted">
          {t('figure.ci', {
            low: Math.round(cell.ci_low * 100),
            high: Math.round(cell.ci_high! * 100),
          })}
        </div>
      )}
    </div>
  )
}
