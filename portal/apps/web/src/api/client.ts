import type { PanelResponse } from './types'

/* The `area` query string: a comma-separated list of four-digit postcodes, or
 * nothing at all. Empty and undefined must produce the SAME URL, so that
 * clearing an area selection returns the identical cache key the unfiltered
 * view already has and does not refetch the whole dashboard to get the same
 * bytes back. The server rejects anything that is not a PC4 with a 400. */
function areaParam(areas?: string[]): string {
  return areas && areas.length ? `&area=${encodeURIComponent(areas.join(','))}` : ''
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { credentials: 'include', headers: { 'Content-Type': 'application/json' }, ...init })
  if (!r.ok) {
    let detail: any = null
    try { detail = (await r.json()).detail } catch {}
    throw Object.assign(new Error('request failed'), { status: r.status, detail })
  }
  return r.json()
}

export const api = {
  me: () => req<any>('/api/me'),
  login: (email: string, password: string) =>
    req<any>('/api/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) }),
  // Invite codes are gone: registration is now gated only by the email-domain
  // allowlist, so the client no longer collects or sends `invite_code`.
  register: (email: string, password: string, lang: string) =>
    req<any>('/api/auth/register', { method: 'POST', body: JSON.stringify({ email, password, lang }) }),
  forgotPassword: (email: string) =>
    req<any>('/api/auth/forgot-password', { method: 'POST', body: JSON.stringify({ email }) }),
  resetPassword: (token: string, new_password: string) =>
    req<any>('/api/auth/reset-password', { method: 'POST', body: JSON.stringify({ token, new_password }) }),
  logout: () => req<any>('/api/auth/logout', { method: 'POST' }),
  panel: (panel: string, cohort = 'all', areas?: string[]) =>
    req<PanelResponse>(`/api/panels/${panel}?cohort=${encodeURIComponent(cohort)}${areaParam(areas)}`),
  cohorts: () => req<any>('/api/cohorts'),
  insights: (cohort = 'all', areas?: string[]) =>
    req<any>(`/api/insights?cohort=${encodeURIComponent(cohort)}${areaParam(areas)}`),
  filters: () => req<any>('/api/filters'),
  voice: (cohort = 'all', areas?: string[]) =>
    req<any>(`/api/voice?cohort=${encodeURIComponent(cohort)}${areaParam(areas)}`),
  dashboard: (cohort = 'all', areas?: string[]) =>
    req<any>(`/api/dashboard?cohort=${encodeURIComponent(cohort)}${areaParam(areas)}`),
  authPolicy: () => req<any>('/api/meta/auth-policy'),
  methodology: () => req<any>('/api/meta/methodology'),
  dataQuality: () => req<any>('/api/meta/data-quality'),
  refresh: () => req<any>('/api/meta/refresh'),
}
