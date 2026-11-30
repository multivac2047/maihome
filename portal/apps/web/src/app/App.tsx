import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { api } from '../api/client'
import { setLanguage } from '../i18n'
import { useTheme } from '../theme/useTheme'
import { AuthScreen, ResetPasswordScreen } from '../features/AuthScreen'
import { OnePage } from '../features/OnePage'
import { Method } from '../features/Method'
import { Measures } from '../features/Measures'
import { CohortProvider, useCohort } from './cohort'
import { setExact, setFloor } from '../api/precision'

export function App() {
  // The reset-password link lands a SIGNED-OUT visitor here, and the router's
  // routes below only render once /api/me succeeds — so this path is matched
  // before the auth gate and skips the /api/me probe entirely.
  const onResetPassword = typeof window !== 'undefined' &&
    window.location.pathname === '/reset-password'

  const { data: me, isLoading, isError, refetch } = useQuery({
    queryKey: ['me'], queryFn: api.me, retry: false, enabled: !onResetPassword,
  })

  // The server states whether counts are exact; nothing renders a figure before
  // this is set, because /api/me gates the whole authenticated tree below.
  useEffect(() => {
    setExact(Boolean(me?.exact_counts))
    setFloor(me?.k_cell)
  }, [me?.exact_counts, me?.k_cell])

  if (onResetPassword) return <ResetPasswordScreen />
  if (isLoading) return <FullPageState />
  if (isError || !me) return <AuthScreen onAuthed={() => refetch()} />

  return (
    <CohortProvider>
    <div className="shell">
      <Header me={me} onSignedOut={() => refetch()} />
      <main className="shell__main">
        <Routes>
          <Route path="/" element={<OnePage />} />
          <Route path="/measures" element={<Measures />} />
          <Route path="/method" element={<Method />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
    </CohortProvider>
  )
}

function FullPageState() {
  const { t } = useTranslation()
  return <div className="fullpage"><span className="muted">{t('state.loading')}</span></div>
}

function Header({ me, onSignedOut }: { me: any; onSignedOut: () => void }) {
  const { t, i18n } = useTranslation()
  const { theme, setTheme } = useTheme()
  const { data: refresh } = useQuery({ queryKey: ['refresh'], queryFn: api.refresh })

  // Three destinations, not eight. Everything analytical is one scroll; the
  // measures library and the method note are genuinely separate documents.
  const links = [
    ['/', 'nav.overview'], ['/measures', 'nav.measures'], ['/method', 'nav.about'],
  ] as const

  return (
    <header className="shell__header">
      <div className="shell__brand">
        <span className="shell__mark" aria-hidden="true" />
        <div>
          <div className="shell__name">{t('app.name')}</div>
          <div className="shell__sub">{me.tenant_name || t('app.subtitle')}</div>
        </div>
      </div>

      <nav className="shell__nav" aria-label={t('app.subtitle')}>
        {links.map(([to, key]) => (
          <NavLink key={to} to={to} end={to === '/'}
                   className={({ isActive }) => 'shell__link' + (isActive ? ' is-active' : '')}>
            {t(key)}
          </NavLink>
        ))}
      </nav>

      <div className="shell__tools">
        {refresh?.serving_last_good && (
          <span className="chip chip--warn" title="Serving the last good data">⚠</span>
        )}

        <label className="sr-only" htmlFor="lang">{t('lang.label')}</label>
        <select id="lang" className="select" value={i18n.language.slice(0, 2)}
                onChange={(e) => setLanguage(e.target.value as 'nl' | 'en')}>
          <option value="nl">{t('lang.nl')}</option>
          <option value="en">{t('lang.en')}</option>
        </select>

        <label className="sr-only" htmlFor="theme">{t('theme.label')}</label>
        <select id="theme" className="select" value={theme}
                onChange={(e) => setTheme(e.target.value as any)}>
          <option value="system">{t('theme.system')}</option>
          <option value="light">{t('theme.light')}</option>
          <option value="dark">{t('theme.dark')}</option>
        </select>

        <button className="btn btn--ghost"
                onClick={async () => { await api.logout(); onSignedOut() }}>
          {t('nav.logout')}
        </button>
      </div>
    </header>
  )
}
