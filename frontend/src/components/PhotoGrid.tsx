import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useWindowVirtualizer } from '@tanstack/react-virtual'
import { AnimatePresence } from 'framer-motion'
import { Check, ChevronDown, Grid2x2, Heart, LayoutGrid, Loader2, Minus, Play, Plus } from 'lucide-react'
import { lazy, memo, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, qs, thumbUrl, type ImageItem, type Page } from '../lib/api'
import { tick } from '../lib/haptics'
import { cn, dayKey, fmtClock, fmtDay } from '../lib/utils'
import SelectionBar from './SelectionBar'

const Viewer = lazy(() => import('./Viewer'))

export type GridParams = Record<string, string | number | boolean | undefined | null | (string | number)[]>
type Mode = 'justified' | 'square'
const GAP = 2
/** Grid sizes a pinch steps through on phones: about 5, 4, 3, 2 and 1 photos across. */
const PINCH_STEPS = [110, 150, 200, 300, 420]

type Row =
  | { kind: 'header'; key: string; label: string; h: number; count: number; ids: number[] }
  | { kind: 'photos'; key: string; h: number; cells: { item: ImageItem; w: number; h: number; index: number }[] }

function useGridPrefs() {
  const [mode, setMode] = useState<Mode>(() => (localStorage.getItem('rg-grid-mode') as Mode) || 'justified')
  const [size, setSize] = useState<number>(() => Number(localStorage.getItem('rg-grid-size')) || 200)
  useEffect(() => localStorage.setItem('rg-grid-mode', mode), [mode])
  useEffect(() => localStorage.setItem('rg-grid-size', String(size)), [size])
  return { mode, setMode, size, setSize }
}

function buildRows(items: ImageItem[], width: number, mode: Mode, size: number, group: boolean): Row[] {
  const rows: Row[] = []
  if (width <= 0) return rows
  const target = width < 500 ? Math.max(60, size * 0.62) : size
  const groups: { key: string; label: string; items: { item: ImageItem; index: number }[] }[] = []
  items.forEach((item, index) => {
    const key = group ? dayKey(item.taken_at) : 'all'
    let g = groups[groups.length - 1]
    if (!g || g.key !== key) {
      g = { key, label: group ? fmtDay(item.taken_at) : '', items: [] }
      groups.push(g)
    }
    g.items.push({ item, index })
  })
  for (const g of groups) {
    if (group) rows.push({ kind: 'header', key: `h-${g.key}-${g.items[0].index}`, label: g.label, h: 52, count: g.items.length, ids: g.items.map((x) => x.item.id) })
    if (mode === 'square') {
      const cols = Math.max(3, Math.round(width / target))
      const cell = (width - GAP * (cols - 1)) / cols
      for (let i = 0; i < g.items.length; i += cols) {
        const slice = g.items.slice(i, i + cols)
        rows.push({ kind: 'photos', key: `r-${slice[0].index}`, h: cell + GAP, cells: slice.map((x) => ({ ...x, w: cell, h: cell })) })
      }
    } else {
      let row: { item: ImageItem; index: number; ar: number }[] = []
      let sum = 0
      const flush = (full: boolean) => {
        if (!row.length) return
        const avail = width - GAP * (row.length - 1)
        const h = full ? avail / sum : Math.min(target, avail / sum)
        rows.push({ kind: 'photos', key: `r-${row[0].index}`, h: h + GAP, cells: row.map((x) => ({ item: x.item, index: x.index, w: x.ar * h, h })) })
        row = []
        sum = 0
      }
      for (const x of g.items) {
        const ar = Math.min(3, Math.max(0.4, (x.item.w || 1) / (x.item.h || 1)))
        row.push({ ...x, ar })
        sum += ar
        if (sum * target + GAP * (row.length - 1) >= width) flush(true)
      }
      flush(false)
    }
  }
  return rows
}

interface Props {
  params: GridParams
  header?: ReactNode
  empty?: ReactNode
  trashMode?: boolean
  toolbarExtra?: ReactNode
  onCount?: (n: number) => void
}

export default function PhotoGrid({ params, header, empty, trashMode, toolbarExtra, onCount }: Props) {
  const { mode, setMode, size, setSize } = useGridPrefs()
  const [sort, setSort] = useState<string>(String(params.sort ?? 'taken'))
  const [order, setOrder] = useState<'desc' | 'asc'>(params.sort === 'relevance' ? 'asc' : 'desc')
  const fullParams = useMemo(() => ({ ...params, sort, order }), [params, sort, order])
  const q = useInfiniteQuery({
    queryKey: ['images', fullParams],
    queryFn: ({ pageParam }) => api.get<Page>(`/api/images${qs({ ...fullParams, cursor: pageParam, limit: 200, count: !pageParam })}`),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
  const items = useMemo(() => q.data?.pages.flatMap((p) => p.items) ?? [], [q.data])
  const total = q.data?.pages[0]?.total
  useEffect(() => {
    if (total != null) onCount?.(total)
  }, [total, onCount])

  const wrapRef = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [offset, setOffset] = useState(0)
  useLayoutEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const ro = new ResizeObserver(() => {
      setWidth(el.clientWidth)
      setOffset(el.getBoundingClientRect().top + window.scrollY)
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const rows = useMemo(() => buildRows(items, width, mode, size, sort === 'taken'), [items, width, mode, size, sort])
  const virt = useWindowVirtualizer({
    count: rows.length,
    estimateSize: (i) => rows[i].h,
    overscan: 6,
    scrollMargin: offset,
    getItemKey: (i) => rows[i].key,
  })
  useEffect(() => virt.measure(), [rows, virt])

  // ---- pinch the grid to change photo size (phones), keeping the photo under your fingers in place
  const sizeRef = useRef(size)
  useLayoutEffect(() => {
    sizeRef.current = size
  }, [size])
  const anchor = useRef<{ index: number; clientY: number } | null>(null)
  useEffect(() => {
    const el = wrapRef.current
    if (!el) return
    let d0 = 0
    let fy = 0
    const dist = (t: TouchList) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY)
    const step = (dir: 1 | -1) => {
      const cur = sizeRef.current
      const i = PINCH_STEPS.findIndex((x) => x >= cur - 5)
      const at = i < 0 ? PINCH_STEPS.length - 1 : i
      const next = PINCH_STEPS[Math.min(PINCH_STEPS.length - 1, Math.max(0, at + dir))]
      if (next === cur) return
      // remember which photo is under the fingers
      const hit = document.elementFromPoint(window.innerWidth / 2, fy)?.closest('[data-index]') as HTMLElement | null
      if (hit) anchor.current = { index: Number(hit.dataset.index), clientY: fy }
      tick(10)
      sizeRef.current = next
      setSize(next)
      requestAnimationFrame(() => {
        el.style.transformOrigin = `50% ${fy - el.getBoundingClientRect().top}px`
        el.animate([{ transform: `scale(${dir > 0 ? 0.88 : 1.12})`, opacity: 0.55 }, { transform: 'none', opacity: 1 }], { duration: 260, easing: 'cubic-bezier(.2,.9,.25,1)' })
      })
    }
    const onStart = (e: TouchEvent) => {
      if (e.touches.length === 2) {
        d0 = dist(e.touches)
        fy = (e.touches[0].clientY + e.touches[1].clientY) / 2
      }
    }
    const onMove = (e: TouchEvent) => {
      if (e.touches.length !== 2 || !d0) return
      e.preventDefault()
      const r = dist(e.touches) / d0
      if (r > 1.28) { step(1); d0 = dist(e.touches) }
      else if (r < 0.78) { step(-1); d0 = dist(e.touches) }
    }
    const onEnd = (e: TouchEvent) => { if (e.touches.length < 2) d0 = 0 }
    const noZoom = (e: Event) => e.preventDefault()   // iOS Safari page zoom
    el.addEventListener('touchstart', onStart, { passive: true })
    el.addEventListener('touchmove', onMove, { passive: false })
    el.addEventListener('touchend', onEnd)
    el.addEventListener('gesturestart', noZoom)
    return () => {
      el.removeEventListener('touchstart', onStart)
      el.removeEventListener('touchmove', onMove)
      el.removeEventListener('touchend', onEnd)
      el.removeEventListener('gesturestart', noZoom)
    }
  }, [setSize])
  useLayoutEffect(() => {
    const a = anchor.current
    if (!a) return
    anchor.current = null
    let top = offset
    for (const r of rows) {
      if (r.kind === 'photos' && r.cells.some((c) => c.index === a.index)) {
        window.scrollTo({ top: Math.max(0, top + r.h / 2 - a.clientY), behavior: 'instant' })
        return
      }
      top += r.h
    }
  }, [rows, offset])

  // ---- date for any scroll position (fast-scroll bubble)
  const marks = useMemo(() => {
    const out: { top: number; label: string }[] = []
    if (sort !== 'taken') return out
    let top = offset
    let last = ''
    for (const r of rows) {
      if (r.kind === 'photos') {
        const ts = r.cells[0].item.taken_at
        const label = ts ? new Date(ts * 1000).toLocaleDateString(undefined, { month: 'long', year: 'numeric' }) : ''
        if (label !== last) out.push({ top, label })
        last = label
      }
      top += r.h
    }
    return out
  }, [rows, offset, sort])

  const vItems = virt.getVirtualItems()
  const lastIndex = vItems.length ? vItems[vItems.length - 1].index : 0
  useEffect(() => {
    if (lastIndex >= rows.length - 8 && q.hasNextPage && !q.isFetchingNextPage) q.fetchNextPage()
  }, [lastIndex, rows.length, q])

  // selection
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [selecting, setSelecting] = useState(false)
  const toggle = useCallback((id: number) => {
    setSelected((s) => {
      const n = new Set(s)
      if (n.has(id)) n.delete(id)
      else n.add(id)
      return n
    })
  }, [])
  const clearSel = useCallback(() => {
    setSelected(new Set())
    setSelecting(false)
  }, [])
  useEffect(() => {
    if (selected.size) setSelecting(true)
  }, [selected.size])

  const [viewer, setViewer] = useState<number | null>(null)
  const onOpen = useCallback(
    (index: number, id: number) => {
      if (selecting) toggle(id)
      else setViewer(index)
    },
    [selecting, toggle],
  )
  // While the viewer is open, keep the photo the user is on visible in the grid underneath
  // (they may swipe far away from the one they opened), so closing can zoom back into its tile.
  useEffect(() => {
    if (viewer === null) return
    let top = offset
    for (const r of rows) {
      if (r.kind === 'photos' && r.cells.some((c) => c.index === viewer)) {
        const viewTop = window.scrollY + 64          // below the sticky toolbar
        const viewBottom = window.scrollY + window.innerHeight - 72   // above the mobile tab bar
        if (top < viewTop || top + r.h > viewBottom) window.scrollTo({ top: Math.max(0, top - (window.innerHeight - r.h) / 2), behavior: 'instant' })
        return
      }
      top += r.h
    }
  }, [viewer, rows, offset])

  const qc = useQueryClient()
  const refresh = useCallback(() => qc.invalidateQueries({ queryKey: ['images'] }), [qc])

  return (
    <div>
      {header}
      <div className="sticky top-0 z-30 glass border-b border-line pt-safe md:pt-0">
        <div className="flex items-center gap-1.5 px-3 md:px-6 h-12 overflow-x-auto no-scrollbar">
          <div className="text-[13px] text-muted mr-auto whitespace-nowrap pl-1">
            {total != null ? `${total.toLocaleString()} ${total === 1 ? 'photo' : 'photos'}` : ' '}
          </div>
          {toolbarExtra}
          <label className="relative">
            <select
              value={`${sort}:${order}`}
              onChange={(e) => {
                const [s, o] = e.target.value.split(':')
                setSort(s)
                setOrder(o as 'asc' | 'desc')
              }}
              className="appearance-none h-8 pl-3 pr-7 rounded-full bg-elev border border-line text-[13px] outline-none"
              aria-label="Sort"
            >
              {params.sort === 'relevance' && <option value="relevance:asc">Best match</option>}
              <option value="taken:desc">Newest</option>
              <option value="taken:asc">Oldest</option>
              <option value="added:desc">Recently added</option>
              <option value="name:asc">Name A–Z</option>
              <option value="name:desc">Name Z–A</option>
              <option value="size:desc">Largest file</option>
              <option value="resolution:desc">Highest resolution</option>
            </select>
            <ChevronDown size={14} className="absolute right-2.5 top-1/2 -translate-y-1/2 pointer-events-none text-muted" />
          </label>
          <div className="hidden sm:flex items-center rounded-full bg-elev border border-line h-8">
            <button className="px-2 text-muted hover:text-fg" onClick={() => setSize((s) => Math.max(90, s - 40))} aria-label="Smaller"><Minus size={15} /></button>
            <button className="px-2 text-muted hover:text-fg" onClick={() => setSize((s) => Math.min(420, s + 40))} aria-label="Larger"><Plus size={15} /></button>
          </div>
          <button
            className="h-8 w-8 grid place-items-center rounded-full bg-elev border border-line text-muted hover:text-fg"
            onClick={() => setMode(mode === 'justified' ? 'square' : 'justified')}
            aria-label="Toggle layout"
            title={mode === 'justified' ? 'Uniform grid' : 'Masonry grid'}
          >
            {mode === 'justified' ? <Grid2x2 size={15} /> : <LayoutGrid size={15} />}
          </button>
          <button
            className={cn('h-8 px-3 shrink-0 rounded-full text-[13px] font-medium border', selecting ? 'bg-accent text-accent-fg border-transparent' : 'bg-elev border-line')}
            onClick={() => (selecting ? clearSel() : setSelecting(true))}
          >
            {selecting ? 'Done' : 'Select'}
          </button>
        </div>
      </div>

      <div ref={wrapRef} className="px-0 md:px-1">
        {q.isLoading ? (
          <GridSkeleton />
        ) : q.isError && items.length === 0 ? (
          <p role="alert" className="p-5 text-muted">{q.error.message}</p>
        ) : items.length === 0 ? (
          empty
        ) : (
          <div style={{ height: virt.getTotalSize(), position: 'relative' }}>
            {vItems.map((v) => {
              const row = rows[v.index]
              return (
                <div key={v.key} style={{ position: 'absolute', top: 0, left: 0, width: '100%', height: row.h, transform: `translateY(${v.start - virt.options.scrollMargin}px)` }}>
                  {row.kind === 'header' ? (
                    <div className="flex items-end justify-between h-full px-3 md:px-5 pb-2">
                      <span className="text-[17px] font-semibold tracking-tight">{row.label}</span>
                      {selecting && (
                        <button
                          className="text-accent text-[13px] font-medium"
                          onClick={() =>
                            setSelected((s) => {
                              const n = new Set(s)
                              const all = row.ids.every((id) => n.has(id))
                              row.ids.forEach((id) => (all ? n.delete(id) : n.add(id)))
                              return n
                            })
                          }
                        >
                          {row.ids.every((id) => selected.has(id)) ? 'Deselect' : 'Select'}
                        </button>
                      )}
                    </div>
                  ) : (
                    <div className="flex" style={{ gap: GAP }}>
                      {row.cells.map((c) => (
                        <Tile key={c.item.id} item={c.item} w={c.w} h={c.h} index={c.index} big={c.h > 300} selecting={selecting} selected={selected.has(c.item.id)} onOpen={onOpen} onToggle={toggle} />
                      ))}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}
        {q.isFetchingNextPage && <div className="py-6 grid place-items-center text-muted"><Loader2 size={20} className="animate-spin" /></div>}
      </div>
      {items.length > 60 && <Scrubber marks={marks} />}

      <AnimatePresence>
        {selecting && <SelectionBar ids={[...selected]} onDone={clearSel} trashMode={trashMode} onChanged={refresh} />}
      </AnimatePresence>
      <Suspense fallback={null}>
        <AnimatePresence>
          {viewer !== null && items[viewer] && (
            <Viewer
              items={items}
              index={viewer}
              onIndex={setViewer}
              onClose={() => setViewer(null)}
              onNeedMore={() => q.hasNextPage && !q.isFetchingNextPage && q.fetchNextPage()}
              trashMode={trashMode}
            />
          )}
        </AnimatePresence>
      </Suspense>
    </div>
  )
}

const Tile = memo(function Tile({
  item, w, h, index, big, selecting, selected, onOpen, onToggle,
}: {
  item: ImageItem; w: number; h: number; index: number; big: boolean; selecting: boolean; selected: boolean
  onOpen: (i: number, id: number) => void; onToggle: (id: number) => void
}) {
  const [loaded, setLoaded] = useState(false)
  const press = useRef<number | null>(null)
  return (
    <div
      data-index={index}
      data-photo-id={item.id}
      className="relative overflow-hidden bg-elev cursor-pointer select-none group active:brightness-[0.85] transition-[filter] duration-150"
      style={{ width: w, height: h, flexShrink: 0 }}
      onClick={() => onOpen(index, item.id)}
      onPointerDown={(e) => {
        if (e.pointerType !== 'touch') return
        press.current = window.setTimeout(() => {
          tick(14)
          onToggle(item.id)
          press.current = null
        }, 450)
      }}
      onPointerUp={() => press.current && clearTimeout(press.current)}
      onPointerMove={() => press.current && clearTimeout(press.current)}
      onContextMenu={(e) => e.preventDefault()}
    >
      <img
        src={thumbUrl(item.id, big ? 'l' : 'm', item.v)}
        alt={item.filename}
        loading="lazy"
        decoding="async"
        draggable={false}
        onLoad={() => setLoaded(true)}
        className={cn('fade h-full w-full object-cover transition-transform duration-200', loaded && 'loaded', selected && 'scale-[0.9] rounded-md')}
      />
      {item.kind === 'video' && (
        <span className="absolute right-1.5 top-1.5 flex items-center gap-0.5 rounded-full bg-black/55 pl-1 pr-1.5 h-[18px] text-[11px] font-semibold tabular-nums text-white">
          <Play size={10} className="fill-white" />{fmtClock(item.duration)}
        </span>
      )}
      {item.favorite && !selecting && <Heart size={14} className="absolute left-1.5 bottom-1.5 fill-white text-white drop-shadow" />}
      {(selecting || selected) && (
        <span
          className={cn(
            'absolute right-1.5 bottom-1.5 h-[22px] w-[22px] rounded-full border-[1.5px] grid place-items-center transition',
            selected ? 'bg-accent border-white' : 'bg-black/20 border-white/90',
          )}
        >
          {selected && <Check size={13} strokeWidth={3} className="text-white" />}
        </span>
      )}
      {!selecting && (
        <button
          className="hidden md:grid absolute left-1.5 top-1.5 h-[22px] w-[22px] rounded-full border-[1.5px] border-white/90 bg-black/20 place-items-center opacity-0 group-hover:opacity-100 transition"
          onClick={(e) => {
            e.stopPropagation()
            onToggle(item.id)
          }}
          aria-label="Select"
        />
      )}
    </div>
  )
})

function GridSkeleton() {
  return (
    <div className="grid grid-cols-3 sm:grid-cols-4 lg:grid-cols-6 gap-[2px] mt-12">
      {Array.from({ length: 24 }).map((_, i) => (
        <div key={i} className="skeleton aspect-square" />
      ))}
    </div>
  )
}

/**
 * Fast-scroll handle on the right edge (touch devices): appears while scrolling, drag it to fly through
 * years of photos with a month bubble. Only covers photos already loaded; more load as you reach the end.
 */
function Scrubber({ marks }: { marks: { top: number; label: string }[] }) {
  const [show, setShow] = useState(false)
  const [drag, setDrag] = useState(false)
  const [frac, setFrac] = useState(0)
  const hide = useRef<number>(0)
  const coarse = useMemo(() => matchMedia('(pointer: coarse)').matches, [])
  const lastLabel = useRef('')
  useEffect(() => {
    if (!coarse) return
    const on = () => {
      const max = document.documentElement.scrollHeight - innerHeight
      if (max < innerHeight * 2) return
      setFrac(Math.min(1, Math.max(0, scrollY / max)))
      setShow(true)
      clearTimeout(hide.current)
      hide.current = window.setTimeout(() => setShow(false), 1400)
    }
    addEventListener('scroll', on, { passive: true })
    return () => {
      removeEventListener('scroll', on)
      clearTimeout(hide.current)
    }
  }, [coarse])
  const label = drag ? marks.findLast((mark) => mark.top <= scrollY + innerHeight * 0.3)?.label : undefined
  useEffect(() => {
    if (label && label !== lastLabel.current) {
      lastLabel.current = label
      tick(4)
    }
  }, [label])
  if (!coarse) return null
  const TOP = 64, BOTTOM = 92, THUMB = 44
  const move = (clientY: number) => {
    const track = innerHeight - TOP - BOTTOM - THUMB
    const f = Math.min(1, Math.max(0, (clientY - TOP - THUMB / 2) / track))
    window.scrollTo({ top: f * (document.documentElement.scrollHeight - innerHeight), behavior: 'instant' })
  }
  return (
    <div
      className={cn('scrubber md:hidden fixed right-0 z-30 touch-none', show || drag ? 'opacity-100' : 'opacity-0 pointer-events-none')}
      style={{ top: `calc(env(safe-area-inset-top) + ${TOP}px)`, bottom: `calc(env(safe-area-inset-bottom) + ${BOTTOM}px)`, width: 44 }}
    >
      <div
        className="absolute right-1.5 flex items-center"
        style={{ top: `calc(${frac} * (100% - ${THUMB}px))`, height: THUMB }}
        onPointerDown={(e) => { try { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId) } catch { /* pointer gone */ } setDrag(true); tick() }}
        onPointerMove={(e) => drag && (clearTimeout(hide.current), move(e.clientY))}
        onPointerUp={() => { setDrag(false); hide.current = window.setTimeout(() => setShow(false), 1200) }}
        onPointerCancel={() => setDrag(false)}
      >
        {drag && label && (
          <div className="absolute right-12 whitespace-nowrap glass border border-line shadow-lg rounded-full px-3.5 py-1.5 text-[14px] font-semibold">{label}</div>
        )}
        <div className={cn('h-11 w-8 rounded-full glass border border-line shadow-md grid place-items-center transition-transform', drag && 'scale-110')}>
          <ChevronDown size={14} className="rotate-180 -mb-1 text-muted" />
          <ChevronDown size={14} className="-mt-1 text-muted" />
        </div>
      </div>
    </div>
  )
}
