import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { RegionMap } from '../map/RegionMap'
import { useCohort } from '../app/cohort'

export function Geography() {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const { cohort, setRegion, region } = useCohort()
  const nav = useNavigate()
  const { data, isLoading } = useQuery({
    queryKey: ['panel', 'geography', cohort], queryFn: () => api.panel('geography', cohort),
  })

  if (isLoading) return <p className="muted">{t('state.loading')}</p>
  const fig = data?.figures?.[0]

  return (
    <>
      <header className="pagehead">
        <h1>{nl ? 'Waar residenten wonen' : 'Where residents live'}</h1>
        <p className="muted">
          {nl ? 'Kies een gebied om het hele dashboard daarop te filteren.'
              : 'Choose an area to filter the whole dashboard to it.'}
        </p>
      </header>

      {data?.cohort_suppressed || !fig || fig.suppressed ? (
        <div className="card cohortSuppressed">
          <h2>{t('state.cohortSuppressed')}</h2>
          <p className="muted">{fig ? (nl ? fig.note_nl : fig.note_en) : t('state.cohortSuppressedHelp')}</p>
        </div>
      ) : (
        <section className="card card--map">
          <RegionMap cells={fig.cells} selected={region} onSelect={setRegion} />
        </section>
      )}

      {region && (
        <div className="banner banner--info">
          <span>
            {nl ? 'Gefilterd op ' : 'Filtered to '}<strong>{region}</strong>.{' '}
            {nl ? 'Bekijk ' : 'See '}
            <a href="#" onClick={(e) => { e.preventDefault(); nav('/') }}>
              {nl ? 'het overzicht' : 'the overview'}
            </a>{nl ? ' met deze selectie.' : ' with this selection.'}
          </span>
        </div>
      )}
    </>
  )
}
