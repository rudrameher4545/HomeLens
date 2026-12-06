import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, animate, motion, useMotionValue, useTransform, type PanInfo, type TargetAndTransition } from 'framer-motion'
import {
  Check, ChevronLeft, ChevronRight, Download, Expand, FolderPlus, Heart, Images, Info, Loader2, Pause, Play,
  RotateCcw, RotateCw, Scan, ScanFace, Trash2, UserRound, X,
} from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react'
import { TransformComponent, TransformWrapper, type ReactZoomPanPinchContentRef } from 'react-zoom-pan-pinch'
import { Link } from 'react-router-dom'
import { createPortal } from 'react-dom'
import { api, faceUrl, originalUrl, streamUrl, thumbUrl, type FaceInfo, type ImageDetail, type ImageItem } from '../lib/api'
import { tick } from '../lib/haptics'
import { cn, fmtBytes, fmtClock, fmtDate } from '../lib/utils'
import AskChatGPT, { AiFab } from './AskChatGPT'
import PersonPicker from './PersonPicker'
import { AddToAlbum } from './SelectionBar'
import { Button, Dialog, useToast } from './ui'

interface Props {
  items: ImageItem[]
  index: number
  onIndex: (i: number) => void
  onClose: () => void
  onNeedMore?: () => void
  trashMode?: boolean
}

function fit(w: number, h: number, cw: number, ch: number) {
  const s = Math.min(cw / w, ch / h)
  return { w: w * s, h: h * s }
}

// ---- Back button closes the viewer
// Each open viewer owns one history entry ({rgViewer: depth}), so the phone/browser Back gesture closes the photo
// instead of leaving the page. Closing from the UI removes that entry again. Nested viewers (similar photos) stack.
const pendingBack = new Map<number, number>()
type HState = { rgViewer?: number } | null

// "Hero" zoom between a grid tile and the full-screen photo. Returns the transform that makes the
// stage (full-size, centred photo) sit exactly over the tile, cropped to the tile's shape.
type Hero = { x: number; y: number; scale: number; clipPath: string; opacity: number }
const HERO_OPEN = { type: 'spring', stiffness: 420, damping: 38, mass: 0.9 } as const
const HERO_CLOSE = { duration: 0.32, ease: [0.3, 0.7, 0.2, 1] } as const
function heroFor(id: number, iw: number, ih: number, sw: number, sh: number): Hero | null {
  const el = document.querySelector<HTMLElement>(`[data-photo-id="${id}"]`)
  if (!el) return null
  const r = el.getBoundingClientRect()
  if (r.width < 4 || r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) return null
  const box = fit(iw, ih, sw, sh)
  const a = r.width / r.height
  const cw = box.w / box.h > a ? box.h * a : box.w
  const ch = cw / a
  const t = (sh - ch) / 2
  const l = (sw - cw) / 2
  return {
    x: r.left + r.width / 2 - sw / 2,
    y: r.top + r.height / 2 - sh / 2,
    scale: r.width / cw,
    clipPath: `inset(${t}px ${l}px ${t}px ${l}px round ${4 / (r.width / cw)}px)`,
    opacity: 1,
  }
}
const HERO_REST = { x: 0, y: 0, scale: 1, clipPath: 'inset(0px 0px 0px 0px round 0px)', opacity: 1 }
const HERO_FALLBACK = { x: 0, y: 24, scale: 0.94, clipPath: 'inset(0px 0px 0px 0px round 0px)', opacity: 0 }

export function useBackToClose(onClose: () => void) {
  const closeRef = useRef(onClose)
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
}

export default function Viewer({ items, index, onIndex, onClose: closeNow, onNeedMore, trashMode }: Props) {
  const item = items[index]
  const [info, setInfo] = useState(() => window.innerWidth >= 1200 && localStorage.getItem('rg-info') === '1')
  // where the photo zooms in from / back to
  const [heroIn] = useState(() => {
    const sw = window.innerWidth - (info && window.innerWidth >= 768 ? 360 : 0)
    return item ? heroFor(item.id, item.w, item.h, sw, window.innerHeight) : null
  })
  const [closing, setClosing] = useState<Hero | null>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const dragY = useMotionValue(0)
  const onClose = useCallback(() => {
    const el = stageRef.current
    const target = item && el ? heroFor(item.id, item.w, item.h, el.clientWidth, el.clientHeight) : null
    setClosing(target ?? { ...HERO_FALLBACK, x: 0, y: dragY.get() + 40 })
    animate(dragY, 0, HERO_CLOSE)
    closeNow()
  }, [item, closeNow, dragY])
  useBackToClose(onClose)
  const qc = useQueryClient()
  const toast = useToast()
  const [chrome, setChrome] = useState(true)
  const [boxes, setBoxes] = useState(false)
  const [fullRes, setFullRes] = useState(false)
  const [slideshow, setSlideshow] = useState(false)
  const [scale, setScale] = useState(1)
  const [albumOpen, setAlbumOpen] = useState(false)
  const [similarOpen, setSimilarOpen] = useState(false)
  const [facesOpen, setFacesOpen] = useState(false)
  const [dir, setDir] = useState(0)
  const zoomRef = useRef<ReactZoomPanPinchContentRef>(null)
  // pull the photo down to close it: the background fades and the photo shrinks as it follows your finger
  const bgOpacity = useTransform(dragY, [0, 320], [1, 0.15])
  const photoScale = useTransform(dragY, [0, 500], [1, 0.78])
  const axis = useRef<'x' | 'y' | null>(null)
  const [stage, setStage] = useState({ w: window.innerWidth, h: window.innerHeight })

  const detail = useQuery({ queryKey: ['image', item?.id], queryFn: () => api.get<ImageDetail>(`/api/images/${item.id}`), enabled: !!item })
  const d = detail.data

  useLayoutEffect(() => {
    const el = stageRef.current
    if (!el) return
    const ro = new ResizeObserver(() => setStage({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [info])

  const go = useCallback(
    (delta: number) => {
      const n = index + delta
      if (n < 0 || n >= items.length) return
      setDir(delta)
      setFullRes(false)
      onIndex(n)
      if (n >= items.length - 5) onNeedMore?.()
    },
    [index, items.length, onIndex, onNeedMore],
  )

  // reset zoom when switching image
  useEffect(() => {
    zoomRef.current?.resetTransform(0)
    setScale(1)
  }, [item?.id])

  // preload neighbours
  useEffect(() => {
    for (const k of [1, -1, 2]) {
      const it = items[index + k]
      if (it) {
        const im = new Image()
        im.src = thumbUrl(it.id, 'l', it.v)
      }
    }
  }, [index, items])

  // slideshow
  useEffect(() => {
    if (!slideshow) return
    const t = setInterval(() => {
      if (index >= items.length - 1) setSlideshow(false)
      else go(1)
    }, 3500)
    return () => clearInterval(t)
  }, [slideshow, index, items.length, go])

  const setFav = useCallback(async (value: boolean) => {
    if (!d || d.favorite === value) return
    qc.setQueryData(['image', d.id], { ...d, favorite: value })      // optimistic: the heart reacts instantly
    try {
      await api.post('/api/images/favorite', { ids: [d.id], value })
    } catch {
      qc.setQueryData(['image', d.id], { ...d, favorite: !value })
    }
    qc.invalidateQueries({ queryKey: ['images'] })
  }, [d, qc])
  const toggleFav = useCallback(() => setFav(!d?.favorite), [setFav, d?.favorite])

  // single tap toggles the controls; double tap likes (Instagram-style) with a heart burst
  const [aiOpen, setAiOpen] = useState(false)
  const [bursts, setBursts] = useState<{ id: number; x: number; y: number }[]>([])
  const lastTap = useRef<{ t: number; timer: number } | null>(null)
  const onStageTap = useCallback((e: ReactMouseEvent) => {
    const now = Date.now()
    const prev = lastTap.current
    if (prev && now - prev.t < 300) {
      clearTimeout(prev.timer)
      lastTap.current = null
      tick(12)
      const id = now
      setBursts((b) => [...b, { id, x: e.clientX, y: e.clientY }])
      setTimeout(() => setBursts((b) => b.filter((x) => x.id !== id)), 900)
      setFav(true)
      return
    }
    lastTap.current = { t: now, timer: window.setTimeout(() => { lastTap.current = null; setChrome((c) => !c) }, 300) }
  }, [setFav])

  const trash = useCallback(async () => {
    if (!item) return
    await api.post(trashMode ? '/api/images/restore' : '/api/images/trash', { ids: [item.id] })
    toast(trashMode ? 'Restored' : 'Moved to Trash')
    if (items.length <= 1) onClose()
    else if (index >= items.length - 1) onIndex(index - 1)
    qc.invalidateQueries({ queryKey: ['images'] })
  }, [item, trashMode, toast, items.length, index, onIndex, onClose, qc])

  const rotate = useCallback(
    async (deg: number) => {
      if (!d) return
      const r = await api.post<{ rotation: number; v: string }>(`/api/images/${d.id}/rotate`, { degrees: deg })
      qc.setQueryData(['image', d.id], { ...d, rotation: r.rotation, v: r.v })
      qc.invalidateQueries({ queryKey: ['images'] })
    },
    [d, qc],
  )

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.target as HTMLElement)?.tagName === 'INPUT' || document.querySelector('[role=dialog]')) return
      if (e.key === 'ArrowRight') go(1)
      else if (e.key === 'ArrowLeft') go(-1)
      else if (e.key === 'Escape') onClose()
      else if (e.key === 'i') setInfo((v) => !v)
      else if (e.key === 'f') toggleFav()
      else if (e.key === ' ') {
        e.preventDefault()
        const v = document.querySelector<HTMLVideoElement>('video[data-viewer-video]')
        if (v) {
          if (v.paused) v.play().catch(() => {})
          else v.pause()
        } else setSlideshow((v) => !v)
      } else if (e.key === 'Delete' || e.key === 'Backspace') trash()
      else if (e.key === 'r') rotate(90)
      else if (e.key === 'p') setFacesOpen(true)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [go, onClose, toggleFav, trash, rotate])

  useEffect(() => {
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = ''
    }
  }, [])
  useEffect(() => localStorage.setItem('rg-info', info ? '1' : '0'), [info])

  if (!item) return null
  const isVideo = item.kind === 'video'
  const rotation = d?.rotation ?? 0
  const rotated = rotation === 90 || rotation === 270
  // item.w/h already reflect user rotation (thumbs are rendered rotated)
  const box = fit(item.w, item.h, stage.w, stage.h)

  function onDragEnd(_: unknown, p: PanInfo) {
    const was = axis.current
    axis.current = null
    if (scale > 1.01) return
    if (was === 'y') {
      if (p.offset.y > 100 || p.velocity.y > 650) {
        tick()
        onClose()
      } else setChrome(true)
      return
    }
    if (p.offset.x < -60 || p.velocity.x < -450) go(1)
    else if (p.offset.x > 60 || p.velocity.x > 450) go(-1)
  }

  const iconBtn = 'h-10 w-10 grid place-items-center rounded-full text-white/90 hover:bg-white/10 active:scale-95 transition disabled:opacity-30'
  // Portal to <body>: the page wrapper (.page-in opacity animation) creates a stacking
  // context that would otherwise trap the viewer underneath the mobile tab bar.
  return createPortal(
    <motion.div
      className="fixed inset-0 z-[60] flex text-white"
      // once the photo has landed on its tile, drop the overlay (the tile underneath is the same picture)
      exit={{ opacity: 0, transition: { duration: 0.1, delay: closing && closing.opacity ? 0.28 : 0.2 } }}
    >
      <motion.div className="absolute inset-0" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.28, ease: 'easeOut' }}>
        <motion.div className="absolute inset-0 bg-black" style={{ opacity: bgOpacity }} />
      </motion.div>
      <div className="relative flex-1 min-w-0">
        {/* top bar */}
        <AnimatePresence>
          {chrome && !closing && (
            <motion.div initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0, transition: { delay: 0.08 } }} exit={{ opacity: 0, y: -8 }} className="absolute top-0 inset-x-0 z-10 pt-safe bg-gradient-to-b from-black/70 to-transparent">
              <div className="flex items-center gap-1 px-2 h-14">
                <button className={iconBtn} onClick={onClose} aria-label="Close"><X size={22} /></button>
                <div className="flex-1 min-w-0 px-2">
                  <div className="text-[15px] font-semibold truncate">{fmtDate(item.taken_at, { dateStyle: 'medium' })}</div>
                  <div className="text-[12px] text-white/60 truncate">{fmtDate(item.taken_at, { timeStyle: 'short' })} · {item.filename}</div>
                </div>
                {!isVideo && <><button className={cn(iconBtn, 'hidden sm:grid')} onClick={() => setSlideshow((v) => !v)} aria-label="Slideshow" title="Slideshow (space)">{slideshow ? <Pause size={19} /> : <Play size={19} />}</button>
                <button className={cn(iconBtn, boxes && 'bg-white/15')} onClick={() => setBoxes((v) => !v)} aria-label="Face boxes" title="Show face boxes"><Scan size={19} /></button>
                <button className={cn(iconBtn, fullRes && 'bg-white/15')} onClick={() => setFullRes((v) => !v)} aria-label="Full resolution" title="Full resolution"><Expand size={19} /></button></>}
                {!trashMode && <button className={iconBtn} onClick={toggleFav} aria-label="Favorite" title="Favorite (f) - or double-tap the photo"><motion.span key={d?.favorite ? 'on' : 'off'} className="grid" initial={{ scale: d?.favorite ? 0.5 : 1 }} animate={{ scale: 1 }} transition={{ type: 'spring', stiffness: 600, damping: 12 }}><Heart size={22} className={cn('transition-colors', d?.favorite && 'fill-[#ff375f] text-[#ff375f]')} /></motion.span></button>}
                <button className={cn(iconBtn, info && 'bg-white/15')} onClick={() => setInfo((v) => !v)} aria-label="Info" title="Info (i)"><Info size={20} /></button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* stage */}
        <motion.div
          ref={stageRef}
          className="absolute inset-0 overflow-hidden"
          style={{ transformOrigin: '50% 50%' }}
          initial={heroIn ?? HERO_FALLBACK}
          animate={HERO_REST}
          exit={{ ...(closing ?? HERO_FALLBACK), transition: HERO_CLOSE } as TargetAndTransition}
          transition={heroIn ? HERO_OPEN : { duration: 0.24, ease: [0.2, 0.8, 0.2, 1] }}
          onClick={onStageTap}
        >
          <AnimatePresence initial={false} custom={dir} mode="popLayout">
            <motion.div
              key={item.id}
              custom={dir}
              className="absolute inset-0 grid place-items-center"
              initial={{ x: dir > 0 ? 80 : dir < 0 ? -80 : 0, opacity: 0 }}
              animate={{ x: 0, opacity: 1 }}
              exit={{ x: dir > 0 ? -80 : 80, opacity: 0 }}
              transition={{ duration: 0.22, ease: [0.2, 0.8, 0.2, 1] }}
              drag={scale <= 1.01}
              dragDirectionLock
              onDirectionLock={(a) => {
                axis.current = a
                if (a === 'y') setChrome(false)
              }}
              dragConstraints={{ left: 0, right: 0, top: 0, bottom: 0 }}
              dragElastic={{ left: 0.85, right: 0.85, top: 0.15, bottom: 1 }}
              dragTransition={{ bounceStiffness: 500, bounceDamping: 40 }}
              style={{ y: dragY, scale: photoScale }}
              onDragEnd={onDragEnd}
            >
              {isVideo ? (
                <ViewerVideo key={item.id} item={item} box={box} />
              ) : (
              <TransformWrapper
                ref={zoomRef}
                minScale={1}
                maxScale={8}
                doubleClick={{ disabled: true }}   // double tap = like; pinch / wheel zooms
                panning={{ disabled: scale <= 1.01, velocityDisabled: false }}
                wheel={{ step: 0.15 }}
                onTransform={(_, s) => setScale((prev) => ((prev > 1.01) === (s.scale > 1.01) ? prev : s.scale))}
              >
                <TransformComponent wrapperStyle={{ width: stage.w, height: stage.h }} contentStyle={{ width: stage.w, height: stage.h, display: 'grid', placeItems: 'center' }}>
                  <div className="relative" style={{ width: box.w, height: box.h }}>
                    <img src={thumbUrl(item.id, 'm', item.v)} alt="" className="absolute inset-0 w-full h-full object-contain" draggable={false} />
                    <Progressive item={item} detail={d} fullRes={fullRes} rotation={rotation} rotated={rotated} box={box} />
                    {boxes && d && rotation === 0 && (
                      <div className="absolute inset-0 pointer-events-none">
                        {d.faces.map((f) => (
                          <div
                            key={f.id}
                            className={cn('absolute border-2 rounded-md', f.state === 'confirmed' || f.state === 'auto' ? 'border-white' : f.state === 'suggested' ? 'border-yellow-300 border-dashed' : 'border-white/50 border-dashed')}
                            style={{ left: `${f.box[0] * 100}%`, top: `${f.box[1] * 100}%`, width: `${(f.box[2] - f.box[0]) * 100}%`, height: `${(f.box[3] - f.box[1]) * 100}%` }}
                          >
                            <span className="absolute -bottom-6 left-1/2 -translate-x-1/2 whitespace-nowrap text-[11px] bg-black/60 rounded-full px-2 py-0.5">
                              {f.person_name ?? 'Unknown'}{f.state === 'suggested' ? '?' : ''}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </TransformComponent>
              </TransformWrapper>
              )}
            </motion.div>
          </AnimatePresence>
        </motion.div>

        {/* double-tap heart bursts */}
        <div className="pointer-events-none absolute inset-0 z-30">
          <AnimatePresence>
            {bursts.map((b) => (
              <motion.div
                key={b.id}
                className="absolute"
                style={{ left: b.x - 48, top: b.y - 48 }}
                initial={{ scale: 0.2, opacity: 0, rotate: -12 }}
                animate={{ scale: [0.2, 1.25, 1], opacity: [0, 1, 1], rotate: [-12, 6, 0], transition: { duration: 0.45, ease: 'easeOut' } }}
                exit={{ scale: 1.1, y: -60, opacity: 0, transition: { duration: 0.35, ease: 'easeIn' } }}
              >
                <Heart size={96} className="fill-[#ff375f] text-[#ff375f] drop-shadow-[0_6px_24px_rgba(255,55,95,.55)]" />
              </motion.div>
            ))}
          </AnimatePresence>
        </div>

        {/* floating AI edit button */}
        <AnimatePresence>
          {chrome && !closing && !isVideo && !trashMode && <AiFab onClick={() => setAiOpen(true)} />}
        </AnimatePresence>

        {/* side arrows (desktop) */}
        {chrome && !closing && (
          <>
            <button className={cn(iconBtn, 'hidden md:grid absolute left-3 top-1/2 -translate-y-1/2 bg-black/30 z-10')} disabled={index === 0} onClick={() => go(-1)} aria-label="Previous"><ChevronLeft size={24} /></button>
            <button className={cn(iconBtn, 'hidden md:grid absolute right-3 top-1/2 -translate-y-1/2 bg-black/30 z-10')} disabled={index >= items.length - 1} onClick={() => go(1)} aria-label="Next"><ChevronRight size={24} /></button>
          </>
        )}

        {/* bottom actions */}
        <AnimatePresence>
          {chrome && !closing && (
            <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0, transition: { delay: 0.08 } }} exit={{ opacity: 0, y: 8 }} className="absolute bottom-0 inset-x-0 z-10 pb-safe bg-gradient-to-t from-black/70 to-transparent">
              <div className="flex items-center justify-around sm:justify-center sm:gap-3 px-2 h-16">
                <a className={iconBtn} href={originalUrl(item.id, { download: true })} download aria-label="Download" title="Download original"><Download size={21} /></a>
                {!trashMode && <button className={iconBtn} onClick={() => setAlbumOpen(true)} aria-label="Add to album" title="Add to album"><FolderPlus size={21} /></button>}
                {!isVideo && <><button className={cn(iconBtn, 'relative')} onClick={() => setFacesOpen(true)} aria-label="People in this photo" title="People in this photo (p)">
                  <ScanFace size={21} />
                  {item.faces > 0 && <span className="absolute top-0.5 right-0.5 min-w-4 h-4 px-1 rounded-full bg-accent text-accent-fg text-[10px] font-semibold grid place-items-center">{item.faces}</span>}
                </button>
                <button className={iconBtn} onClick={() => setSimilarOpen(true)} aria-label="Similar" title="Similar images"><Images size={21} /></button></>}
                <button className={iconBtn} onClick={trash} aria-label={trashMode ? 'Restore' : 'Delete'} title={trashMode ? 'Restore' : 'Move to Trash'}>
                  {trashMode ? <RotateCcw size={21} /> : <Trash2 size={21} />}
                </button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      <AnimatePresence>
        {info && d && (
          <motion.aside
            initial={{ x: 40, opacity: 0 }}
            animate={{ x: 0, opacity: 1 }}
            exit={{ x: 40, opacity: 0 }}
            className="fixed md:static inset-x-0 bottom-0 md:inset-auto z-20 md:z-auto w-full md:w-[360px] max-h-[62vh] md:max-h-none overflow-y-auto bg-[#111113] md:border-l border-white/10 rounded-t-3xl md:rounded-none pb-safe text-[14px]"
          >
            <InfoPanel d={d} onClose={() => setInfo(false)} onRotate={rotate} />
          </motion.aside>
        )}
      </AnimatePresence>

      <AddToAlbum open={albumOpen} onOpenChange={setAlbumOpen} ids={[item.id]} onDone={() => setAlbumOpen(false)} />
      {!isVideo && <AskChatGPT item={item} open={aiOpen} onOpenChange={setAiOpen} />}
      <SimilarDialog open={similarOpen} onOpenChange={setSimilarOpen} id={item.id} />
      <SamePersonSheet open={facesOpen} onOpenChange={setFacesOpen} detail={d} loading={detail.isLoading} />
    </motion.div>,
    document.body,
  )
}

function Progressive({ item, detail, fullRes, rotation, rotated, box }: { item: ImageItem; detail?: ImageDetail; fullRes: boolean; rotation: number; rotated: boolean; box: { w: number; h: number } }) {
  const [previewLoaded, setPreviewLoaded] = useState(false)
  const [fullLoaded, setFullLoaded] = useState(false)
  useEffect(() => {
    setPreviewLoaded(false)
    setFullLoaded(false)
  }, [item.id, item.v])
  const showFull = fullRes && detail
  // the original file is stored un-rotated; rotate it with CSS to match the thumbnails
  const origStyle = rotated
    ? { width: box.h, height: box.w, transform: `translate(-50%, -50%) rotate(${rotation}deg)`, left: '50%', top: '50%' }
    : { width: '100%', height: '100%', transform: rotation ? `rotate(${rotation}deg)` : undefined, left: 0, top: 0 }
  return (
    <>
      <img
        src={thumbUrl(item.id, 'l', item.v)}
        alt={item.filename}
        draggable={false}
        onLoad={() => setPreviewLoaded(true)}
        className={cn('absolute inset-0 w-full h-full object-contain transition-opacity duration-200', previewLoaded ? 'opacity-100' : 'opacity-0')}
      />
      {showFull && (
        <img
          src={originalUrl(item.id, { display: !detail.web_safe })}
          alt=""
          draggable={false}
          onLoad={() => setFullLoaded(true)}
          className={cn('absolute object-contain transition-opacity duration-300', fullLoaded ? 'opacity-100' : 'opacity-0')}
          style={origStyle}
        />
      )}
      {showFull && !fullLoaded && <div className="absolute top-3 left-1/2 -translate-x-1/2 text-[12px] bg-black/60 rounded-full px-3 py-1">Loading original…</div>}
    </>
  )
}

/** A video inside the photo viewer: native controls, poster first. The controls strip keeps its own touches,
 * so scrubbing the timeline doesn't swipe to the next photo or pull the viewer closed. */
function ViewerVideo({ item, box }: { item: ImageItem; box: { w: number; h: number } }) {
  const ref = useRef<HTMLVideoElement>(null)
  useEffect(() => {
    const v = ref.current
    if (!v) return
    const inControls = (e: PointerEvent) => {
      const r = v.getBoundingClientRect()
      if (e.clientY > r.bottom - 72) e.stopPropagation()
    }
    const stopClick = (e: MouseEvent) => e.stopPropagation()
    v.addEventListener('pointerdown', inControls)
    v.addEventListener('click', stopClick)
    v.play().catch(() => {
      v.muted = true
      v.play().catch(() => {})
    })
    return () => {
      v.removeEventListener('pointerdown', inControls)
      v.removeEventListener('click', stopClick)
      v.pause()
    }
  }, [])
  return (
    <video
      ref={ref}
      data-viewer-video
      src={streamUrl(item.id)}
      poster={thumbUrl(item.id, 'l', item.v)}
      controls
      playsInline
      preload="metadata"
      className="bg-black object-contain"
      style={{ width: box.w, height: box.h }}
    />
  )
}

function InfoPanel({ d, onClose, onRotate }: { d: ImageDetail; onClose: () => void; onRotate: (deg: number) => void }) {
  const [picker, setPicker] = useState<{ face: number; from?: number } | null>(null)
  const qc = useQueryClient()
  const toast = useToast()
  const mp = ((d.w * d.h) / 1e6).toFixed(1)
  const exif = d.exif as Record<string, string | number | number[]>
  async function confirm(face: number, person: number) {
    await api.post('/api/faces/confirm', { face_ids: [face], person_id: person })
    toast('Confirmed')
    qc.invalidateQueries({ queryKey: ['image', d.id] })
  }
  async function reject(face: number, person: number) {
    await api.post('/api/faces/reject', { face_ids: [face], person_id: person })
    toast('Marked as not this person')
    qc.invalidateQueries({ queryKey: ['image', d.id] })
  }
  const row = (k: string, v: React.ReactNode) => v != null && v !== '' && (
    <div className="flex justify-between gap-4 py-1.5"><span className="text-white/50">{k}</span><span className="text-right break-all">{v}</span></div>
  )
  return (
    <div className="p-5">
      <div className="flex items-center justify-between mb-4">
        <div className="text-[17px] font-semibold">Info</div>
        <button onClick={onClose} className="h-8 w-8 grid place-items-center rounded-full hover:bg-white/10" aria-label="Close info"><X size={18} /></button>
      </div>
      <div className="font-medium break-all">{d.filename}</div>
      <div className="text-white/50 mb-4">{fmtDate(d.taken_at, { dateStyle: 'full', timeStyle: 'short' })}{d.taken_source === 'mtime' && ' (file date)'}</div>
      {d.kind !== 'video' && <div className="flex items-center gap-2 mb-4">
        <span className="text-white/50 flex-1">Rotate <span className="text-[12px]">(display only, file unchanged)</span></span>
        <button className="h-9 w-9 grid place-items-center rounded-full bg-white/10 hover:bg-white/20" onClick={() => onRotate(-90)} aria-label="Rotate left"><RotateCcw size={17} /></button>
        <button className="h-9 w-9 grid place-items-center rounded-full bg-white/10 hover:bg-white/20" onClick={() => onRotate(90)} aria-label="Rotate right"><RotateCw size={17} /></button>
      </div>}
      <div className="rounded-2xl bg-white/5 p-3 mb-4">
        {row('Camera', [d.camera_make, d.camera_model].filter(Boolean).join(' '))}
        {row('Lens', exif.LensModel as string)}
        {row('Exposure', [exif.FNumber && `ƒ/${exif.FNumber}`, exif.ExposureTime && `${Number(exif.ExposureTime) < 1 ? `1/${Math.round(1 / Number(exif.ExposureTime))}` : exif.ExposureTime}s`, exif.ISOSpeedRatings && `ISO ${exif.ISOSpeedRatings}`, exif.FocalLength && `${exif.FocalLength}mm`].filter(Boolean).join(' · '))}
        {d.kind === 'video' ? row('Length', fmtClock(d.duration)) : null}
        {d.kind === 'video' ? row('Video', [`${d.w} × ${d.h}`, d.video_codec?.toUpperCase(), exif.FrameRate && `${exif.FrameRate} fps`].filter(Boolean).join(' · ')) : row('Dimensions', `${d.w} × ${d.h} · ${mp} MP`)}
        {d.kind === 'video' && d.poster_status === 'no_ffmpeg' ? row('Preview', 'Install ffmpeg for video posters') : null}
        {row('Size', fmtBytes(d.size))}
        {row('Format', d.ext.replace('.', '').toUpperCase())}
        {row('Location', Array.isArray(exif.GPS) ? (exif.GPS as number[]).join(', ') : null)}
        {row('Folder', d.folder)}
        {row('Path', <span className="text-[12px]">{d.path}</span>)}
        {!d.online && <div className="text-yellow-300 text-[13px] pt-1">Drive offline — original unavailable</div>}
      </div>
      {(d.albums.length > 0 || d.tags.length > 0) && (
        <div className="flex flex-wrap gap-1.5 mb-4">
          {d.albums.map((a) => <Link key={a.id} replace to={`/albums/${a.id}`} className="rounded-full bg-white/10 px-3 py-1 text-[13px]">{a.name}</Link>)}
          {d.tags.map((t) => <span key={t} className="rounded-full border border-white/15 px-3 py-1 text-[13px]">#{t}</span>)}
        </div>
      )}
      {d.kind !== 'video' && <>
      <div className="text-[13px] uppercase tracking-wider text-white/50 font-semibold mb-2">People</div>
      {d.face_status !== 'done' && <div className="text-white/50 mb-2">{d.face_status === 'pending' ? 'Face analysis pending…' : d.face_status === 'failed' ? `Face analysis failed: ${d.face_error}` : 'Not analysed'}</div>}
      {d.face_status === 'done' && d.faces.length === 0 && <div className="text-white/50">No faces detected</div>}
      <div className="space-y-2">
        {d.faces.map((f) => (
          <div key={f.id} className="flex items-center gap-3">
            <img src={faceUrl(f.id)} className="h-11 w-11 rounded-full object-cover bg-white/10" alt="" />
            <div className="flex-1 min-w-0">
              {f.person_id ? (
                <Link replace to={`/people/${f.person_id}`} className="font-medium truncate block">{f.person_name}</Link>
              ) : (
                <span className="text-white/60">Unknown</span>
              )}
              <div className="text-[12px] text-white/45">
                {f.state === 'suggested' ? `Suggested · ${(f.score ?? 0).toFixed(2)}` : f.state === 'auto' ? `Auto-matched · ${(f.score ?? 0).toFixed(2)}` : f.state === 'confirmed' ? 'Confirmed' : `Quality ${(f.quality * 100).toFixed(0)}%`}
              </div>
            </div>
            {f.person_id && f.state !== 'confirmed' && (
              <button className="h-8 w-8 grid place-items-center rounded-full bg-white/10 hover:bg-green-600" onClick={() => confirm(f.id, f.person_id!)} aria-label="Confirm"><Check size={15} /></button>
            )}
            {f.person_id && (
              <button className="h-8 w-8 grid place-items-center rounded-full bg-white/10 hover:bg-red-600" onClick={() => reject(f.id, f.person_id!)} aria-label="Not this person"><X size={15} /></button>
            )}
            <button className="h-8 w-8 grid place-items-center rounded-full bg-white/10 hover:bg-white/20" onClick={() => setPicker({ face: f.id, from: f.person_id && f.state === 'confirmed' ? f.person_id : undefined })} aria-label="Assign" title="Name / reassign"><UserRound size={15} /></button>
          </div>
        ))}
      </div>
      </>}
      {picker && (
        <PersonPicker
          open
          onOpenChange={(o) => !o && setPicker(null)}
          faceIds={[picker.face]}
          fromPersonId={picker.from}
          onDone={() => qc.invalidateQueries({ queryKey: ['image', d.id] })}
        />
      )}
    </div>
  )
}

function SimilarDialog({ open, onOpenChange, id }: { open: boolean; onOpenChange: (o: boolean) => void; id: number }) {
  const q = useQuery({ queryKey: ['similar', id], queryFn: () => api.get<{ items: ImageItem[] }>(`/api/images/${id}/similar?limit=48`), enabled: open })
  const [sub, setSub] = useState<number | null>(null)
  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange} title="Similar images" wide>
        {q.isLoading && <p className="text-muted">Searching…</p>}
        {q.data && q.data.items.length === 0 && <p className="text-muted">No visually similar images found.</p>}
        <div className="grid grid-cols-3 sm:grid-cols-4 gap-1">
          {q.data?.items.map((it, i) => (
            <button key={it.id} onClick={() => { onOpenChange(false); setSub(i) }} className="relative aspect-square bg-elev overflow-hidden rounded-md">
              <img src={thumbUrl(it.id, 's', it.v)} className="w-full h-full object-cover" alt="" loading="lazy" />
              <span className="absolute bottom-1 right-1 text-[10px] bg-black/60 text-white rounded px-1">{it.distance === 0 ? 'identical' : `Δ${it.distance}`}</span>
            </button>
          ))}
        </div>
        <p className="text-[12px] text-muted mt-3">Ranked by perceptual-hash distance (Δ = differing bits of 64).</p>
      </Dialog>
      <AnimatePresence>
        {sub !== null && q.data && <Viewer items={q.data.items} index={sub} onIndex={setSub} onClose={() => setSub(null)} />}
      </AnimatePresence>
    </>
  )
}

/** Calls useBackToClose while mounted: lets the phone Back gesture close a sheet before the viewer. */
function BackCloses({ onClose }: { onClose: () => void }) {
  useBackToClose(onClose)
  return null
}

interface SamePerson {
  mode: 'person' | 'lookalike'
  person?: { id: number; name: string }
  total: number
  threshold?: number | null
  items: (ImageItem & { score?: number })[]
}

const isNamed = (f: FaceInfo) => !!f.person_id && (f.state === 'confirmed' || f.state === 'auto')

/** Face button in the viewer: pick a face from this photo and see every photo of that person. */
function SamePersonSheet({ open, onOpenChange, detail, loading }: { open: boolean; onOpenChange: (o: boolean) => void; detail?: ImageDetail; loading: boolean }) {
  const qc = useQueryClient()
  const faces = (detail?.faces ?? []).slice().sort((a, b) => Number(isNamed(b)) - Number(isNamed(a)) || b.quality - a.quality)
  const [picked, setPicked] = useState<number | null>(null)
  const face = faces.find((f) => f.id === picked) ?? faces[0]
  const [naming, setNaming] = useState(false)
  const [sub, setSub] = useState<number | null>(null)
  const q = useQuery({
    queryKey: ['same-person', face?.id, face?.person_id, face?.state],
    queryFn: () => api.get<SamePerson>(`/api/faces/${face!.id}/same-person?limit=200`),
    enabled: open && !!face,
  })
  const r = q.data

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange} title="People in this photo" wide>
        {open && <BackCloses onClose={() => onOpenChange(false)} />}
        {loading || !detail ? (
          <div className="grid place-items-center h-32 text-muted"><Loader2 className="animate-spin" /></div>
        ) : detail.face_status !== 'done' ? (
          <p className="text-muted text-[15px] py-6 text-center">
            {detail.face_status === 'pending' ? 'Faces in this photo haven’t been analysed yet. Check back once indexing finishes.' : 'Faces could not be analysed for this photo.'}
          </p>
        ) : faces.length === 0 ? (
          <p className="text-muted text-[15px] py-6 text-center">No faces found in this photo.</p>
        ) : (
          <>
            {/* faces in this photo */}
            <div className="flex gap-3 overflow-x-auto no-scrollbar -mx-5 px-5 pb-1">
              {faces.map((f) => {
                const sel = f.id === face?.id
                return (
                  <button key={f.id} onClick={() => setPicked(f.id)} className="flex flex-col items-center gap-1 w-[76px] shrink-0">
                    <img src={faceUrl(f.id)} alt="" className={cn('h-[60px] w-[60px] rounded-full object-cover bg-elev transition', sel ? 'ring-[3px] ring-accent ring-offset-2 ring-offset-[var(--bg)]' : 'opacity-70')} />
                    <span className={cn('text-[12px] leading-tight text-center w-full line-clamp-2 break-words', sel ? 'font-semibold' : 'text-muted')}>
                      {isNamed(f) ? f.person_name : f.state === 'suggested' ? `${f.person_name}?` : 'Unnamed'}
                    </span>
                  </button>
                )
              })}
            </div>

            {/* who + action */}
            {face && (
              <div className="flex items-center gap-3 mt-4 mb-3">
                <div className="flex-1 min-w-0">
                  <div className="text-[17px] font-semibold truncate">{r?.mode === 'person' ? r.person?.name : 'Unnamed person'}</div>
                  <div className="text-[13px] text-muted">
                    {q.isLoading ? 'Searching…' : r?.mode === 'person'
                      ? `${r.total.toLocaleString()} ${r.total === 1 ? 'photo' : 'photos'}`
                      : r && r.total > 0 ? `${r.total.toLocaleString()} more ${r.total === 1 ? 'photo looks' : 'photos look'} like this face` : 'No other photos look like this face yet'}
                  </div>
                </div>
                {r?.mode === 'person' ? (
                  <Link replace to={`/people/${r.person!.id}`} onClick={() => onOpenChange(false)}><Button size="sm">Open</Button></Link>
                ) : (
                  <Button size="sm" variant="primary" onClick={() => setNaming(true)}><UserRound size={15} />Name</Button>
                )}
              </div>
            )}

            {/* photos */}
            {q.isLoading ? (
              <div className="grid grid-cols-3 sm:grid-cols-5 gap-[2px] -mx-5 sm:mx-0">{Array.from({ length: 9 }).map((_, i) => <div key={i} className="skeleton aspect-square" />)}</div>
            ) : (
              <div className="grid grid-cols-3 sm:grid-cols-5 gap-[2px] -mx-5 sm:mx-0 sm:rounded-xl overflow-hidden">
                {r?.items.map((it, i) => (
                  <button key={it.id} onClick={() => { onOpenChange(false); setSub(i) }} className="relative aspect-square bg-elev overflow-hidden active:opacity-80">
                    <img src={thumbUrl(it.id, 's', it.v)} className="w-full h-full object-cover" alt="" loading="lazy" />
                  </button>
                ))}
              </div>
            )}
            {r?.mode === 'lookalike' && r.total > 0 && (
              <p className="text-[12px] text-muted mt-3">Best matches first. Name this person to keep these photos together and improve recognition.</p>
            )}
            {r && r.total > r.items.length && r.mode === 'person' && (
              <p className="text-[12px] text-muted mt-3">Showing the {r.items.length} newest. Tap Open to see all.</p>
            )}
          </>
        )}
      </Dialog>
      {naming && face && (
        <PersonPicker
          open
          onOpenChange={(o) => !o && setNaming(false)}
          faceIds={[face.id]}
          onDone={() => {
            setNaming(false)
            qc.invalidateQueries({ queryKey: ['image', detail?.id] })
            qc.invalidateQueries({ queryKey: ['same-person'] })
          }}
        />
      )}
      <AnimatePresence>
        {sub !== null && r && <Viewer items={r.items} index={sub} onIndex={setSub} onClose={() => setSub(null)} />}
      </AnimatePresence>
    </>
  )
}
