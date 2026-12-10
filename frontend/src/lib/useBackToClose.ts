import { useEffect, useRef } from 'react'

// ---- Back button closes the viewer
// Each open viewer owns one history entry ({rgViewer: depth}), so the phone/browser Back gesture closes the photo
// instead of leaving the page. Closing from the UI removes that entry again. Nested viewers (similar photos) stack.
const pendingBack = new Map<number, number>()
type HState = { rgViewer?: number } | null

export function useBackToClose(onClose: () => void) {
  const closeRef = useRef(onClose)
  const depthRef = useRef<number | null>(null)
  useEffect(() => {
    closeRef.current = onClose
  })
  useEffect(() => {
    const cur = (history.state as HState)?.rgViewer ?? 0
    let depth: number
    if (pendingBack.has(cur)) {
      // re-mounted immediately (React StrictMode): keep using the entry we already pushed
      clearTimeout(pendingBack.get(cur))
      pendingBack.delete(cur)
      depth = cur
    } else {
      depth = cur + 1
      history.pushState({ ...(history.state as object), rgViewer: depth }, '')
    }
    depthRef.current = depth
    let poppedAway = false
    const onPop = () => {
      if (((history.state as HState)?.rgViewer ?? 0) < depth) {
        poppedAway = true
        closeRef.current()
      }
    }
    window.addEventListener('popstate', onPop)
    return () => {
      window.removeEventListener('popstate', onPop)
      if (poppedAway || (history.state as HState)?.rgViewer !== depth) return
      pendingBack.set(depth, window.setTimeout(() => {
        pendingBack.delete(depth)
        if ((history.state as HState)?.rgViewer === depth) history.back()
      }, 0))
    }
  }, [])
  return () => {
    if (depthRef.current !== null && (history.state as HState)?.rgViewer === depthRef.current) history.back()
    else closeRef.current()
  }
}
