import { useCallback, useEffect, useState } from 'react'
export type Theme = 'light' | 'dark' | 'system'
const KEY = 'maihome-theme'

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => {
    try { return (localStorage.getItem(KEY) as Theme) || 'system' } catch { return 'system' }
  })
  useEffect(() => {
    const root = document.documentElement
    if (theme === 'system') { delete root.dataset.theme; try { localStorage.removeItem(KEY) } catch {} }
    else { root.dataset.theme = theme; try { localStorage.setItem(KEY, theme) } catch {} }
  }, [theme])
  return { theme, setTheme: useCallback((t: Theme) => setTheme(t), []) }
}
