/* Consortium credits.
 *
 * Three rules govern this component, and all three come from the logos rather
 * than from the design system:
 *
 * 1. THIRD-PARTY MARKS ARE NEVER RECOLOURED. Saamo and PXL are black on white,
 *    Open Universiteit is white on red, Wonen Zuid and Weller are deep purple,
 *    TU/e is a specific red. Inverting or tinting any of them in dark mode
 *    would misrepresent someone else's brand, and a black mark on graphite
 *    simply disappears. So the bands carry their own fixed light ground in both
 *    themes and the marks sit on it unaltered. `--logo-band` is deliberately a
 *    constant, not a theme token.
 *
 * 2. LOGOS ARE SIZED BY OPTICAL WEIGHT, NOT BY HEIGHT. The source files are
 *    normalised to a uniform 120px canvas height at build time, but a 3.8:1
 *    wordmark (tiwos, Interreg) and a 1:1 roundel (Leef Goed, PXL) set to the
 *    same height do not read as equal: the wordmark dominates and the roundel
 *    looks like a bullet. The first pass set every logo to 32px and Weller's
 *    wordmark came out ~6px tall and unreadable. Heights below are tuned per
 *    logo against its aspect ratio so each occupies comparable area.
 *
 * 3. THE GROUPING IS INFORMATION. Housing associations are the audience for
 *    this portal, so they lead, in their own bar above the fold. Research and
 *    delivery partners follow at the foot. The funder sits on its own line
 *    because Interreg's mark carries the EU emblem and by convention is not
 *    mixed into a partner row.
 */
import { useTranslation } from 'react-i18next'

type Logo = { src: string; alt: string; h: number }

// h = displayed height in px, tuned against each mark's aspect ratio.
const HOUSING: Logo[] = [
  { src: 'leefgoed.png', alt: 'Leef Goed', h: 40 },
  { src: 'tiwos.png', alt: 'Tiwos, Tilburgse Woonstichting', h: 28 },
  { src: 'wonen-in-limburg.png', alt: 'Wonen in Limburg', h: 42 },
  { src: 'wonen-zuid.png', alt: 'Wonen Zuid', h: 32 },
  { src: 'weller.png', alt: 'Weller', h: 42 },
]

// TU/e is deliberately absent here: it leads the top bar as the host
// institution, and repeating it in the partner row reads as a mistake.
// Hogeschool PXL removed 2026-08-14 on the controller's instruction: it is not
// among the organisations entitled to reach this portal, and showing its mark
// here implied an audience it does not have. The asset file is left in place.
const PARTNERS: Logo[] = [
  { src: 'open-universiteit.png', alt: 'Open Universiteit', h: 36 },
  { src: 'saamo.png', alt: 'Saamo', h: 32 },
  { src: 'calculusgroep.png', alt: 'Calculus Groep', h: 26 },
  { src: 'van-de-kreeke.png', alt: 'Van de Kreeke Leidingtechniek', h: 30 },
]

const FUNDER: Logo[] = [
  { src: 'interreg.png', alt: 'Interreg Vlaanderen-Nederland, European Union', h: 36 },
]

const TUE: Logo = { src: 'tue.png', alt: 'Eindhoven University of Technology', h: 28 }

function Marks({ logos, scale = 1 }: { logos: Logo[]; scale?: number }) {
  return (
    <ul className="partners__row">
      {logos.map((l) => (
        <li key={l.src}>
          <img src={`/assets/logos/${l.src}`} alt={l.alt}
               style={{ height: `${Math.round(l.h * scale)}px` }}
               loading="lazy" decoding="async" />
        </li>
      ))}
    </ul>
  )
}

function Group({ logos, label, scale }: { logos: Logo[]; label: string; scale?: number }) {
  return (
    <div className="partners__group">
      <h3 className="partners__label">{label}</h3>
      <Marks logos={logos} scale={scale} />
    </div>
  )
}

/** The housing-association bar. Sits above the fold: these are the people the
 *  portal is for, and TU/e closes the row as the institution behind it. */
export function PartnerTopBar() {
  const { t } = useTranslation('common')
  return (
    <header className="topbar">
      <div className="topbar__inner">
        <Group logos={HOUSING} label={t('partners.housing')} />
        <div className="topbar__inst">
          <h3 className="partners__label">{t('partners.institution')}</h3>
          <Marks logos={[TUE]} />
        </div>
      </div>
    </header>
  )
}

/** The foot: remaining partners, the funder, and the developer credit. */
export function Partners({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation('common')
  const scale = compact ? 0.8 : 1
  return (
    <footer className={`partners${compact ? ' partners--compact' : ''}`}>
      <div className="partners__band">
        {/* Compact is the dashboard footer, which renders no top bar, so it
            carries the housing associations and TU/e itself. */}
        {compact && <Group logos={HOUSING} label={t('partners.housing')} scale={scale} />}
        <Group logos={compact ? [TUE, ...PARTNERS] : PARTNERS}
               label={t('partners.partners')} scale={scale} />
        <Group logos={FUNDER} label={t('partners.funder')} scale={scale} />
      </div>
      <p className="partners__credit">
        {t('partners.developedBy')}{' '}
        <strong>Ir. Parsa Safaee</strong>, {t('partners.role')}
        <span className="partners__sep" aria-hidden="true"> · </span>
        <a href="mailto:safaee.pa@gmail.com">safaee.pa@gmail.com</a>
      </p>
    </footer>
  )
}
