/* Every chart has a table twin.
 *
 * Required by the palette validation: three light-mode categorical slots sit
 * below 3:1 against the light surface, and the relief rule for that is visible
 * labels or a table view. It is also simply the better artefact for a screen
 * reader, and for anyone who wants to copy a figure into a board paper.
 */
import { useTranslation } from 'react-i18next'
import type { Cell } from '../api/types'
import { useNum } from '../api/precision'
import { assertPublishable } from './assertPublishable'

export function TableTwin({ cells, denominator }: { cells: Cell[]; denominator: number }) {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const num = useNum()
  return (
    <table className="ttwin">
      <thead>
        <tr>
          <th scope="col">{nl ? 'Antwoord' : 'Answer'}</th>
          <th scope="col" className="ttwin__num">{nl ? 'Aantal' : 'Count'}</th>
          <th scope="col" className="ttwin__num">{nl ? 'Bereik' : 'Range'}</th>
          <th scope="col" className="ttwin__num">n</th>
        </tr>
      </thead>
      <tbody>
        {cells.map((c) => {
          const safe = assertPublishable(c)
          return (
            <tr key={c.key}>
              <th scope="row">{nl ? c.label_nl : c.label_en}</th>
              <td className="ttwin__num num">
                {safe ? num(c.n) : <span className="muted">🔒 {t('state.suppressed')}</span>}
              </td>
              <td className="ttwin__num num muted">
                {safe && c.approx_low != null ? `${c.approx_low}–${c.approx_high}` : '—'}
              </td>
              <td className="ttwin__num num muted">{denominator}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
