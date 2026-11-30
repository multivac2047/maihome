import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api } from '../api/client'
import { HBar } from '../charts/HBar'
import { DivergingStack } from '../charts/DivergingStack'
import { TableTwin } from '../charts/TableTwin'
import type { Figure } from '../api/types'
import { useCohort } from '../app/cohort'
import { LockIcon } from '../components/icons'

export function Panel({ panel }: { panel: string }) {
  const { t, i18n } = useTranslation()
  const { cohort, region, setRegion } = useCohort()
  const { data, isLoading, isError } = useQuery({
    queryKey: ['panel', panel, cohort], queryFn: () => api.panel(panel, cohort),
  })
  const nl = i18n.language === 'nl'

  if (isLoading) return <p className="muted">{t('state.loading')}</p>
  if (isError || !data) return <p className="muted">{t('state.error')}</p>

  return (
    <>
      {data.demonstration && (
        <div className="banner" role="note">
          <strong>{t('demo.title')}</strong>&nbsp;{t('demo.body')}
        </div>
      )}

      <div className="filterbar">
        {region ? (
          <button className="chipfilter" onClick={() => setRegion(null)}>
            {nl ? 'Gebied' : 'Area'}: <strong>{region}</strong> <span aria-hidden="true">×</span>
          </button>
        ) : (
          <span className="muted small">{nl ? 'Alle residenten' : 'All residents'}</span>
        )}
        {data.cohort_n != null && (
          <span className="nbadge"><span className="num">n={data.cohort_n}</span></span>
        )}
      </div>

      {data.cohort_suppressed ? (
        <div className="card cohortSuppressed">
          <div className="cohortSuppressed__icon" aria-hidden="true">🔒</div>
          <h2>{t('state.cohortSuppressed')}</h2>
          <p className="muted">{t('state.cohortSuppressedHelp')}</p>
        </div>
      ) : (
        <div className="figures">
          {data.figures.map((f) => <FigureCard key={f.key} figure={f} panel={panel} />)}
        </div>
      )}
    </>
  )
}

function FigureCard({ figure, panel }: { figure: Figure; panel: string }) {
  const { t, i18n } = useTranslation()
  const [asTable, setAsTable] = useState(false)
  const nl = i18n.language === 'nl'

  return (
    <section className="card figure">
      <header className="figure__head">
        <h2>{nl ? figure.title_nl : figure.title_en}</h2>
        <div className="figure__meta">
          <span className="nbadge"><span className="num">n={figure.denominator}</span></span>
          <button className="btn btn--ghost btn--sm" onClick={() => setAsTable((v) => !v)}>
            {asTable ? t('figure.chart') : t('figure.table')}
          </button>
        </div>
      </header>

      {figure.suppressed ? (
        <div className="hatch figureSuppressed">
          <span>🔒 {nl ? figure.note_nl : figure.note_en}</span>
        </div>
      ) : asTable ? (
        <TableTwin cells={figure.cells} denominator={figure.denominator} />
      ) : panel === 'concerns' ? (
        <DivergingStack cells={figure.cells} denominator={figure.denominator} />
      ) : (
        <HBar cells={figure.cells} denominator={figure.denominator}
              colorVar={panel === 'geography' ? '--series-3' : '--series-1'} />
      )}

      <p className="figure__note muted small">{nl ? figure.note_nl : figure.note_en}</p>
    </section>
  )
}
