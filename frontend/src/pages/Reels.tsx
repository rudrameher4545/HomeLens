import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { ChevronLeft, Clapperboard, Download, Heart, Info, Loader2, Play, Shuffle, Trash2, Volume2, VolumeX } from 'lucide-react'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { Dialog } from '../components/ui'
import { useToast } from '../lib/toast'
import { api, originalUrl, qs, streamUrl, thumbUrl, type ImageDetail, type ImageItem } from '../lib/api'
import { tick } from '../lib/haptics'
import { useBackToClose } from '../lib/useBackToClose'
import { cn, fmtBytes, fmtClock, fmtDate } from '../lib/utils'

interface ReelsPage {
  items: ImageItem[]
  next_cursor: string | null
  total?: number
  seed?: number
  tools: { ffmpeg: boolean; ffprobe: boolean }
}

const PAGE = 12

/** Full-screen vertical video feed: one video per screen, swipe up/down, autoplay the visible one. */
export default function ReelsPage() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const reduce = useReducedMotion()
  const [shuffle, setShuffle] = useState(() => localStorage.getItem('rg-reels-shuffle') === '1')
  const [seed, setSeed] = useState(() => Math.floor(Math.random() * 2 ** 30))
  const [muted, setMuted] = useState(() => localStorage.getItem('rg-reels-muted') !== '0')
  const [active, setActive] = useState(0)
  const [hidden, setHidden] = useState<Set<number>>(new Set())
  const [favs, setFavs] = useState<Record<number, boolean>>({})
  const [infoId, setInfoId] = useState<number | null>(null)
  const feedRef = useRef<HTMLDivElement>(null)

  useEffect(() => localStorage.setItem('rg-reels-muted', muted ? '1' : '0'), [muted])
  useEffect(() => localStorage.setItem('rg-reels-shuffle', shuffle ? '1' : '0'), [shuffle])

  const q = useInfiniteQuery({
    queryKey: ['reels', shuffle, shuffle ? seed : 0],
    queryFn: ({ pageParam }) => api.get<ReelsPage>(`/api/reels${qs({ cursor: pageParam as string | undefined, limit: PAGE, shuffle, seed: shuffle ? seed : undefined })}`),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    staleTime: 60_000,
  })
  const items = useMemo(() => (q.data?.pages.flatMap((p) => p.items) ?? []).filter((it) => !hidden.has(it.id)), [q.data, hidden])
  if (items.length && active >= items.length) setActive(items.length - 1)
  const tools = q.data?.pages[0]?.tools
  const cur = items[active]

  // keep loading as you get near the end
  useEffect(() => {
    if (active >= items.length - 3 && q.hasNextPage && !q.isFetchingNextPage) q.fetchNextPage()
  }, [active, items.length, q])

  // which reel fills the screen
  useEffect(() => {
    const el = feedRef.current
    if (!el) return
    let raf = 0
    const on = () => {
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(() => {
        const i = Math.round(el.scrollTop / Math.max(1, el.clientHeight))
        setActive(i)
      })
    }
    el.addEventListener('scroll', on, { passive: true })
    return () => {
      el.removeEventListener('scroll', on)
      cancelAnimationFrame(raf)
    }
  }, [])

  const goTo = useCallback((i: number) => {
    const el = feedRef.current
    if (!el) return
    el.scrollTo({ top: i * el.clientHeight, behavior: reduce ? 'auto' : 'smooth' })
  }, [reduce])

  const close = useCallback(() => {
    if ((history.state as { idx?: number } | null)?.idx) navigate(-1)
    else navigate('/', { replace: true })
  }, [navigate])

  const isFav = (it: ImageItem) => favs[it.id] ?? it.favorite
  const setFav = useCallback(async (it: ImageItem, value: boolean) => {
    setFavs((f) => ({ ...f, [it.id]: value }))
    try {
      await api.post('/api/images/favorite', { ids: [it.id], value })
      qc.invalidateQueries({ queryKey: ['images'] })
      qc.invalidateQueries({ queryKey: ['image', it.id] })
    } catch {
      setFavs((f) => ({ ...f, [it.id]: !value }))
      toast('Could not update favorite')
    }
  }, [qc, toast])

  const remove = useCallback(async (it: ImageItem) => {
    tick(12)
    await api.post('/api/images/trash', { ids: [it.id] })
    setHidden((h) => new Set(h).add(it.id))
    toast('Moved to Trash')
    qc.invalidateQueries({ queryKey: ['images'] })
  }, [qc, toast])

  const toggleMute = useCallback(() => {
    tick()
    setMuted((m) => !m)
  }, [])
  const mute = useCallback(() => setMuted(true), [])

  // keyboard: ↑/↓ (or j/k) move, m mutes, f favorites, Esc closes
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (document.querySelector('[role=dialog]') || (e.target as HTMLElement)?.tagName === 'INPUT') return
      if (e.key === 'ArrowDown' || e.key === 'j' || e.key === 'PageDown') { e.preventDefault(); goTo(Math.min(items.length - 1, active + 1)) }
      else if (e.key === 'ArrowUp' || e.key === 'k' || e.key === 'PageUp') { e.preventDefault(); goTo(Math.max(0, active - 1)) }
      else if (e.key === 'm') toggleMute()
      else if (e.key === 'f' && cur) setFav(cur, !isFav(cur))
      else if (e.key === 'Escape') close()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  useEffect(() => {
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = ''
    }
  }, [])

  const reshuffle = () => {
    tick()
    if (!shuffle) setSeed(Math.floor(Math.random() * 2 ** 30))
    setShuffle((s) => !s)
    feedRef.current?.scrollTo({ top: 0 })
    setActive(0)
  }

  const btn = 'h-10 w-10 grid place-items-center rounded-full text-white/90 hover:bg-white/10 active:scale-95 transition'
  // Portal to <body> like the photo viewer: sits above the mobile tab bar and outside the page fade.
  return createPortal(
    <motion.div
      className="fixed inset-0 z-[55] bg-black text-white select-none"
      initial={reduce ? { opacity: 0 } : { opacity: 0, scale: 0.98 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={{ duration: 0.22, ease: [0.2, 0.8, 0.2, 1] }}
    >
      <div ref={feedRef} className="h-full w-full overflow-y-scroll snap-y snap-mandatory no-scrollbar overscroll-contain">
        {items.map((it, i) => (
          <section key={it.id} className="relative h-full w-full snap-start snap-always overflow-hidden">
            {Math.abs(i - active) <= 2 ? (
              <Reel
                item={it}
                active={i === active}
                load={Math.abs(i - active) <= 1}
                muted={muted}
                favorite={isFav(it)}
                reduce={!!reduce}
                onMuteBlocked={mute}
                onDoubleTap={() => {
                  tick(14)
                  if (!isFav(it)) setFav(it, true)
                }}
              />
            ) : (
              <div className="absolute inset-0" />
            )}
          </section>
        ))}
        {q.isLoading && <div className="h-full grid place-items-center"><Loader2 className="animate-spin text-white/70" /></div>}
        {!q.isLoading && items.length === 0 && (
          <div className="h-full grid place-items-center px-8 text-center">
            <div className="rise">
              <div className="mx-auto mb-5 h-16 w-16 rounded-[22px] bg-white/10 grid place-items-center"><Clapperboard size={28} /></div>
              <div className="text-[20px] font-semibold">No videos yet</div>
              <p className="text-white/60 mt-2 text-[15px] max-w-xs">Videos (.mp4, .mov, .m4v, .webm, .mkv) in your library folders show up here after the next scan.</p>
            </div>
          </div>
        )}
      </div>

      {/* top bar */}
      <div className="pointer-events-none absolute top-0 inset-x-0 pt-safe bg-gradient-to-b from-black/60 to-transparent">
        <div className="pointer-events-auto flex items-center gap-1 px-2 h-14">
          <button className={btn} onClick={close} aria-label="Close Reels"><ChevronLeft size={24} /></button>
          <div className="flex-1 font-display text-[17px] font-semibold tracking-tight">Reels</div>
          <button className={cn(btn, shuffle && 'bg-white/15')} onClick={reshuffle} aria-label="Shuffle" title={shuffle ? 'Newest first' : 'Shuffle'}><Shuffle size={19} /></button>
          <button className={btn} onClick={toggleMute} aria-label={muted ? 'Unmute' : 'Mute'} title="Sound (m)">{muted ? <VolumeX size={20} /> : <Volume2 size={20} />}</button>
        </div>
        {tools && !tools.ffmpeg && (
          <div className="mx-auto w-fit text-[12px] text-white/75 bg-white/10 rounded-full px-3 py-1">Install ffmpeg on your host device for video previews and dates</div>
        )}
      </div>

      {/* right rail + caption for the visible reel */}
      {cur && (
        <>
          <div className="absolute right-1.5 bottom-[calc(env(safe-area-inset-bottom)+56px)] flex flex-col items-center gap-2">
            <RailButton label="Favorite" onClick={() => { tick(); setFav(cur, !isFav(cur)) }}>
              <motion.span key={isFav(cur) ? 'on' : 'off'} className="grid" initial={{ scale: isFav(cur) && !reduce ? 0.5 : 1 }} animate={{ scale: 1 }} transition={{ type: 'spring', stiffness: 600, damping: 14 }}>
                <Heart size={27} className={cn('drop-shadow', isFav(cur) && 'fill-[#ff375f] text-[#ff375f]')} />
              </motion.span>
            </RailButton>
            <RailButton label={muted ? 'Unmute' : 'Mute'} onClick={toggleMute}>{muted ? <VolumeX size={25} /> : <Volume2 size={25} />}</RailButton>
            <RailButton label="Info" onClick={() => { tick(); setInfoId(cur.id) }}><Info size={25} /></RailButton>
            <a className="flex flex-col items-center gap-0.5 w-14 active:scale-95 transition" href={originalUrl(cur.id, { download: true })} download aria-label="Download" onClick={() => tick()}>
              <span className="h-11 w-11 grid place-items-center rounded-full bg-black/25 backdrop-blur-sm"><Download size={24} /></span>
            </a>
            <RailButton label="Delete" onClick={() => remove(cur)}><Trash2 size={24} /></RailButton>
          </div>
          <div className="pointer-events-none absolute left-0 right-16 bottom-[calc(env(safe-area-inset-bottom)+22px)] px-4">
            <AnimatePresence mode="wait">
              <motion.div key={cur.id} initial={{ opacity: 0, y: reduce ? 0 : 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}>
                <div className="text-[16px] font-semibold drop-shadow">{fmtDate(cur.taken_at, { dateStyle: 'medium' })}</div>
                <div className="text-[13px] text-white/75 truncate drop-shadow">{fmtDate(cur.taken_at, { timeStyle: 'short' })} · {cur.filename}</div>
              </motion.div>
            </AnimatePresence>
          </div>
        </>
      )}

      {infoId !== null && <ReelInfo id={infoId} onClose={() => setInfoId(null)} />}
    </motion.div>,
    document.body,
  )
}

function RailButton({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button className="flex flex-col items-center gap-0.5 w-14 active:scale-95 transition" onClick={onClick} aria-label={label} title={label}>
      <span className="h-11 w-11 grid place-items-center rounded-full bg-black/25 backdrop-blur-sm">{children}</span>
    </button>
  )
}

type Burst = { key: number; x: number; y: number }

const Reel = memo(function Reel({
  item, active, load, muted, favorite, reduce, onMuteBlocked, onDoubleTap,
}: {
  item: ImageItem; active: boolean; load: boolean; muted: boolean; favorite: boolean; reduce: boolean
  onMuteBlocked: () => void; onDoubleTap: () => void
}) {
  const ref = useRef<HTMLVideoElement>(null)
  const bar = useRef<HTMLDivElement>(null)
  const [paused, setPaused] = useState(false)
  const [waiting, setWaiting] = useState(false)
  const [bursts, setBursts] = useState<Burst[]>([])
  const lastTap = useRef(0)
  const tapTimer = useRef(0)
  const portrait = item.h >= item.w

  // play the visible reel, pause (and rewind) the others
  useEffect(() => {
    const v = ref.current
    if (!v) return
    if (active) {
      v.play().catch((e: DOMException) => {
        // browsers refuse autoplay with sound until the user has interacted: fall back to muted
        if (e.name === 'NotAllowedError' && !v.muted) {
          onMuteBlocked()
          v.muted = true
          v.play().catch(() => setPaused(true))
        } else if (e.name !== 'AbortError') {
          setPaused(true)
        }
      })
    } else {
      v.pause()
      try { v.currentTime = 0 } catch { /* not loaded yet */ }
    }
  }, [active, load, onMuteBlocked])

  // thin progress bar, updated per frame without re-rendering
  useEffect(() => {
    if (!active) return
    let raf = 0
    const loop = () => {
      const v = ref.current
      if (v && bar.current && v.duration) bar.current.style.transform = `scaleX(${v.currentTime / v.duration})`
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [active])

  const togglePlay = () => {
    const v = ref.current
    if (!v) return
    if (v.paused) v.play().catch(() => setPaused(true))
    else v.pause()
  }

  // one tap = play/pause, two quick taps = favorite with a heart where you tapped
  const onTap = (e: React.MouseEvent) => {
    const now = Date.now()
    if (now - lastTap.current < 280) {
      clearTimeout(tapTimer.current)
      lastTap.current = 0
      const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
      setBursts((b) => [...b, { key: now, x: e.clientX - r.left, y: e.clientY - r.top }])
      onDoubleTap()
      return
    }
    lastTap.current = now
    tapTimer.current = window.setTimeout(() => {
      tick()
      togglePlay()
    }, 280)
  }
  useEffect(() => () => clearTimeout(tapTimer.current), [])

  const seek = (e: React.PointerEvent) => {
    const v = ref.current
    if (!v || !v.duration) return
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    v.currentTime = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * v.duration
  }

  return (
    <div className="absolute inset-0" onClick={onTap}>
      <img src={thumbUrl(item.id, 'l', item.v)} alt="" draggable={false} className={cn('absolute inset-0 h-full w-full', portrait ? 'object-cover sm:object-contain' : 'object-contain')} />
      {load && (
        <video
          ref={ref}
          src={streamUrl(item.id)}
          poster={thumbUrl(item.id, 'l', item.v)}
          muted={muted}
          loop
          playsInline
          preload="auto"
          disablePictureInPicture
          onPlay={() => setPaused(false)}
          onPause={() => setPaused(true)}
          onWaiting={() => setWaiting(true)}
          onPlaying={() => setWaiting(false)}
          className={cn('absolute inset-0 h-full w-full bg-transparent', portrait ? 'object-cover sm:object-contain' : 'object-contain')}
        />
      )}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-40 bg-gradient-to-t from-black/60 to-transparent" />

      <AnimatePresence>
        {active && paused && (
          <motion.div className="pointer-events-none absolute inset-0 grid place-items-center" initial={{ opacity: 0, scale: reduce ? 1 : 1.3 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}>
            <span className="h-20 w-20 rounded-full bg-black/35 backdrop-blur-sm grid place-items-center"><Play size={36} className="fill-white ml-1" /></span>
          </motion.div>
        )}
      </AnimatePresence>
      {active && waiting && !paused && <Loader2 className="pointer-events-none absolute left-1/2 top-1/2 -ml-4 -mt-4 animate-spin text-white/80" size={32} />}

      {bursts.map((b) => (
        <motion.div
          key={b.key}
          className="pointer-events-none absolute"
          style={{ left: b.x - 48, top: b.y - 48 }}
          initial={reduce ? { opacity: 0 } : { opacity: 0, scale: 0.4, rotate: -12 }}
          animate={reduce ? { opacity: [0, 1, 0] } : { opacity: [0, 1, 1, 0], scale: [0.4, 1.15, 1, 1.25], rotate: [-12, 0, 0, 0], y: [0, 0, 0, -40] }}
          transition={{ duration: reduce ? 0.6 : 0.9, times: reduce ? undefined : [0, 0.25, 0.6, 1], ease: 'easeOut' }}
          onAnimationComplete={() => setBursts((all) => all.filter((x) => x.key !== b.key))}
        >
          <Heart size={96} className="fill-[#ff375f] text-[#ff375f] drop-shadow-xl" />
        </motion.div>
      ))}

      {/* thin, scrubbable progress bar */}
      <div
        className="absolute inset-x-0 bottom-[env(safe-area-inset-bottom)] h-5 flex items-end touch-none cursor-pointer"
        onClick={(e) => e.stopPropagation()}
        onPointerDown={(e) => {
          e.stopPropagation()
          try { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId) } catch { /* pointer gone */ }
          seek(e)
        }}
        onPointerMove={(e) => e.buttons && seek(e)}
        aria-label="Seek"
      >
        <div className="h-[3px] w-full bg-white/20">
          <div ref={bar} className="h-full w-full origin-left bg-white" style={{ transform: 'scaleX(0)' }} />
        </div>
      </div>
      {favorite && <span className="sr-only">Favorite</span>}
    </div>
  )
})

function ReelInfo({ id, onClose }: { id: number; onClose: () => void }) {
  useBackToClose(onClose) // phone Back closes the sheet first, then Reels
  const q = useQuery({ queryKey: ['image', id], queryFn: () => api.get<ImageDetail>(`/api/images/${id}`) })
  const d = q.data
  const row = (k: string, v: React.ReactNode) => v != null && v !== '' && (
    <div className="flex justify-between gap-4 py-1.5"><span className="text-muted">{k}</span><span className="text-right break-all">{v}</span></div>
  )
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Video info">
      {!d ? (
        <div className="grid place-items-center h-24 text-muted"><Loader2 className="animate-spin" /></div>
      ) : (
        <div className="text-[14px]">
          <div className="font-medium break-all">{d.filename}</div>
          <div className="text-muted mb-3">{fmtDate(d.taken_at, { dateStyle: 'full', timeStyle: 'short' })}{d.taken_source === 'mtime' && ' (file date)'}</div>
          <div className="rounded-2xl bg-elev border border-line px-3 py-1.5">
            {row('Length', fmtClock(d.duration))}
            {row('Resolution', `${d.w} × ${d.h}`)}
            {row('Codec', d.video_codec?.toUpperCase())}
            {row('Frame rate', d.exif.FrameRate ? `${d.exif.FrameRate} fps` : null)}
            {row('Camera', [d.camera_make, d.camera_model].filter(Boolean).join(' '))}
            {row('Size', fmtBytes(d.size))}
            {row('Folder', d.folder)}
            {row('Path', <span className="text-[12px]">{d.path}</span>)}
            {d.poster_status === 'no_ffmpeg' && <div className="text-warn text-[13px] py-1">Install ffmpeg for a preview frame and capture date.</div>}
            {!d.online && <div className="text-warn text-[13px] py-1">Drive offline — video unavailable</div>}
          </div>
        </div>
      )}
    </Dialog>
  )
}
