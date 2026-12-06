import { useEffect, useState } from 'react'

export type Theme = 'system' | 'light' | 'dark' | 'oled'
const KEY = 'rg-theme'

export function applyTheme(t: Theme) {
  const dark = t === 'dark' || t === 'oled' || (t === 'system' && matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.classList.toggle('dark', dark)
  document.documentElement.classList.toggle('oled', t === 'oled')
}

export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem(KEY) as Theme) || 'system')
  useEffect(() => {
    applyTheme(theme)
    localStorage.setItem(KEY, theme)
    if (theme !== 'system') return
    const mq = matchMedia('(prefers-color-scheme: dark)')
    const fn = () => applyTheme('system')
    mq.addEventListener('change', fn)
    return () => mq.removeEventListener('change', fn)
  }, [theme])
  return [theme, setTheme]
}

applyTheme((localStorage.getItem(KEY) as Theme) || 'system')
