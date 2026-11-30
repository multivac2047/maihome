import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../api/client'
import { useCohort } from '../app/cohort'
import { RegionMap } from '../map/RegionMap'
import { InfoIcon, LockIcon, WarnIcon } from '../components/icons'
import { Num, plain } from '../components/Num'
import { Partners } from '../components/Partners'
import { DashboardPanels, Kpis } from './Dashboard'
import { InsightsSections } from './Insights'
import { VoiceSections } from './Voice'

/* One page.
 *
 * The researcher's original HTML was a single scroll divided by section
 * headings; the seven tabs were my invention and they fragmented the story —
 * an asset manager reading "what do residents need" had to leave the page to
 * see where those residents are.
 *
 * The selection therefore applies to everything below it at once, which is only
 * coherent because it is all one document. Two axes reach the API: `cohort`
 * carries the region, `areas` carries the set of postcodes, and both are part
 * of every query key so a change to either refetches the whole page rather than
 * leaving one panel describing a different set of people from its neighbour.
 */
export function OnePage() {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const { cohort, region, setRegion, areas, setAreas, clearAll } = useCohort()

  /* keepPreviousData is load-bearing, not a nicety. Without it a new query key
     is pending with no data, the `isLoading` branch below returns a bare
     "loading" line, and React unmounts the whole page — taking the map's zoom,
     its pan and the text in its search box with it. Selecting a second area
     then meant re-finding the first one on a map that had jumped back to 1x. */
  const keep = { placeholderData: keepPreviousData }
  const dash = useQuery({ queryKey: ['dashboard', cohort, areas], queryFn: () => api.dashboard(cohort, areas), ...keep })
  const ins = useQuery({ queryKey: ['insights', cohort, areas], queryFn: () => api.insights(cohort, areas), ...keep })
  const voice = useQuery({ queryKey: ['voice', cohort, areas], queryFn: () => api.voice(cohort, areas), ...keep })
  /* The postcode vocabulary, and NOT narrowed by the selection. The map has to
     keep drawing every area while you pick among them — a picker that deletes
     the options you have not chosen yet cannot be used to choose a second one.
     /api/filters exists for exactly this and its counts are the whole cohort's,
     so the plate's shape never depends on what is currently selected. */
  const vocab = useQuery({ queryKey: ['filters'], queryFn: api.filters, staleTime: Infinity })

  if (dash.isLoading) return <p className="muted">{t('state.loading')}</p>
  if (dash.isError || !dash.data) return <p className="muted">{t('state.error')}</p>

  /* A dead end used to be a dead end. Both the empty case and the thin case
     replaced the ENTIRE page with a card, which takes away the map — the one
     control that could undo the selection — and leaves a "Clear selection"
     button as the only exit, discarding work rather than letting the reader
     adjust it. Two filters that do not overlap is an ordinary mistake to make
     and should be an ordinary one to correct.

     So the plate stays. The map keeps drawing the whole vocabulary (its places
     come from /api/filters, which is never narrowed), the chips keep showing
     what is selected, and the notice sits where the panels would have been. */
  const dead = dash.data.cohort_suppressed
  const emptySelection = dead && dash.data.reason_code === 'cohort_empty'

  const geo = dash.data.geography

  /* keepPreviousData means the page keeps showing the OLD selection's figures
     while the new ones are in flight — correct, because the alternative is
     unmounting the map. The cost is that for a few hundred milliseconds every
     plate states something that is no longer true, and says so in a completely
     confident voice. `is-recomputing` softens them for exactly that window, so
     the reader can see the page thinking rather than wonder whether their click
     registered. The counts then travel to their new values on arrival. */
  const recomputing = dash.isFetching || ins.isFetching || voice.isFetching

  return (
    <div className={`dash${recomputing ? ' is-recomputing' : ''}`}>
      {dash.data.demonstration && (
        <div className="banner" role="note">
          <WarnIcon /><span><strong>{t('demo.title')}</strong> {t('demo.body')}</span>
        </div>
      )}

      {(region || areas.length > 0) && (
        <button className="chipfilter chipfilter--lg" onClick={clearAll}>
          {nl ? 'Gefilterd op' : 'Filtered to'}:{' '}
          <strong>{[region, ...areas].filter(Boolean).join(', ')}</strong>
          <span aria-hidden="true"> ×</span>
        </button>
      )}

      <Kpis k={dash.data.kpi} />

      {/* Geography leads, full width. It is the frame for everything below:
          the reader chooses areas here and the whole page follows.

          The map is drawn even when the region CHOROPLETH is suppressed. Narrow
          to one postcode and the region partition stops being publishable, but
          the plate must stay on screen — it is where the selection lives, and a
          reader who has just filtered themselves into a corner needs the
          control that got them there in order to get out. */}
      <Section title={nl ? 'Waar bewoners wonen' : 'Where residents live'}
               note={nl ? 'kies een of meer gebieden om de hele pagina te filteren'
                        : 'choose one or more areas to filter the whole page'} />
      <section className="card card--map">
        <RegionMap cells={geo && !geo.suppressed ? geo.cells : []}
                   places={vocab.data?.areas}
                   areas={areas} onAreas={setAreas}
                   regionVocab={vocab.data?.dimensions?.region}
                   selected={region} onSelect={setRegion}
                   aside={<AreaNeeds data={dash.data} region={region} areas={areas} />} />
        {geo?.suppressed && (
          <p className="map__suppressed"><LockIcon />
            <span>{nl ? geo.note_nl : geo.note_en}</span>
          </p>
        )}
      </section>

      {dead ? (
        <div className="card cohortSuppressed">
          {emptySelection ? <InfoIcon /> : <LockIcon />}
          <h2>{emptySelection ? t('state.cohortEmpty') : t('state.cohortSuppressed')}</h2>
          <p className="muted">
            {emptySelection ? t('state.cohortEmptyHelp') : t('state.cohortSuppressedHelp')}
          </p>
          <button className="btn btn--sm" onClick={clearAll}>
            {nl ? 'Selectie wissen' : 'Clear selection'}
          </button>
        </div>
      ) : (
       <>
      <Section title={nl ? 'Wat we zien' : 'What we see'}
               note={nl ? 'behoeften, apparaten, onderwerpen, toon en veiligheid'
                        : 'needs, devices, topics, tone and safety'} />
      <DashboardPanels data={dash.data} />

      <Section title={nl ? 'Behoeften en de kloof' : 'Needs and the gap'}
               note={nl ? 'met een voorbeeldmaatregel per behoefte'
                        : 'with an example measure per need'} />
      {ins.data && !ins.data.cohort_suppressed
        ? <InsightsSections data={ins.data} />
        : <p className="muted small">{t('state.suppressedHelp')}</p>}

      <Section title={nl ? 'De stem van bewoners' : 'The resident voice'}
               note={nl ? 'onderwerpen, deelname over tijd, groepen'
                        : 'topics, participation over time, groups'} />
      {voice.data && !voice.data.cohort_suppressed
        ? <VoiceSections data={voice.data} />
        : <p className="muted small">{t('state.suppressedHelp')}</p>}
       </>
      )}

      <Partners compact />
    </div>
  )
}

/** What the currently selected areas ask for. Sits beside the map so the click
 *  has a visible consequence in the same eyeline, and so the column carries
 *  content rather than whitespace. This is the payoff for the whole selection
 *  mechanism: an association ticks off its stock and reads what those residents
 *  need, without leaving the drawing. */
function AreaNeeds({ data, region, areas }: { data: any; region: string | null; areas: string[] }) {
  const { i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const cells = (data.needs?.cells ?? [])
    .filter((c: any) => c.n != null && c.n > 0)
    .sort((a: any, b: any) => b.n - a.n)
    .slice(0, 5)
  const denom = data.needs?.denominator ?? data.cohort_n
  // The heading names the selection rather than saying "the selection", so a
  // screenshot of this column is still readable a week later.
  /* Both axes, when both are active. This named only the areas, so a page
     filtered to region BE-2 AND postcode 3500 was headed "What 3500 asks for"
     while the figures underneath described the intersection — a smaller set
     than the heading claims, and the reader has no way to see the difference. */
  const areaLabel = areas.length
    ? (areas.length <= 3 ? areas.join(', ')
      : (nl ? `${areas.length} gebieden` : `${areas.length} areas`))
    : null
  const what = [region, areaLabel].filter(Boolean).join(nl ? ' en ' : ' and ')
    || null
  if (!cells.length) return null
  return (
    <div className="areaneeds">
      <div className="areaneeds__h">
        {what
          ? (nl ? `Wat ${what} vraagt` : `What ${what} asks for`)
          : (nl ? 'Wat bewoners vragen' : 'What residents ask for')}
        <span className="num">n=<Num value={denom} format={plain} /></span>
      </div>
      <ul className="areaneeds__list">
        {cells.map((c: any) => (
          <li key={c.key}>
            <span className="areaneeds__bar"
                  style={{ width: `${Math.max(8, (c.n / cells[0].n) * 100)}%` }} />
            <span className="areaneeds__lab">{nl ? c.label_nl : c.label_en}</span>
            <Num className="areaneeds__n num" value={c.n} />
          </li>
        ))}
      </ul>
    </div>
  )
}

function Section({ title, note }: { title: string; note: string }) {
  return (
    <div className="sectionhead sectionhead--major">
      <span className="sectionhead__mark" />
      {title}
      <small>{note}</small>
    </div>
  )
}
