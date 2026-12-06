import { useEffect, useLayoutEffect } from 'react'
import { useLocation, useNavigationType } from 'react-router-dom'

const KEY = 'rg-scroll'
const load = (): Record<string, number> => {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) || '{}')
  } catch {
    return {}
  }
}

/**
 * New pages start at the top; Back/Forward returns to the exact scroll position the page was left at.
 * Positions are kept per history entry (location.key) in sessionStorage, so they survive a reload too.
 * Content that loads asynchronously (virtualised photo grids) is waited for, up to 2.5 s.
 */
export default function ScrollManager() {
  const loc = useLocation()
  const nav = useNavigationType()

  useEffect(() => {
    if ('scrollRestoration' in history) history.scrollRestoration = 'manual'
  }, [])

  // remember this entry's position while it is shown
  useEffect(() => {
    let raf = 0
    const save = () => {
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(() => {
        const all = load()
        all[loc.key] = Math.round(window.scrollY)
        const keys = Object.keys(all)
        if (keys.length > 60) delete all[keys[0]]
        sessionStorage.setItem(KEY, JSON.stringify(all))
      })
    }
    window.addEventListener('scroll', save, { passive: true })
    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('scroll', save)
    }
  }, [loc.key])

  // restore (Back/Forward) or start at the top (new navigation)
  useLayoutEffect(() => {
    const target = nav === 'POP' ? load()[loc.key] ?? 0 : 0
    if (target <= 0) {
      window.scrollTo(0, 0)
      return
    }
    let raf = 0
    const until = performance.now() + 2500
    const stop = () => cancelAnimationFrame(raf)
    const tick = () => {
      const max = document.documentElement.scrollHeight - window.innerHeight
      window.scrollTo(0, Math.min(target, Math.max(0, max)))
      if (max < target && performance.now() < until) raf = requestAnimationFrame(tick)
    }
    tick()
    // the user scrolling or touching wins over a pending restore
    window.addEventListener('wheel', stop, { once: true, passive: true })
    window.addEventListener('touchstart', stop, { once: true, passive: true })
    return () => {
      stop()
      window.removeEventListener('wheel', stop)
      window.removeEventListener('touchstart', stop)
    }
  }, [loc.key, nav])

  return null
}
