import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../api/client'
import { InfoIcon, WarnIcon } from '../components/icons'

/* The method note.
 *
 * It exists because a portal that hides its own limits teaches an association
 * to over-trust it — but the previous version did worse than hide them. It
 * carried its own copy of the thresholds and told the reader that counts were
 * rounded to the nearest 5, that "≈15 means 13–17", and that individual areas
 * were withheld. The live build publishes exact, unsuppressed counts. Every one
 * of those sentences was false about the figures on the next tab.
 *
 * So this file states no fact of its own. Numbers, and the sentences that
 * describe them, come from /api/meta/methodology and /api/meta/data-quality,
 * both of which measure the LIVE cube. The only things written here are the
 * section titles and the row labels — UI chrome that cannot be wrong about the
 * data because it makes no claim about it. Where a label's meaning does depend
 * on a value (a k floor of 1 withholds nothing; a floor of 5 withholds a great
 * deal) the wording is computed from that value rather than chosen in advance.
 */
export function Method() {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const { data, isLoading } = useQuery({ queryKey: ['methodology'], queryFn: api.methodology })
  const { data: dq } = useQuery({ queryKey: ['dq'], queryFn: api.dataQuality })

  if (isLoading) return <p className="muted">{t('state.loading')}</p>
  if (!data) return null

  /** The bilingual pair for a key the API serves as `<key>_en` / `<key>_nl`. */
  const say = (key: string): string => data[`${key}_${nl ? 'nl' : 'en'}`] ?? ''

  const build = data.build ?? {}
  const placement = dq?.geography_placement ?? {}
  const excluded = dq?.geography_excluded ?? {}
  const repaired = dq?.geography_repaired ?? {}

  return (
    <div className="method">
      <header className="pagehead">
        <h1>{nl ? 'Hoe deze cijfers tot stand komen' : 'How these figures are produced'}</h1>
        <p className="muted">
          {nl
            ? 'Wat de aantallen in dit portaal precies betekenen, waar ze vandaan komen en wat er bewust niet in zit. Alles op deze pagina wordt uit de build gelezen die u nu bekijkt.'
            : 'What the numbers in this portal mean, where they come from, and what is deliberately not in them. Everything on this page is read from the build you are looking at.'}
        </p>
      </header>

      {/* The one thing a reader must know before reading a single figure. */}
      <div className="banner banner--info" role="note">
        <InfoIcon />
        <span>
          <strong>
            {data.exact_counts
              ? (nl ? 'Exacte aantallen. ' : 'Exact counts. ')
              : (nl ? 'Afgeronde aantallen. ' : 'Rounded counts. ')}
          </strong>
          {say('counts_policy')}
        </span>
      </div>

      <div className="kpis">
        <Fact value={data.respondents}
              label={nl ? 'Bewoners' : 'Residents'}
              note={nl ? 'met toestemming' : 'consented'} />
        <Fact value={data.areas_total}
              label={nl ? 'Postcodegebieden' : 'Postcode areas'}
              note={nl ? `${data.areas_single_respondent} met één bewoner`
                       : `${data.areas_single_respondent} hold one resident`} />
        {/* Thousands separator follows the reading language, or the plate says
            4,850 beside a paragraph that says 4.850. */}
        <Fact value={data.advice_total?.toLocaleString?.(nl ? 'nl-NL' : 'en-GB')
                     ?? data.advice_total}
              label={nl ? 'Maatregelen' : 'Measures'}
              note={nl ? 'referentie, geen bewonersdata' : 'reference, not resident data'} />
        <Fact value={`#${build.id ?? '—'}`}
              label={nl ? 'Build' : 'Build'}
              note={build.built_at ? ago(build.built_at, nl) : ''} />
      </div>

      {/* ---------------------------------------------------------------- */}
      <Head title={nl ? 'Wat een cijfer betekent' : 'What a number means'}
            note={nl ? 'noemers en de maatregelen die gelden'
                     : 'denominators and the controls in force'} />
      <section className="card">
        <p>{say('denominator_policy')}</p>
        <table className="ttwin">
          <thead>
            <tr>
              <th>{nl ? 'Regel' : 'Rule'}</th>
              <th className="ttwin__num">{nl ? 'Waarde' : 'Value'}</th>
              <th>{nl ? 'Wat dat hier doet' : 'What that does here'}</th>
            </tr>
          </thead>
          <tbody>
            {controls(data, nl).map(([rule, value, meaning]) => (
              <tr key={rule}>
                <th scope="row">{rule}</th>
                <td className="ttwin__num num">{value}</td>
                <td className="muted">{meaning}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="figure__note muted small">{say('filter_depth_rationale')}</p>
        <p className="muted small">{say('profile_note')}</p>
      </section>

      {/* ---------------------------------------------------------------- */}
      <Head title={nl ? 'Wie de cijfers beschrijven' : 'Who the numbers describe'}
            note={nl ? 'het cohort, en waar dat op de kaart terechtkomt'
                     : 'the cohort, and where it lands on the map'} />
      <section className="card">
        <p>{say('cohort_definition')}</p>
        <p>{say('geography_rationale')}</p>
        <p className="muted">{say('area_caveat')}</p>

        <table className="ttwin">
          <thead>
            <tr>
              <th>{nl ? 'Plaatsing op de kaart' : 'Placement on the map'}</th>
              <th className="ttwin__num">{nl ? 'Bewoners' : 'Residents'}</th>
            </tr>
          </thead>
          <tbody>
            {/* ONLY the three outcomes, because they partition the cohort and
                the column has to add up to it. The reject and repair codes are
                reasons for those outcomes, not further people, and a row of
                each here made the column sum to 43 out of 40. They go in the
                note below. `places` is excluded for the same reason: it counts
                AREAS. */}
            {(['city', 'region_only', 'unplaced'] as const)
              .filter((k) => placement[k] != null)
              .map((k) => (
                <tr key={k}>
                  <th scope="row">{PLACEMENT[k][nl ? 1 : 0]}</th>
                  <td className="ttwin__num num">{placement[k]}</td>
                </tr>
              ))}
          </tbody>
        </table>
        <p className="figure__note muted small">
          {nl
            ? `Resolutie: ${data.geography_resolution_nl} voor de regiolaag, ${data.area_resolution_nl} voor losse gebieden. `
            : `Resolution: ${data.geography_resolution} for the region layer, ${data.area_resolution} for individual areas. `}
          {Object.keys(excluded).length > 0 && (nl
            ? `Waarom een postcode onbruikbaar was: ${codes(excluded, nl)}. `
            : `Why a postcode could not be used: ${codes(excluded, nl)}. `)}
          {Object.keys(repaired).length > 0 && (nl
            ? `Vooraf hersteld: ${codes(repaired, nl)}. Een herstelde postcode is een plaatsing, geen uitsluiting — die bewoner telt overal gewoon mee.`
            : `Repaired before placing: ${codes(repaired, nl)}. A repair is a placement, not an exclusion — that resident still counts everywhere.`)}
        </p>
        {placement.lookup_error && (
          <div className="banner" role="note">
            <WarnIcon />
            <span>
              {nl
                ? 'De postcodeopzoeking is bij deze build mislukt; iedereen is teruggevallen op alleen de regio.'
                : 'The postcode lookup failed for this build, so everyone fell back to region only.'}
            </span>
          </div>
        )}
      </section>

      {/* ---------------------------------------------------------------- */}
      <Head title={nl ? 'Waar ze vandaan komen' : 'Where they come from'}
            note={nl ? 'herkomst van deze build' : 'provenance of this build'} />
      <section className="card">
        <p>{say('release_note')}</p>
        <p className="muted">{dq && (nl ? dq.answer_source_note_nl : dq.answer_source_note_en)}</p>
        <table className="ttwin">
          <tbody>
            <Row label="Build" value={`#${build.id ?? '—'}`} />
            <Row label={nl ? 'Gebouwd op' : 'Built at'}
                 value={build.built_at ? stamp(build.built_at, nl) : '—'} />
            <Row label={nl ? 'Bron' : 'Source'}
                 value={build.source_mode === 'real'
                   ? (nl ? 'echte antwoorden uit het onderzoek' : 'real study responses')
                   : (nl ? 'synthetische gegevens' : 'synthetic data')} />
            <Row label={nl ? 'Respondenten in deze build' : 'Respondents in this build'}
                 value={build.cohort_n} />
            <Row label={nl ? 'ETL-versie' : 'ETL version'} value={build.etl_version} />
            <Row label={nl ? 'Onderwerpenlijst (hash)' : 'Topic list (hash)'}
                 value={build.taxonomy_hash} />
            <Row label={nl ? 'Openbaarmakingsprofiel' : 'Disclosure profile'}
                 value={data.disclosure_profile} />
          </tbody>
        </table>
        <p className="figure__note muted small">
          {nl
            ? 'De hash identificeert de bevroren onderwerpenlijst. Verandert die, dan verandert de hash, en zijn twee builds niet meer op onderwerp vergelijkbaar.'
            : 'The hash identifies the frozen topic list. If the list changes the hash changes, and two builds are no longer comparable by topic.'}
        </p>
      </section>

      {/* ---------------------------------------------------------------- */}
      <Head title={nl ? 'Wat er niet in zit' : 'What is not in this data'}
            note={nl ? 'en wat u er dus niet uit kunt aflezen'
                     : 'and therefore cannot be read out of it'} />
      <section className="card">
        <p>{say('not_collected')}</p>
        <p>{say('free_text_policy')}</p>
        <p>{say('advice_source')}</p>
        <div className="banner" role="note">
          <WarnIcon /><span>{say('advice_caveat')}</span>
        </div>
      </section>
    </div>
  )
}

/* ------------------------------------------------------------------ pieces */

function Head({ title, note }: { title: string; note: string }) {
  return (
    <div className="sectionhead sectionhead--major">
      <span className="sectionhead__mark" />
      {title}
      <small>{note}</small>
    </div>
  )
}

function Fact({ value, label, note }: { value: any; label: string; note?: string }) {
  return (
    <div className="kpi">
      <div className="kpi__value num">{value ?? '—'}</div>
      <div className="kpi__label">{label}</div>
      {note && <div className="kpi__note">{note}</div>}
    </div>
  )
}

function Row({ label, value }: { label: string; value: any }) {
  return (
    <tr>
      <th scope="row">{label}</th>
      <td className="ttwin__num num">{value ?? '—'}</td>
    </tr>
  )
}

/* The disclosure controls, as the live build applies them.
 *
 * The MEANING column is derived from the value, never chosen alongside it. A
 * floor of 1 withholds nothing and a floor of 5 withholds most of this cohort's
 * areas; a table that names the threshold but describes the other profile's
 * behaviour is the exact failure this page is being rebuilt to fix.
 */
function controls(d: any, nl: boolean): [string, string, string][] {
  return [
    [nl ? 'Kleinste getoonde groep' : 'Smallest group shown', `${d.min_cell}`,
     d.min_cell <= 1
       ? (nl ? 'Geen groep wordt achtergehouden omdat die klein is.'
             : 'No group is withheld for being small.')
       : (nl ? `Groepen kleiner dan ${d.min_cell} worden niet getoond.`
             : `Groups smaller than ${d.min_cell} are withheld.`)],

    [nl ? 'Bij gezondheidsvragen' : 'For health questions', `${d.min_cell_health}`,
     d.min_cell_health <= 1
       ? (nl ? 'Bijzondere persoonsgegevens, hier zonder extra drempel.'
             : 'Special-category data, with no extra floor here.')
       : (nl ? 'Bijzondere persoonsgegevens; hogere drempel.'
             : 'Special-category data; a higher floor.')],

    [nl ? 'Minimale selectiegrootte' : 'Minimum selection size', `${d.cohort_floor}`,
     d.cohort_floor <= 1
       ? (nl ? 'Elke selectie met minstens één bewoner rapporteert.'
             : 'Any selection with at least one resident still reports.')
       : (nl ? 'Daaronder wordt de hele pagina verborgen.'
             : 'Below this the whole page is withheld.')],

    [nl ? 'Afronding' : 'Rounding', `${d.rounding_base}`,
     d.rounding_base <= 1
       ? (nl ? 'Geen. Aantallen worden gepubliceerd zoals ze zijn.'
             : 'None. Counts are published as they stand.')
       : (nl ? `Aantallen afgerond op veelvouden van ${d.rounding_base}.`
             : `Counts rounded to a multiple of ${d.rounding_base}.`)],

    [nl ? 'Percentages vanaf' : 'Percentages from', `n≥${d.pct_min_denominator}`,
     d.pct_min_denominator <= 1
       ? (nl ? 'Percentages worden bij elke omvang getoond.'
             : 'Percentages are shown at any size.')
       : (nl ? 'Daaronder geen percentages.' : 'No percentages below this.')],

    [nl ? 'Publicatiedrempel' : 'Publication gate', `${d.publication_gate}`,
     d.publication_gate <= 1
       ? (nl ? 'Cijfers verversen bij elke herbouw.'
             : 'Figures advance on every rebuild.')
       : (nl ? `Cijfers verversen pas na ${d.publication_gate} nieuwe bewoners.`
             : `Figures advance only after ${d.publication_gate} new residents.`)],

    [nl ? 'Maximaal aantal filters' : 'Maximum filters', `${d.max_filter_depth}`,
     nl ? `Hoogstens ${d.max_filter_depth} filters tegelijk.`
        : `At most ${d.max_filter_depth} filters at once.`],
  ]
}

/* Reason codes from the geography resolver (etl/maihome_etl/geo.py, GeoReject).
 * An unknown code still renders — as its own code, so a new one is visible
 * rather than silently dropped from the table. */
const REASONS: Record<string, [string, string]> = {
  recovered_pc4: ['full postcode given, letters discarded',
                  'volledige postcode opgegeven, letters weggelaten'],
  missing: ['no postcode given', 'geen postcode opgegeven'],
  not_a_postcode: ['not a postcode', 'geen postcode'],
  unknown_country: ['country could not be resolved', 'land niet te herleiden'],
  out_of_range: ['outside the studied range', 'buiten het onderzochte bereik'],
}

const PLACEMENT: Record<string, [string, string]> = {
  city: ['Placed on their postcode area', 'Geplaatst op hun postcodegebied'],
  region_only: ['Region only — no centroid for that postcode',
                'Alleen regio — geen centroïde voor die postcode'],
  unplaced: ['No usable postcode', 'Geen bruikbare postcode'],
}

function reason(code: string, nl: boolean): string {
  return REASONS[code]?.[nl ? 1 : 0] ?? code.replace(/_/g, ' ')
}

/** "not a postcode (2); country could not be resolved (1)" — the counts a
 *  reason-code map carries, without ever showing the offending value (PRIV-25
 *  is enforced server-side; this only renders what arrives). */
function codes(o: Record<string, number>, nl: boolean): string {
  return Object.entries(o).map(([c, n]) => `${reason(c, nl)} (${n})`).join('; ')
}

function stamp(iso: string, nl: boolean): string {
  return new Date(iso).toLocaleString(nl ? 'nl-NL' : 'en-GB',
    { dateStyle: 'medium', timeStyle: 'short' })
}

/** How old the build is. A method note whose provenance carries no age lets a
 *  stale cube pass for a fresh one. */
function ago(iso: string, nl: boolean): string {
  const hours = Math.floor((Date.now() - new Date(iso).getTime()) / 3_600_000)
  if (hours < 1) return nl ? 'zojuist gebouwd' : 'built just now'
  if (hours < 24) return nl ? `${hours} uur geleden` : `${hours}h ago`
  const days = Math.floor(hours / 24)
  return nl ? `${days} ${days === 1 ? 'dag' : 'dagen'} geleden`
            : `${days} ${days === 1 ? 'day' : 'days'} ago`
}
