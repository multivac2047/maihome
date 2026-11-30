import { useTranslation } from 'react-i18next'
import { assertPublishable } from '../charts/assertPublishable'
import { CumulativeCurve } from '../charts/CumulativeCurve'
import { kFloor, useNum } from '../api/precision'
import { Num } from '../components/Num'
import { LockIcon, InfoIcon } from '../components/icons'

/* What the timeline caption is allowed to claim.
 *
 * It used to read "rounded to 5" and "a per-day count would show days with a
 * single participant here" — both written for the association profile and both
 * false under this one, where the API sends base 1 and the published series is
 * 13, 14, 32, 38, 40. The 13 -> 14 step IS one person, drawn on the day they
 * joined. The figure was correct throughout; only the sentence explaining it
 * was wrong, which is the worse failure of the two, because the caption is what
 * a reader trusts to tell them how precisely to read the curve.
 *
 * So both clauses come from the controls actually in force: `base` as the API
 * published it alongside the series, and `k` from kFloor(), which mirrors the
 * K_CELL that panels.cumulative_series uses to gate a step. Rounding never hid
 * a single-person day on its own — the increment gate does — so the second
 * clause keys on k, not on the base. */
function timelineNote(base: unknown, k: number, nl: boolean): string {
  // An unstated base is not an exact one. If the server said nothing, the
  // caption claims nothing rather than picking whichever guess reads better.
  const b = typeof base === 'number' && Number.isFinite(base) ? base : null
  const how =
    b == null
      ? (nl ? 'Een doorlopend totaal per dag.'
            : 'A running total per day.')
      : b > 1
      ? (nl ? `Een doorlopend totaal per dag, afgerond op ${b}.`
            : `A running total per day, rounded to ${b}.`)
      : (nl ? 'Een doorlopend totaal per dag, precies zoals geteld.'
            : 'A running total per day, published exactly as counted.')

  const why = k > 1
    ? (nl ? 'Een telling per dag zou hier dagen met één deelnemer tonen, en de '
          + 'lege dagen ertussen zouden verraden wanneer iedereen zich aanmeldde.'
          : 'A per-day count would show days with a single participant here, and '
          + 'the empty days between them would give away when everyone signed up.')
    : (nl ? 'Het blijft een doorlopend totaal en geen telling per dag: de lege '
          + 'dagen tussen de aanmeldingen zouden anders precies aangeven wanneer '
          + 'iedere bewoner meedeed.'
          : 'It stays a running total rather than a per-day count: the empty days '
          + 'between sign-ups would otherwise mark out exactly when each resident '
          + 'joined.')

  return `${how} ${why}`
}

/* Topic cloud, participation timeline and groups.
   Composed into the one-page dashboard; no page chrome of its own. */
export function VoiceSections({ data }: { data: any }) {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const num = useNum()

  const cloud = data.cloud?.cells ?? []
  const sized = cloud.filter((c: any) => assertPublishable(c) && (c.n ?? 0) > 0)
  const top = Math.max(1, ...sized.map((c: any) => c.n ?? 0))

  return (
    <>
      <div className="sectionhead"><span className="sectionhead__mark" />
        {nl ? 'Onderwerpen' : 'Topics'}
        <small>{nl ? 'grootte volgt het aantal bewoners' : 'size follows the number of residents'}</small>
      </div>
      <section className="card">
        <div className="cloud">
          {cloud.map((c: any) => {
            const ok = assertPublishable(c) && (c.n ?? 0) > 0
            const scale = ok ? 0.85 + ((c.n ?? 0) / top) * 1.5 : 0.8
            return (
              <span key={c.key}
                    className={`cloud__w${ok ? '' : ' cloud__w--muted'}`}
                    style={{ fontSize: `${scale}rem` }}
                    title={ok ? `${num(c.n)} ${nl ? 'bewoners' : 'residents'}`
                              : t('state.suppressedHelp')}>
                {nl ? c.label_nl : c.label_en}
                {ok && <sup className="num">{num(c.n)}</sup>}
              </span>
            )
          })}
        </div>
        <p className="figure__note muted small">
          <InfoIcon />
          {nl ? 'De woorden komen uit een vaste, handmatig vertaalde lijst, nooit uit wat bewoners zelf typten. Grijze woorden zijn genoemd door te weinig mensen om te tonen.'
              : 'The words come from a fixed, hand-translated list, never from what residents themselves typed. Grey words were raised by too few people to show.'}
        </p>
      </section>

      <div className="sectionhead"><span className="sectionhead__mark" />
        {nl ? 'Deelname over tijd' : 'Participation over time'}
        <small>{nl ? 'per dag, doorlopend totaal' : 'by day, running total'}</small>
      </div>
      <section className="card">
        {data.timeline ? (
          <>
            <CumulativeCurve points={data.timeline.points}
                             total={data.timeline.total}
                             roundingBase={data.timeline.rounding_base} />
            {/* Inside the branch: a caption describing how to read a curve that
                is not on screen is worse than no caption. */}
            <p className="figure__note muted small">
              <InfoIcon />
              {timelineNote(data.timeline.rounding_base, kFloor(), nl)}
            </p>
          </>
        ) : <p className="muted">{t('state.noData')}</p>}
      </section>

      <div className="sectionhead"><span className="sectionhead__mark" />
        {nl ? 'Groepen' : 'Groups'}
        <small>{nl ? 'waarin deze groep afwijkt van de rest' : 'where each group differs from the rest'}</small>
      </div>
      <div className="pcards">
        {(data.personas ?? []).map((p: any) => (
          <article className="pcard" key={p.key}>
            <Num className="pcard__n num" value={p.n} />
            {/* Both halves come from the API in both languages. Rendering
                `p.dimension` and `p.value` raw put "home type: home_5" on the
                card — a slug, in neither language. */}
            <div className="pcard__t">
              {nl ? p.dimension_nl : p.dimension_en}:{' '}
              <strong>{nl ? p.value_nl : p.value_en}</strong>
            </div>
            <div className="pcard__bar" />
            {p.traits.length ? (
              <ul className="pcard__traits">
                {p.traits.map((tr: any, i: number) => (
                  <li key={i}>{nl ? tr.label_nl : tr.label_en}</li>
                ))}
              </ul>
            ) : (
              <p className="muted small">
                {nl ? 'Geen kenmerk onderscheidt deze groep genoeg om te tonen.'
                    : 'No trait distinguishes this group enough to show.'}
              </p>
            )}
          </article>
        ))}
      </div>
      <p className="note note--inline">
        <InfoIcon />
        {nl ? 'Groepen zijn brede, vooraf goedgekeurde selecties, geen clusters. Clusteren op antwoorden levert hier 31 groepen op voor 40 mensen, waarvan 25 uit één persoon bestaan; zo\'n "cluster" is een individu met een etiket.'
            : 'Groups are broad, pre-cleared selections, not clusters. Clustering the answers here yields 31 groups across 40 people, 25 of them a single person; such a "cluster" is an individual with a label on it.'}
      </p>
    </>
  )
}

