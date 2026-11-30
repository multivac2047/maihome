import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api } from '../api/client'
import { setLanguage } from '../i18n'
import { useTheme } from '../theme/useTheme'
import { Partners, PartnerTopBar } from '../components/Partners'
import { HeroField } from './HeroField'

/* The chrome around every unauthenticated form — sign in, create account,
 * forgot password and reset password all sit inside the identical two-column
 * layout, so it lives here once and each view supplies only its own form. This
 * is the same markup the sign-in screen has always used; nothing is restyled. */
function AuthLayout({ children }: { children: React.ReactNode }) {
  const { t, i18n } = useTranslation(['auth', 'common'])
  const { theme, setTheme } = useTheme()
  return (
    <div className="authWrap">
    <PartnerTopBar />
    <div className="auth">
      <div className="auth__aside" aria-hidden="true">
        <HeroField />
        <div className="auth__asideText">
          <div className="eyebrow">{t('common:landing.eyebrow')}</div>
          <h1>{t('common:landing.title')}</h1>
          <p>{t('common:landing.body')}</p>
        </div>
      </div>

      <div className="auth__panel">
        <div className="auth__tools">
          <select className="select" value={i18n.language.slice(0, 2)}
                  aria-label={t('common:lang.label')}
                  onChange={(e) => setLanguage(e.target.value as 'nl' | 'en')}>
            <option value="nl">Nederlands</option><option value="en">English</option>
          </select>
          <select className="select" value={theme} aria-label={t('common:theme.label')}
                  onChange={(e) => setTheme(e.target.value as any)}>
            <option value="system">{t('common:theme.system')}</option>
            <option value="light">{t('common:theme.light')}</option>
            <option value="dark">{t('common:theme.dark')}</option>
          </select>
        </div>
        {children}
      </div>
    </div>
    <Partners />
    </div>
  )
}

type Mode = 'login' | 'register' | 'forgot'

export function AuthScreen({ onAuthed }: { onAuthed: () => void }) {
  const { t, i18n } = useTranslation(['auth', 'common'])
  // The reset-password view links back here with ?view=forgot when its token is
  // dead. Honour that on first paint, then wipe the query so a refresh is clean.
  const [mode, setMode] = useState<Mode>(() => {
    try {
      if (new URLSearchParams(window.location.search).get('view') === 'forgot') return 'forgot'
    } catch { /* no window / bad URL — fall through to login */ }
    return 'login'
  })
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  // The floor is served by the API. Hardcoding it here let the form reject a
  // password the server would have accepted.
  const [minLen, setMinLen] = useState(12)
  /* No cohort size is fetched, stated or drawn here. Controller instruction,
     2026-08-08: the sign-in page must not point out how many people took part.
     This screen is the one surface a housing association reaches BEFORE
     authenticating, so anything on it is effectively public, and the number of
     participants in a study about people's homes is not something to hand out
     to an unauthenticated reader.

     It was here twice. The legend said it in words, and the hero drew one dot
     per consented resident, which is worse than the sentence because it looks
     like decoration and is still countable. Both are gone, and
     /api/meta/auth-policy no longer serves the figure at all. */
  useEffect(() => {
    api.authPolicy()
      .then((p) => { if (p?.password_min_length) setMinLen(p.password_min_length) })
      .catch(() => { /* keep the conservative default */ })
  }, [])

  useEffect(() => {
    try {
      if (new URLSearchParams(window.location.search).get('view')) {
        window.history.replaceState(null, '', window.location.pathname)
      }
    } catch { /* ignore */ }
  }, [])

  function go(next: Mode) { setMode(next); setErr(null); setOk(null) }

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setOk(null); setBusy(true)
    try {
      if (mode === 'login') { await api.login(email, password); onAuthed() }
      else if (mode === 'register') {
        const res = await api.register(email, password, i18n.language.slice(0, 2))
        // Both 202 shapes mean "we're done here, go check your mail / sign in".
        // pending_verification is the enumeration-safe duplicate case.
        setOk(res?.status === 'pending_verification' ? t('checkEmail') : t('registered'))
        setMode('login')
      } else {
        // forgot-password: the endpoint ALWAYS answers 200 with a generic body,
        // so there is nothing to branch on. Even a transport failure shows the
        // same line — it must never hint whether the address is on file.
        try { await api.forgotPassword(email) } catch { /* generic either way */ }
        setOk(t('forgot.sent'))
      }
    } catch (e: any) {
      setErr(t(`errors.${e?.detail?.error ?? 'network'}`, { defaultValue: t('errors.network') }))
    } finally { setBusy(false) }
  }

  const title = mode === 'login' ? t('signIn') : mode === 'register' ? t('register') : t('forgot.title')
  const sub = mode === 'login' ? t('signInTo') : mode === 'register' ? t('registerSub') : t('forgot.sub')

  return (
    <AuthLayout>
      <form className="auth__form" onSubmit={submit}>
        <h2>{title}</h2>
        <p className="auth__formSub">{sub}</p>

        {ok && <div className="banner banner--info" role="status">{ok}</div>}
        {err && <div className="banner" role="alert"
                     style={{ borderLeftColor: 'var(--status-critical)' }}>{err}</div>}

        <label className="field">
          <span>{t('email')}</span>
          <input type="email" required autoComplete="email" value={email}
                 onChange={(e) => setEmail(e.target.value)} />
        </label>

        {mode !== 'forgot' && (
          <label className="field">
            <span>{t('password')}</span>
            <input type="password" required minLength={minLen}
                   autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                   value={password} onChange={(e) => setPassword(e.target.value)} />
            {mode === 'register' && <small className="muted">{t('passwordHelp', { count: minLen })}</small>}
          </label>
        )}

        <button className="btn btn--primary" disabled={busy} type="submit">
          {busy
            ? t('submitting')
            : mode === 'login' ? t('signIn')
            : mode === 'register' ? t('register')
            : t('forgot.submit')}
        </button>

        {mode === 'login' && (
          <button type="button" className="btn btn--link" onClick={() => go('forgot')}>
            {t('forgot.link')}
          </button>
        )}

        <button type="button" className="btn btn--link"
                onClick={() => go(mode === 'register' ? 'login' : mode === 'forgot' ? 'login' : 'register')}>
          {mode === 'login' ? t('needAccount') : mode === 'register' ? t('haveAccount') : t('forgot.back')}
        </button>
      </form>
    </AuthLayout>
  )
}

/* Reached at /reset-password?token=… from the emailed link. App renders this
 * instead of the normal auth screen when the path matches, because the router's
 * authenticated routes never run for a signed-out visitor. */
export function ResetPasswordScreen() {
  const { t } = useTranslation(['auth', 'common'])
  const token = (() => {
    try { return new URLSearchParams(window.location.search).get('token') || '' }
    catch { return '' }
  })()

  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  // 'form' while entering, 'done' after a successful reset, 'invalid' when the
  // token is missing/dead — the last two replace the form with a message.
  const [phase, setPhase] = useState<'form' | 'done' | 'invalid'>(token ? 'form' : 'invalid')
  const [minLen, setMinLen] = useState(12)

  useEffect(() => {
    api.authPolicy()
      .then((p) => { if (p?.password_min_length) setMinLen(p.password_min_length) })
      .catch(() => { /* keep the conservative default */ })
  }, [])

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(null)
    if (pw !== pw2) { setErr(t('reset.mismatch')); return }
    if (pw.length < minLen) { setErr(t('errors.weak_password')); return }
    setBusy(true)
    try {
      await api.resetPassword(token, pw)
      // Clear the token out of the address bar before showing success.
      try { window.history.replaceState(null, '', '/') } catch { /* ignore */ }
      setPhase('done')
    } catch (e: any) {
      const code = e?.detail?.error
      if (code === 'invalid_or_expired_token') setPhase('invalid')
      else setErr(t(`errors.${code ?? 'network'}`, { defaultValue: t('errors.network') }))
    } finally { setBusy(false) }
  }

  if (phase === 'done') {
    return (
      <AuthLayout>
        <div className="auth__form">
          <h2>{t('reset.title')}</h2>
          <div className="banner banner--info" role="status">{t('reset.success')}</div>
          <button type="button" className="btn btn--primary"
                  onClick={() => { window.location.assign('/') }}>
            {t('reset.goSignIn')}
          </button>
        </div>
      </AuthLayout>
    )
  }

  if (phase === 'invalid') {
    return (
      <AuthLayout>
        <div className="auth__form">
          <h2>{t('reset.title')}</h2>
          <div className="banner" role="alert"
               style={{ borderLeftColor: 'var(--status-critical)' }}>{t('reset.invalid')}</div>
          <button type="button" className="btn btn--primary"
                  onClick={() => { window.location.assign('/?view=forgot') }}>
            {t('reset.requestNew')}
          </button>
        </div>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout>
      <form className="auth__form" onSubmit={submit}>
        <h2>{t('reset.title')}</h2>
        <p className="auth__formSub">{t('reset.sub')}</p>

        {err && <div className="banner" role="alert"
                     style={{ borderLeftColor: 'var(--status-critical)' }}>{err}</div>}

        <label className="field">
          <span>{t('reset.newPassword')}</span>
          <input type="password" required minLength={minLen} autoComplete="new-password"
                 value={pw} onChange={(e) => setPw(e.target.value)} />
          <small className="muted">{t('passwordHelp', { count: minLen })}</small>
        </label>

        <label className="field">
          <span>{t('reset.confirmPassword')}</span>
          <input type="password" required minLength={minLen} autoComplete="new-password"
                 value={pw2} onChange={(e) => setPw2(e.target.value)} />
        </label>

        <button className="btn btn--primary" disabled={busy} type="submit">
          {busy ? t('submitting') : t('reset.submit')}
        </button>

        <button type="button" className="btn btn--link"
                onClick={() => { window.location.assign('/') }}>
          {t('forgot.back')}
        </button>
      </form>
    </AuthLayout>
  )
}
