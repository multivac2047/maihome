import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { InfoIcon, LockIcon, SearchIcon } from '../components/icons'
import { useAdviceLabels } from '../i18n/taxonomy'

/* The advice library.
 *
 * This is the one view in the portal that can be information-dense, because
 * nothing here comes from a resident: it is reference content, so no
 * suppression applies and no figure is withheld. It carries the "what could we
 * actually do" layer that the aggregate panels, by their nature, cannot.
 *
 * THESE SUGGESTIONS ARE VALIDATED. The page carried a "Not expert-rated" badge
 * on every card and a caveat calling the scores model-generated. Neither is
 * true of this library — the controller confirmed 2026-09-03 that the corpus
 * and its scores are human-validated; what the portal holds is a cube that
 * does not carry the scoring rows, which is a gap in this database and not a
 * statement about the advice. Saying otherwise on 4,670 cards told every
 * housing association to discount content that had in fact been reviewed. Do
 * not reintroduce it.
 *
 * The list is still never ORDERED by score. 88% of the corpus sits at 9-10 on
 * feasibility, so a ranking would separate almost nothing while looking
 * decisive; ordering is by topic then id, so it is stable and a reader
 * compares on relevance.
 *
 * THE SUGGESTIONS ARE ENGLISH, THE CHROME IS NOT. The corpus is written and
 * validated in English and stays that way. Everything around it — the two
 * dropdowns and the three tags on each card — is a closed vocabulary and is
 * translated in i18n/taxonomy.ts, because a Dutch reader was being handed
 * "Heating Spaces" inside a box labelled "Onderwerp". The English value
 * remains the filter key on the wire; only the label changes.
 */
export function Measures() {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const label = useAdviceLabels()
  const [params] = useSearchParams()
  const [scenario, setScenario] = useState(params.get('scenario') ?? '')
  const [situation, setSituation] = useState('')
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(30)

  const facets = useQuery({
    queryKey: ['facets'],
    queryFn: () => fetch('/api/measures/facets', { credentials: 'include' }).then((r) => r.json()),
  })
  const data = useQuery({
    queryKey: ['measures', scenario, situation, q, limit],
    placeholderData: keepPreviousData,
    queryFn: () => {
      const p = new URLSearchParams({ limit: String(limit) })
      if (scenario) p.set('scenario', scenario)
      if (situation) p.set('situation', situation)
      if (q) p.set('q', q)
      return fetch(`/api/measures?${p}`, { credentials: 'include' }).then((r) => r.json())
    },
  })

  return (
    <>
      <header className="pagehead">
        <h1>{t('measures.title')}</h1>
        <p className="muted">{t('measures.intro')}</p>
      </header>

      <div className="banner banner--info">
        <InfoIcon />
        <span>{nl ? data.data?.caveat_nl : data.data?.caveat_en}</span>
      </div>

      {/* Said once, at the top, rather than as an "EN" flag on every card. The
          filters and tags below ARE Dutch, so without this line the English
          body text reads as a translation that failed rather than as the
          language the library was written and validated in. */}
      {nl && (
        <p className="note note--inline">
          <InfoIcon />
          {t('measures.englishOnly')}
        </p>
      )}

      <div className="filterbar filterbar--wrap">
        <label className="searchbox">
          <SearchIcon />
          <input value={q} onChange={(e) => { setQ(e.target.value); setLimit(30) }}
                 placeholder={t('measures.search')} aria-label={t('measures.search')} />
        </label>
        <select className="select" value={scenario} aria-label={t('measures.scenario')}
                onChange={(e) => { setScenario(e.target.value); setLimit(30) }}>
          <option value="">{t('measures.scenario')} · {t('measures.all')}</option>
          {facets.data?.scenarios?.map((s: any) => (
            <option key={s.value} value={s.value}>{label.scenario(s.value)} ({s.count})</option>
          ))}
        </select>
        <select className="select" value={situation} aria-label={t('measures.situation')}
                onChange={(e) => { setSituation(e.target.value); setLimit(30) }}>
          <option value="">{t('measures.situation')} · {t('measures.all')}</option>
          {facets.data?.situations?.map((s: any) => (
            <option key={s.value} value={s.value}>{label.situation(s.value)} ({s.count})</option>
          ))}
        </select>
        {data.data && (
          <span className="nbadge num">
            {t('measures.showing', { shown: data.data.items.length, total: data.data.total.toLocaleString() })}
          </span>
        )}
      </div>

      <ul className="advice">
        {data.data?.items?.map((m: any) => (
          <li key={m.id} className="advice__item">
            <div className="advice__tags">
              <span className="tag tag--topic">{label.scenario(m.scenario)}</span>
              {m.situation && <span className="tag">{label.situation(m.situation)}</span>}
              {m.sub_scenario && (
                <span className="tag tag--sub">{label.subScenario(m.sub_scenario)}</span>
              )}
            </div>
            <p className="advice__text">{m.text}</p>
            <div className="advice__scores">
              <Score label={t('measures.feasibility')} value={m.feasibility} />
              <Score label={t('measures.usefulness')} value={m.usefulness} />
            </div>
          </li>
        ))}
      </ul>

      {data.data && data.data.items.length < data.data.total && (
        <button className="btn" onClick={() => setLimit((l) => l + 30)}>
          {t('measures.more')}
        </button>
      )}
    </>
  )
}

function Score({ label, value }: { label: string; value: number | null }) {
  if (value == null) return null
  return (
    <span className="score" title={`${label}: ${value}/10`}>
      <span className="score__label">{label}</span>
      <span className="score__meter" aria-hidden="true">
        <span className="score__fill" style={{ width: `${value * 10}%` }} />
      </span>
      <span className="score__num num">{value.toFixed(1)}</span>
    </span>
  )
}
