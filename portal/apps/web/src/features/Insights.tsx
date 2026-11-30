import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { assertPublishable } from '../charts/assertPublishable'
import { Num, plain } from '../components/Num'
import { LockIcon, ArrowIcon, InfoIcon } from '../components/icons'
import { useAdviceLabels } from '../i18n/taxonomy'

/* Needs-with-a-measure, stated versus revealed, and the engagement funnel.
   Composed into the one-page dashboard; no page chrome of its own. */
export function InsightsSections({ data }: { data: any }) {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const label = useAdviceLabels()
  const nav = useNavigate()

  const needs = (data.needs?.cells ?? []).filter((c: any) =>
    assertPublishable(c) && (c.n ?? 0) > 0)
  const denom = data.needs?.denominator ?? data.cohort_n

  return (
    <>
      <div className="needgrid">
        {needs.map((c: any) => (
          <article className="needcard" key={c.key}>
            <div className="needcard__top">
              <Num className="needcard__n num" value={c.n} />
              {denom >= 10 && (
                <span className="needcard__pct num">
                  <Num value={Math.round(((c.n ?? 0) / denom) * 100)} format={plain} />%
                </span>
              )}
            </div>
            <h3 className="needcard__nm">{nl ? c.label_nl : c.label_en}</h3>
            <div className="needcard__bar"
                 style={{ width: `${Math.min(100, ((c.n ?? 0) / denom) * 100)}%` }} />
            {c.action_en && (
              <div className="needcard__act">
                <span className="needcard__actLabel">
                  {nl ? 'Voorbeeldmaatregel' : 'Example measure'}
                  {nl && <em title={t('measures.englishOnly')}> · EN</em>}
                </span>
                <p>{c.action_en}</p>
                <a className="needcard__more"
                   href={`/measures?scenario=${encodeURIComponent(c.action_scenario)}`}
                   onClick={(e) => { e.preventDefault(); nav(`/measures?scenario=${encodeURIComponent(c.action_scenario)}`) }}>
                  <ArrowIcon />
                  {nl ? `Alle ${c.action_count} maatregelen voor ${label.scenario(c.action_scenario)}`
                      : `All ${c.action_count} measures for ${label.scenario(c.action_scenario)}`}
                </a>
              </div>
            )}
          </article>
        ))}
      </div>
      {!needs.length && (
        <div className="card panelEmpty"><LockIcon />{t('state.suppressedHelp')}</div>
      )}

      {/* This paragraph described the expert-approval gate, which was removed
          when it turned out `expert_rated` records who assigned the SCORES and
          not whether the text was reviewed — so it claimed a control that had
          stopped running, over a library that is in fact shown. It now says
          what actually decides: the measure is the closest match in the library
          to the wording of the need, computed at build time, and it is an
          illustration of the topic rather than advice about any one home.

          The last sentence exists because the two halves of a card are chosen
          separately — the example is the single closest suggestion, the link is
          the part of the library most of the close ones sit in — and for four
          of the ten needs on build 31 those are different headings. Nothing
          promises the example is inside the list, but a reader who counts would
          notice, so it says so. */}
      <p className="note note--inline">
        <InfoIcon />
        {nl
          ? 'Elke voorbeeldmaatregel is de suggestie uit de bibliotheek die het dichtst bij de formulering van de behoefte ligt. De bibliotheek is inhoudelijk gevalideerd, maar een voorbeeld is een illustratie bij het thema — geen advies over een specifieke woning. De link leidt naar het deel van de bibliotheek dat als geheel het dichtst bij de behoefte ligt; dat is niet altijd de rubriek waaronder het voorbeeld zelf valt.'
          : 'Each example measure is the suggestion in the library that most closely matches the wording of the need. The library has been validated, but an example illustrates the topic — it is not advice about any particular home. The link leads to the part of the library closest to the need as a whole, which is not always the heading the example itself is filed under.'}
      </p>

      <div className="sectionhead">
        <span className="sectionhead__mark" />
        {nl ? 'Gezegd tegenover werkelijk' : 'Stated versus revealed'}
        <small>{nl ? 'de kloof is de investeringscase' : 'the gap is the investment case'}</small>
      </div>

      <div className="card">
        {(data.stated_vs_revealed ?? []).map((row: any) => {
          const stated = row.cells.find((c: any) => c.key === 'stated')
          const revealed = row.cells.find((c: any) => c.key === 'revealed')
          const ok = stated && revealed && assertPublishable(stated) && assertPublishable(revealed)
          return (
            <div className="srrow" key={row.key}>
              <div className="srrow__h">
                <strong>{nl ? row.title_nl : row.title_en}</strong>
                {!ok && <span className="muted small">{t('state.suppressed')}</span>}
              </div>
              {ok ? (
                <>
                  <div className="srbar">
                    <div style={{ width: `${(stated.n / Math.max(stated.n + revealed.n, 1)) * 100}%`,
                                  background: 'var(--accent-teal)' }}>
                      <Num value={stated.n} />
                    </div>
                    <div style={{ width: `${(revealed.n / Math.max(stated.n + revealed.n, 1)) * 100}%`,
                                  background: 'var(--accent-amber)' }}>
                      <Num value={revealed.n} />
                    </div>
                  </div>
                  <div className="srleg">
                    <span><i style={{ background: 'var(--accent-teal)' }} />
                      {nl ? stated.label_nl : stated.label_en} · {nl ? 'gezegd' : 'stated'}</span>
                    <span><i style={{ background: 'var(--accent-amber)' }} />
                      {nl ? revealed.label_nl : revealed.label_en} · {nl ? 'werkelijk' : 'revealed'}</span>
                  </div>
                </>
              ) : (
                <p className="muted small">{t('state.suppressedHelp')}</p>
              )}
            </div>
          )
        })}
      </div>

      <div className="sectionhead">
        <span className="sectionhead__mark" />
        {nl ? 'Betrokkenheid' : 'Engagement'}
        <small>{nl ? 'hoe ver bewoners door de vragenlijst kwamen' : 'how far residents got through the questionnaire'}</small>
      </div>

      <div className="card">
        <div className="funnel">
          {(data.funnel?.cells ?? []).map((c: any) => {
            const ok = assertPublishable(c)
            const top = data.funnel.denominator || 1
            return (
              <div className="funnel__row" key={c.key}>
                <span className="funnel__lab">{c.key.toUpperCase()}</span>
                <span className="funnel__track">
                  <span className="funnel__fill"
                        style={{ width: ok ? `${((c.n ?? 0) / top) * 100}%` : '0%' }} />
                </span>
                <span className="funnel__n num">
                  {ok ? <Num value={c.n} /> : '—'}
                </span>
              </div>
            )
          })}
        </div>
        <p className="figure__note muted small">
          <InfoIcon />
          {nl ? 'Q1 en Q2 (postcode en land) zijn vrije-tekstvragen en staan niet in deze reeks.'
              : 'Q1 and Q2 (postcode and country) are free-text questions and are not in this series.'}
        </p>
      </div>
    </>
  )
}

