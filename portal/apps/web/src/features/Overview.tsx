import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { HBar } from '../charts/HBar'
import { useCohort } from '../app/cohort'

/* The landing view is a needs scorecard, not the map.
 *
 * A map is the object that most strongly invites the question this data cannot
 * answer ("who lives there?") and most weakly answers the one an asset manager
 * actually has ("what do we fix first?"). With most postcodes holding a single
 * resident, three broad regions is context — not a headline.
 */
export function Overview() {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const { cohort, region, setRegion } = useCohort()
  const needs = useQuery({ queryKey: ['panel', 'needs', cohort], queryFn: () => api.panel('needs', cohort) })
  const devices = useQuery({ queryKey: ['panel', 'devices', cohort], queryFn: () => api.panel('devices', cohort) })
  const refresh = useQuery({ queryKey: ['refresh'], queryFn: api.refresh })

  if (needs.isLoading) return <p className="muted">{t('state.loading')}</p>

  const barrierFig = needs.data?.figures.find((f) => f.key === 'q8')
  const priorityFig = needs.data?.figures.find((f) => f.key === 'q14')
  const deviceFig = devices.data?.figures[0]

  return (
    <>
      {needs.data?.demonstration && (
        <div className="banner" role="note">
          <strong>{t('demo.title')}</strong>&nbsp;{t('demo.body')}
        </div>
      )}

      <div className="hero">
        <div className="hero__stat">
          <div className="eyebrow">{nl ? 'Residenten' : 'Residents'}</div>
          <div className="hero__num num">{refresh.data?.cohort_n ?? '—'}</div>
          <div className="muted small">
            {nl ? 'met toestemming, in dit onderzoek' : 'consented, in this study'}
          </div>
        </div>
        <div className="hero__copy">
          <h1>{nl ? 'Wat bewoners nodig hebben' : 'What residents need'}</h1>
          <p className="muted">
            {nl
              ? 'Deze cijfers beschrijven een kleine onderzoeksgroep. Ze tonen richting, geen precisie. Elke figuur draagt haar eigen aantal en onzekerheid.'
              : 'These figures describe a small research cohort. They show direction, not precision. Every figure carries its own count and uncertainty.'}
          </p>
          <Link className="btn btn--ghost btn--sm" to="/method">{t('nav.about')} →</Link>
        </div>
      </div>

      <div className="figures">
        {barrierFig && !barrierFig.suppressed && (
          <section className="card figure">
            <header className="figure__head">
              <h2>{nl ? 'Wat houdt bewoners tegen' : 'What holds residents back'}</h2>
              <span className="nbadge"><span className="num">n={barrierFig.denominator}</span></span>
            </header>
            <HBar cells={barrierFig.cells} denominator={barrierFig.denominator} colorVar="--series-2" />
            <p className="figure__note muted small">{nl ? barrierFig.note_nl : barrierFig.note_en}</p>
          </section>
        )}

        {priorityFig && !priorityFig.suppressed && (
          <section className="card figure">
            <header className="figure__head">
              <h2>{nl ? 'Waar bewoners zouden beginnen' : 'Where residents would start'}</h2>
              <span className="nbadge"><span className="num">n={priorityFig.denominator}</span></span>
            </header>
            <HBar cells={priorityFig.cells} denominator={priorityFig.denominator} />
            <p className="figure__note muted small">{nl ? priorityFig.note_nl : priorityFig.note_en}</p>
          </section>
        )}

        {deviceFig && !deviceFig.suppressed && (
          <section className="card figure">
            <header className="figure__head">
              <h2>{nl ? deviceFig.title_nl : deviceFig.title_en}</h2>
              <span className="nbadge"><span className="num">n={deviceFig.denominator}</span></span>
            </header>
            <HBar cells={deviceFig.cells} denominator={deviceFig.denominator} colorVar="--series-3" />
          </section>
        )}
      </div>
    </>
  )
}
