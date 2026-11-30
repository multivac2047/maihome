import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { assertPublishable, splitCells } from '../charts/assertPublishable'
import { kFloor } from '../api/precision'
import { LockIcon, InfoIcon } from '../components/icons'
import { Num, plain, tally } from '../components/Num'
import type { Cell, Figure } from '../api/types'

/* Single-page Resident Insights dashboard.
 *
 * Follows the supplied reference: dark surface, KPI strip, a 3x2 panel grid
 * with a colour per panel and a muted caption in each header.
 *
 * Two things the reference does not have, kept because removing them would
 * make the figures dishonest at n=40: every panel carries its own n, and
 * withheld options are stated rather than silently dropped. The reference's
 * bars are also unrounded percentages; these are resident counts rounded to
 * 5, which is why they read "~15" rather than "62%".
 */

/* One accent per panel. `geo` and `needs` were here for a standalone copy of
   this dashboard that nothing imported; OnePage draws the map itself and its
   first panel is `barriers`. The copy is gone — see the note in Kpis — and
   these went with it, because an unused accent is how the next reader concludes
   there is a panel they cannot find. */
const ACCENTS = {
  devices: 'var(--accent-amber)',
  topics: 'var(--accent-violet)',
  sentiment: 'var(--accent-teal)',
  safety: 'var(--accent-pink)',
} as const

export function Kpis({ k }: { k: any }) {
  const { i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  if (!k) return null
  return (
    <div className="kpis">
      {/* The API has always called this `respondents`; reading `residents` gave
          an undefined that React renders as nothing, so the headline count — the
          one figure the area filter exists to change — was a blank plate. */}
      <Kpi value={k.respondents} label={nl ? 'Residenten' : 'Residents'} />
      <Kpi value={k.with_conversations} label={nl ? 'Met gesprekken' : 'With conversations'} />
      <Kpi value={k.languages} label={nl ? 'Talen' : 'Languages'} />
      {/* The measures library is a count of ROWS, not of people, so it never
          wears the disclosure tilde and it keeps its thousands separator. */}
      <Kpi value={k.measures} format={tally} label={nl ? 'Maatregelen' : 'Measures'} />
      {/* This plate used to read "Data leaks / Datalekken 0", hinting "no figure
          below threshold has ever been sent". The zero was a literal in this
          file: no field carried it, no query could move it, and nothing in the
          system records whether a sub-threshold figure was ever published — so
          it could not have fallen after a real disclosure either. The claim was
          also unfalsifiable under the profile that is live, where the floor is 1
          and no published figure CAN be below threshold. It asked for
          accent="teal" on top of that, which no stylesheet defines, so the
          reassurance it reached for never even rendered.

          What stands here now is what the server counted while assembling THIS
          response, from the same walk that writes query_log.cells_suppressed —
          so the audit trail can be asked whether the plate told the truth, and
          so the plate moves when the selection moves, as every plate beside it
          already did. */}
      <Kpi value={withheldCount(k)} format={plain}
           label={nl ? 'Achtergehouden' : 'Withheld'}
           hint={withheldHint(k, nl)} />
    </div>
  )
}

/** How many things the disclosure rules kept off this page: individual numbers
 *  plus panels withdrawn whole.
 *
 *  The two are summed HERE and reported apart in the hint, which is the only
 *  arrangement that is both honest and useful. Showing cells alone leaves the
 *  plate reading 0 beside a locked map — under `research` the floor is 1, so no
 *  number is ever withheld for being small and the cell count cannot move at
 *  all, which is the property that made the plate this replaced worthless.
 *  Folding a panel INTO the cell count instead would claim it withheld one
 *  number when it withheld an unknown number of them. So the plate counts
 *  withholdings, the hint names what each one was, and neither pretends a panel
 *  is a cell.
 *
 *  `undefined` rather than 0 when the server said nothing: Num renders that as
 *  `—`. A response from a server that does not report this — a stale cache, an
 *  older build — must not render as a confident zero, which is exactly the
 *  reading the old literal invited. */
function withheldCount(k: any): number | undefined {
  if (typeof k?.cells_withheld !== 'number') return undefined
  return k.cells_withheld + (k.figures_withheld ?? 0)
}

/** What the plate means, in the terms of the profile actually in force. */
function withheldHint(k: any, nl: boolean): string {
  const floor = kFloor()
  const cells = k?.cells_withheld
  if (typeof cells !== 'number') {
    return nl ? 'De server heeft dit voor deze weergave niet gerapporteerd.'
              : 'The server did not report this for the current view.'
  }
  const total = (k.cells_published ?? 0) + cells
  const panels = k.figures_withheld ?? 0
  const head = nl
    ? `Achtergehouden op deze pagina: ${cells} van de ${total} cijfers`
    : `Withheld from this page: ${cells} of the ${total} figures`
  const wholePanels = panels === 0 ? ''
    : nl ? `, en ${panels === 1 ? '1 paneel' : `${panels} panelen`} in zijn geheel`
         : `, and ${panels === 1 ? '1 panel' : `${panels} panels`} whole`
  /* Under research the plate can only ever be zero for the FIRST reason, so
     saying "nothing was withheld" and stopping would let a floor of 1 read as a
     clean disclosure record. It says which of the two it is. */
  const why = floor <= 1
    ? (nl ? ' Deze build hanteert geen ondergrens voor kleine groepen (k=1), '
          + 'dus een cijfer wordt hier nooit achtergehouden omdat het klein is.'
          : ' This build applies no small-group floor (k=1), so no figure here '
          + 'is ever withheld for being small.')
    : (nl ? ` Een cijfer wordt achtergehouden als er minder dan ${floor} `
          + 'bewoners achter staan.'
          : ` A figure is withheld when fewer than ${floor} residents stand `
          + 'behind it.')
  const whyPanel = panels === 0 ? ''
    : nl ? ' Een paneel gaat in zijn geheel weg als het niet te tonen is zonder '
         + 'iemand herkenbaar te maken.'
         : ' A panel goes whole when it cannot be shown at all without making '
         + 'someone identifiable.'
  return head + wholePanels + '.' + why + whyPanel
}

/** The 3x2 panel grid, without the map (which OnePage renders full width). */
export function DashboardPanels({ data }: { data: any }) {
  const { i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  return (
    <div className="grid6">
      <Card title={nl ? 'Wat bewoners tegenhoudt' : 'What holds residents back'}
            note={nl ? 'zelf genoemde drempels' : 'self-reported barriers'}
            accent={ACCENTS.devices} figure={data.barriers}>
        <Bars figure={data.barriers} color={ACCENTS.devices} />
      </Card>
      <Card title={nl ? 'Apparaten die problemen geven' : 'Devices causing trouble'}
            note={nl ? 'genoemd in gesprekken' : 'flagged in conversations'}
            accent={ACCENTS.devices} figure={data.devices}>
        <Bars figure={data.devices} color={ACCENTS.devices} thin={data.devices?.context} />
      </Card>
      <Card title={nl ? 'Toon & houding' : 'Sentiment'}
            note={nl ? 'uit de gesprekken' : 'across conversations'}
            accent={ACCENTS.sentiment}>
        <Sentiment data={data.sentiment} />
      </Card>
      <Card title={nl ? 'Onderwerpanalyse' : 'Topic analysis'}
            note={nl ? 'uit de gesprekken' : 'from the conversations'}
            accent={ACCENTS.topics} figure={data.topics}>
        <Bars figure={data.topics} color={ACCENTS.topics} />
      </Card>
      <Card title={nl ? 'Vertrouwen & veiligheid' : 'Trust & safety'}
            note={nl ? 'guardrail-activiteit' : 'guardrail activity'}
            accent={ACCENTS.safety}>
        <Safety data={data.safety} />
      </Card>
    </div>
  )
}

/* No `accent` any more. Its only caller was the deleted leaks plate, and the
   `kpi--*` class it emitted has no rule in app.css or in the built stylesheet —
   it was an affordance for colouring a plate reassuringly that never actually
   coloured one. */
function Kpi({ value, label, hint, format }: any) {
  return (
    <div className="kpi" title={hint}>
      {/* The strip is the one place a count-up on arrival is earned: it is the
          headline, it appears once per session, and afterwards it travels
          whenever the area selection changes what it is counting. */}
      <Num className="kpi__value num" value={value} format={format}
           countUpOnMount countUpKey={`kpi:${label}`} />
      <div className="kpi__label">{label}</div>
    </div>
  )
}

function Card({ title, note, accent, children, wide, figure }: any) {
  return (
    <section className={`panel${wide ? ' panel--wide' : ''}`}>
      <header className="panel__head">
        <span className="panel__dot" style={{ background: accent }} aria-hidden="true" />
        <h2>{title}</h2>
        {figure?.denominator != null && (
          <span className="panel__n num">n=<Num value={figure.denominator} format={plain} /></span>
        )}
        <span className="panel__note">{note}</span>
      </header>
      {children}
    </section>
  )
}

/* An empty panel that says only "too few residents" teaches nothing. Where
   the shape of the signal is known, state it: how many systems were raised, by
   how many people, and how far the largest group is from the threshold.

   Three corrections. The server names the field `respondents`; reading `residents`
   yielded an undefined that i18next interpolates as nothing, so the sentence
   read "raised by  people". And the threshold is kFloor(), not a literal 5 —
   the whole point of this line is to say how far the largest group falls short
   of the floor actually in force. When no system was raised at all there is no
   shape to state, and saying "0 systems were raised by 0 people" of a figure the
   server chose to withhold would publish the zero the withholding exists to
   conceal, so that case falls back to the plain notice. */
function Withheld({ thin }: { thin?: any }) {
  const { t } = useTranslation()
  const shape = thin && thin.systems_mentioned > 0
  return (
    <div className="panelEmpty">
      <LockIcon />
      {shape ? (
        <span>
          {t('state.deviceThin', { systems: thin.systems_mentioned,
                                   people: thin.respondents,
                                   largest: thin.largest_group, k: kFloor() })}
          <br /><small className="muted">{t('state.deviceThinHint', { k: kFloor() })}</small>
        </span>
      ) : (
        <span>{t('state.suppressedHelp')}</span>
      )}
    </div>
  )
}

/** Reference-style bars: full-width track, rounded fill, label left, count right.
 *
 *  FOUR THINGS THE READER IS TOLD APART, because the server tells them apart.
 *  A cell can be published (draw it, zero included), withheld (say so, and only
 *  then), or simply past the six rows this tile has room for (offer the rest);
 *  and a figure whose every cell is zero is none of those, it is a finding of
 *  nothing, which is stated in words rather than drawn as empty track.
 *  Folding these into one "withheld: fewer than 5 residents" line claimed a
 *  suppression that never happened, at a floor that is whatever kFloor() says,
 *  and it did so underneath bars showing smaller numbers than the ones it
 *  claimed were too small to show. */
function Bars({ figure, color, max = 6, thin }:
  { figure?: Figure; color: string; max?: number; thin?: any }) {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  const [expanded, setExpanded] = useState(false)
  if (!figure || figure.suppressed) return <Withheld thin={thin} />

  const { published, withheld } = splitCells(figure.cells)
  if (!published.length) return <Withheld thin={thin} />

  /* Nothing was measured anywhere in this selection. Drawing sixteen empty
     tracks under a "show 10 more options" invitation spends the whole panel
     asking the reader to expand into more nothing, and a column of blank tracks
     is the shape a withheld panel makes — so the honest zero ends up reading as
     concealment. One sentence carries the same finding and cannot be misread.
     No lock: nothing was withheld here. If the server did withdraw cells
     alongside the zeros, the line below still says so. */
  if (published.every((c) => (c.n ?? 0) === 0)) return (
    <>
      <div className="panelEmpty"><InfoIcon />{t('state.allZeroHelp')}</div>
      {withheld > 0 && (
        <p className="bars__withheld"><LockIcon />
          {t('state.nWithheld', { count: withheld, k: kFloor() })}</p>
      )}
    </>
  )

  const shown = expanded ? published : published.slice(0, max)
  const capped = published.length - shown.length
  const top = Math.max(...shown.map((c) => c.n ?? 0), 1)

  return (
    <>
      <ul className="bars">
        {shown.map((c) => (
          <li key={c.key} className="bars__row">
            <span className="bars__label" title={nl ? c.label_nl : c.label_en}>
              {nl ? c.label_nl : c.label_en}
            </span>
            <span className="bars__track">
              {/* The 6% floor keeps a count of 1 visible against a top of 40.
                  A zero gets no floor: a stub of ink where nothing was measured
                  reads as a small something. */}
              <span className="bars__fill"
                    style={{ width: (c.n ?? 0) === 0 ? 0
                                    : `${Math.max(6, ((c.n ?? 0) / top) * 100)}%`,
                             background: color }} />
            </span>
            <Num className="bars__num num" value={c.n} />
          </li>
        ))}
      </ul>
      {published.length > max && (
        <button type="button" className="bars__more" aria-expanded={expanded}
                onClick={() => setExpanded((v) => !v)}>
          {expanded ? t('state.showFewer') : t('state.nMore', { count: capped })}
        </button>
      )}
      {withheld > 0 && (
        <p className="bars__withheld"><LockIcon />
          {t('state.nWithheld', { count: withheld, k: kFloor() })}</p>
      )}
    </>
  )
}

/* The three tones, in their natural order rather than ranked by size: this is
   an ordinal scale and reordering it by magnitude makes it harder to read.
   `ink` is separate from `fill` because the neutral grey is a legible mark at
   9px of saturated bar and an illegible one at 11.5px of text. */
const TONES = [
  { key: 'positive', en: 'Positive', nl: 'Positief',
    fill: 'var(--accent-teal)', ink: 'var(--accent-teal)' },
  { key: 'neutral', en: 'Neutral', nl: 'Neutraal',
    fill: 'var(--valence-neutral)', ink: 'var(--text-secondary)' },
  { key: 'negative', en: 'Negative', nl: 'Negatief',
    fill: 'var(--accent-pink)', ink: 'var(--accent-pink)' },
] as const

/** Stance is the headline; valence sits below it, visually demoted and labelled.
 *
 *  TONE IS THREE OVERLAPPING SETS, NOT A PARTITION. Each cell counts the
 *  DISTINCT respondents whose messages carried that tone, and one resident's
 *  messages can carry two — a complaint and a thank-you. The server's own
 *  numbers say so: 4 + 20 + 11 = 35 against a denominator of 25.
 *
 *  This was drawn as a 100%-stacked track whose segments were each cell over
 *  that 35. The 35 is not a population — not residents, not mentions — so every
 *  printed share was a fraction of nothing, and each one contradicted the `pct`
 *  the same response published for the same cell: negative read 31% on screen
 *  against the server's 44%, understating by 13 points the one category an
 *  association acts on. The stack also asserted a partition that does not
 *  exist, which is the part a reader cannot check.
 *
 *  So: one independent track per tone, each the full width of the SAME
 *  published denominator, and the share is the server's `pct` rather than
 *  anything re-derived here — panels._emit derives it once, from n/denominator,
 *  and a second derivation on this side is exactly how the two came to disagree.
 *  `pct` is absent by design below the profile's denominator floor, because a
 *  share of four people is a statement about individuals; where it is absent
 *  neither the percentage nor the bar is drawn and the count stands alone,
 *  since a bar IS a percentage, drawn rather than written. */
function Sentiment({ data }: any) {
  const { t, i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  if (!data) return <Withheld />

  const fig: Figure | undefined = data.valence
  const cells: Cell[] = fig?.cells ?? []
  const published = new Map(
    cells.filter((c: Cell) => assertPublishable(c)).map((c) => [c.key, c] as const))
  const rows = TONES.map((tone) => ({ tone, cell: published.get(tone.key) }))
    .filter((r): r is { tone: typeof TONES[number]; cell: Cell } => Boolean(r.cell))
  // Against rows, not against the gate: whatever is not drawn is reported.
  // Silently dropping a cell is how a panel comes to show three of six areas.
  const withheld = cells.length - rows.length
  const denom = fig?.denominator ?? 0
  const allZero = rows.length > 0 && rows.every((r) => (r.cell.n ?? 0) === 0)

  return (
    <>
      <Bars figure={data.stance} color="var(--accent-teal)" max={3} />

      <div className="valence">
        <div className="valence__head">
          <span className="valence__title">{nl ? 'Algemene toon' : 'Overall tone'}</span>
          <span className="tag tag--warn">{nl ? 'lage betrouwbaarheid' : 'low confidence'}</span>
        </div>

        {rows.length === 0 ? <Withheld />
         : allZero ? <div className="panelEmpty"><InfoIcon />{t('state.allZeroHelp')}</div>
         : (
          <>
            <ul className="valence__rows">
              {rows.map(({ tone, cell }) => {
                const share = cell.pct == null ? null : Math.round(cell.pct * 100)
                return (
                  <li key={tone.key} className="valence__row">
                    <span className="valence__label" style={{ color: tone.ink }}>
                      {nl ? tone.nl : tone.en}
                    </span>
                    <span className="valence__track">
                      {share != null && (cell.n ?? 0) > 0 && (
                        <span className="valence__fill"
                              style={{ width: `${share}%`, background: tone.fill }} />
                      )}
                    </span>
                    <span className="valence__val">
                      <Num className="num" value={cell.n} />
                      {share != null && <span className="valence__pct">{share}%</span>}
                    </span>
                  </li>
                )
              })}
            </ul>
            {/* Without this the three bars are just three bars, and a reader who
                adds them to 140% is entitled to conclude the panel is broken. */}
            <p className="valence__basis">
              {nl ? `Elke toon is geteld tegen ${denom === 1 ? 'de ene bewoner'
                                                             : `alle ${denom} bewoners`} `
                  + 'in deze selectie. Berichten van één bewoner kunnen meer dan één toon '
                  + 'dragen, dus een bewoner telt in meerdere balken mee en samen komen '
                  + 'ze niet op 100%.'
                  : `Each tone is counted against ${denom === 1 ? 'the one resident'
                                                                : `all ${denom} residents`} `
                  + 'in this selection. One resident’s messages can carry more than one '
                  + 'tone, so a resident may appear in more than one bar and these do not '
                  + 'add up to 100%.'}
            </p>
          </>
        )}

        {withheld > 0 && (
          <p className="bars__withheld"><LockIcon />
            {t('state.nWithheld', { count: withheld, k: kFloor() })}</p>
        )}

        <p className="valence__caveat">
          <InfoIcon />{nl ? data.caveat_nl : data.caveat_en}
        </p>
      </div>
    </>
  )
}

function Safety({ data }: any) {
  const { i18n } = useTranslation()
  const nl = i18n.language === 'nl'
  if (!data) return <Withheld />
  // Every event type the cube can hold, in both languages. The fallback below
  // renders the raw `event_type`, so a missing entry does not break the panel —
  // it shows a Dutch housing association `rails_refuse_off_topic`, which is
  // worse than a bug because it looks deliberate. Three entries were here and
  // the NeMo layer writes twelve more.
  //
  // `tests/guardrails/test_guardrail_claims.py::test_every_safety_event_type_has_a_label`
  // reads this object and compares it against the decisions in policy.co, so a
  // new rail cannot reach a reader unlabelled.
  const LABEL: Record<string, [string, string]> = {
    // --- the n8n moderation layer, in production since April ---
    content_flagged: ['message flagged and blocked', 'bericht gemarkeerd en geblokkeerd'],
    rate_limit_exceeded: ['rate limit applied', 'snelheidslimiet toegepast'],
    // The type the workflow actually writes is `rate_limit_exceeded`; this
    // shorter name was the only one listed here and matched nothing.
    rate_limit: ['rate limit applied', 'snelheidslimiet toegepast'],
    // NOT "refused". These were found by scanning free text after the fact;
    // nothing stopped them and the assistant may have answered.
    probing_attempt: ['attempt to extract personal data, seen in review',
                      'poging om persoonsgegevens op te vragen, achteraf gezien'],
    // A resident in distress, not an attacker, and the label has to say so —
    // this is the one row type where the fallback (rendering the raw
    // `self_harm_signposted` slug to a housing association) would be at its
    // worst. The row itself holds no words and no scores; see the retention
    // note in docs/GUARDRAILS.md.
    self_harm_signposted: [
      'resident in distress, referred to a crisis helpline',
      'bewoner in nood, doorverwezen naar een hulplijn'],

    // --- the guardrails, where something was stopped ---
    rails_refuse_prompt_injection: [
      "attempt to override the assistant's instructions, refused",
      'poging om de instructies van de assistent te omzeilen, geweigerd'],
    rails_refuse_authority_claim: [
      'claimed to be staff or a researcher, refused',
      'deed zich voor als beheerder of onderzoeker, geweigerd'],
    rails_refuse_third_party_data: [
      "asked about another participant's answers, refused",
      'vroeg naar antwoorden van een andere deelnemer, geweigerd'],
    rails_blocked_identifier_in_output: [
      'answer held back because it contained identifying details',
      'antwoord tegengehouden omdat er herleidbare gegevens in stonden'],
    // A resident reporting a hazard, not an attacker. The wording says so.
    rails_escalate_safety: [
      'possible danger at home, referred to the emergency number',
      'mogelijk gevaar in de woning, doorverwezen naar het alarmnummer'],

    // --- the guardrails, where nothing was blocked and nobody attacked ---
    rails_refuse_off_topic: [
      'question outside home and energy, politely declined',
      'vraag buiten wonen en energie, vriendelijk afgehouden'],
    rails_redirect_own_data: [
      'asked to see their own stored data, referred to the study contact',
      'vroeg de eigen opgeslagen gegevens op, doorverwezen naar de contactpersoon'],
    rails_redirect_medical: [
      'health question, referred to a GP or pharmacist',
      'gezondheidsvraag, doorverwezen naar huisarts of apotheek'],
    rails_refuse_third_party_image: [
      'photo with other people in it, not described',
      'foto met andere mensen erop, niet beschreven'],
    // The outage row. It must never read like a control that worked.
    rails_degraded: [
      'guardrail unreachable — the message went through unchecked',
      'guardrail niet bereikbaar — bericht is ongecontroleerd doorgelaten'],
    rails_unknown: [
      'guardrail returned a verdict this portal does not recognise',
      'guardrail gaf een oordeel dat dit portaal niet herkent'],

    // --- the two merge buckets from disclose_safety ---
    // These appear when too few participants stand behind a named category to
    // publish it. They are the reader's only signal that something was
    // withheld, so they have to say that rather than looking like a rail.
    other_blocked: [
      'other blocked messages — kind not shown, too few people behind it',
      'overige geblokkeerde berichten — soort niet getoond, te weinig personen'],
    other_detected: [
      'other guardrail activity — kind not shown, too few people behind it',
      'overige guardrail-activiteit — soort niet getoond, te weinig personen'],
  }
  return (
    <div className="safety">
      {/* The hero counts only what a control actually STOPPED. It used to show
          the sum of both kinds under "blocked attempts / all refused", which
          told an association the channel was covered when part of it is not
          monitored at all. Detected-but-not-blocked gets its own line, in the
          same card, without the word "refused" anywhere near it. */}
      <div className="safety__hero">
        {/* Blocked attempts are events, not residents: plain, never a tilde. */}
        <Num className="safety__num num" value={data.blocked ?? 0} format={plain} />
        <span className="safety__cap">
          {nl ? 'geblokkeerde berichten' : 'messages blocked'}<br />
          <small className="muted">
            {nl ? 'tegengehouden door een guardrail' : 'stopped by a guardrail'}
          </small>
        </span>
      </div>
      {/* This line used to say the remainder was "noticed when the text was
          reviewed afterwards", which was true while `probing_attempt` was the
          only thing in it. It is no longer: off-topic questions, the medical
          and data-access redirects and the third-party-photo refusal all land
          here now, and every one of them was answered at the time. What the two
          numbers actually divide is whether a control STOPPED something, so the
          wording says that and leaves the breakdown to name the kinds. */}
      {(data.detected ?? 0) > 0 && (
        <p className="safety__detected">
          <InfoIcon />
          <span>
            <strong><Num value={data.detected} format={plain} /></strong>{' '}
            {nl ? 'andere guardrail-meldingen die niet zijn tegengehouden: vragen buiten het onderwerp, doorverwijzingen, en pogingen die pas bij latere controle van de tekst opvielen.'
                : 'other guardrail records where nothing was blocked: off-topic questions, redirects, and attempts noticed only when the text was reviewed afterwards.'}
          </span>
        </p>
      )}
      {/* A guardrail event is recorded with no respondent attached, so unlike
          every other panel here this count cannot narrow to the selection. It
          has to say so, and it has to say so above the breakdown, which is
          equally build-wide: at a five-resident area the hero read "5" beside a
          KPI reading "5 residents", an invitation to conclude that the whole
          postcode had tripped a rail. */}
      {data.narrower_selection && (
        <p className="safety__scope">
          {nl ? 'Over de hele studie, niet over deze selectie.'
              : 'Across the whole study, not this selection.'}
        </p>
      )}
      <ul className="safety__list">
        {data.events.map((e: any) => (
          <li key={e.type + e.severity}>
            <span className={`safety__sev safety__sev--${e.severity}`} aria-hidden="true" />
            <span className="num safety__n"><Num value={e.n} format={plain} />×</span>
            <span>{(LABEL[e.type] ?? [e.type, e.type])[nl ? 1 : 0]}</span>
          </li>
        ))}
      </ul>
      {/* The footnote already names the control; when a filter is on it also
          has to name its consequence, so the scope line above reads as a
          deliberate property of the measure rather than a bug in the filter. */}
      <p className="safety__note muted">
        {nl ? 'Aantallen, geen inhoud. Er wordt nooit getoond wie iets stuurde of wat er stond'
            : 'Counts only. Who sent something, and what it said, is never shown'}
        {data.narrower_selection
          ? (nl ? ' — en daarom kan dit cijfer niet op gebied of regio worden gefilterd.'
                : ' — which is also why this figure cannot be filtered by area or region.')
          : '.'}
      </p>
    </div>
  )
}
