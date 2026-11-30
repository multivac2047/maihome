/* Concern profile — three stances per topic, centred on the neutral band.
 *
 * This is deliberately NOT a sentiment chart. The corpus is 129 messages, 39%
 * of them questions put to a chatbot; a mean valence over that would be
 * fabrication. What is recoverable is whether a resident asserted a defect,
 * asked something still unanswered, or merely mentioned a topic.
 *
 * Absolute counts, not percentages: at these denominators a proportion implies
 * a precision the data does not have, and the reader needs to know that "5" is
 * five people.
 */
import { useTranslation } from 'react-i18next'
import type { Cell } from '../api/types'
import { useNum } from '../api/precision'
import { assertPublishable } from './assertPublishable'

const STANCES = [
  { id: 'asserted_defect', color: '--diverge-neg', en: 'Reported a problem', nl: 'Meldde een probleem' },
  { id: 'neutral',         color: '--diverge-mid', en: 'Mentioned it',        nl: 'Noemde het' },
  { id: 'info_request',    color: '--diverge-pos', en: 'Asked a question',    nl: 'Stelde een vraag' },
] as const

export function DivergingStack({ cells, denominator }: { cells: Cell[]; denominator: number }) {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const num = useNum()

  const topics = new Map<string, Record<string, Cell>>()
  for (const c of cells) {
    const [topic, stance] = c.key.split('|')
    if (!topics.has(topic)) topics.set(topic, {})
    topics.get(topic)![stance] = c
  }

  const rows = [...topics.entries()].filter(([, s]) =>
    STANCES.some(({ id }) => s[id] && assertPublishable(s[id]) && (s[id].n ?? 0) > 0))

  const maxVal = Math.max(1, ...rows.flatMap(([, s]) =>
    STANCES.map(({ id }) => (s[id] && assertPublishable(s[id]) ? s[id].n! : 0))))

  if (!rows.length) {
    return <p className="muted">{t('state.suppressedHelp')}</p>
  }

  return (
    <div>
      <div className="legend" role="list">
        {STANCES.map((s) => (
          <span className="legend__item" key={s.id} role="listitem">
            <span className="legend__swatch" style={{ background: `var(${s.color})` }} />
            {nl ? s.nl : s.en}
          </span>
        ))}
      </div>

      <div className="dstack">
        {rows.map(([topic, stances]) => {
          const any = STANCES.map(({ id }) => stances[id]).find(Boolean)!
          return (
            <div className="dstack__row" key={topic}>
              <div className="dstack__label">{nl ? any.label_nl : any.label_en}</div>
              <div className="dstack__bars">
                {STANCES.map((s) => {
                  const c = stances[s.id]
                  const safe = c && assertPublishable(c)
                  const v = safe ? c.n! : 0
                  if (!v) return <span key={s.id} className="dstack__seg dstack__seg--none" />
                  return (
                    <span key={s.id} className="dstack__seg"
                          style={{
                            background: `var(${s.color})`,
                            width: `${(v / maxVal) * 100}%`,
                            /* 2px surface gap between adjacent fills */
                            marginRight: 'var(--gap-mark)',
                          }}
                          title={`${nl ? s.nl : s.en}: ${num(v)}`}>
                      <span className="dstack__val num">{num(v)}</span>
                    </span>
                  )
                })}
              </div>
            </div>
          )
        })}
      </div>
      <p className="muted small">{t('figure.residents', { count: denominator })}</p>
    </div>
  )
}
