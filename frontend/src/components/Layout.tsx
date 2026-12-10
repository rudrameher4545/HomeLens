import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Album, CalendarClock, ChevronRight, Clapperboard, Copy, Folder, Heart, Images, LayoutDashboard, LogOut, MapPin, Menu, PanelLeftClose, PanelLeftOpen, ScanFace,
  Search, Settings, Sparkles, Trash2, UserRoundSearch, Users, type LucideIcon,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { api, setCsrf } from '../lib/api'
import { cn } from '../lib/utils'
import { motion } from 'framer-motion'
import { tick } from '../lib/haptics'
import { Dialog } from './ui'

type Item = { to: string; label: string; icon: LucideIcon; end?: boolean; badge?: 'review' | 'unknown' }
const GROUPS: { title?: string; items: Item[] }[] = [
  {
    items: [
      { to: '/', label: 'Photos', icon: Images, end: true },
      { to: '/reels', label: 'Reels', icon: Clapperboard },
      { to: '/favorites', label: 'Favorites', icon: Heart },
      { to: '/recent', label: 'Recently Added', icon: Sparkles },
      { to: '/search', label: 'Search', icon: Search },
    ],
  },
  {
    title: 'People',
    items: [
      { to: '/people', label: 'People', icon: Users },
      { to: '/unknown', label: 'Name Faces', icon: UserRoundSearch, badge: 'unknown' },
      { to: '/review', label: 'Review Matches', icon: ScanFace, badge: 'review' },
    ],
  },
  {
    title: 'Library',
    items: [
      { to: '/albums', label: 'Albums', icon: Album },
      { to: '/map', label: 'Map', icon: MapPin },
      { to: '/memories', label: 'Memories', icon: CalendarClock },
      { to: '/folders', label: 'Folders', icon: Folder },
      { to: '/duplicates', label: 'Duplicates', icon: Copy },
      { to: '/trash', label: 'Trash', icon: Trash2 },
    ],
  },
]
const FOOTER: Item[] = [
  { to: '/overview', label: 'Overview', icon: LayoutDashboard },
  { to: '/settings', label: 'Settings', icon: Settings },
]

const BOTTOM: Item[] = [
  { to: '/', label: 'Photos', icon: Images, end: true },
  { to: '/people', label: 'People', icon: Users },
  { to: '/search', label: 'Search', icon: Search },
  { to: '/albums', label: 'Albums', icon: Album },
]

interface MiniStats {
  images: { total: number; indexed: number; pending: number; ready_pending: number }
  faces: { suggested: number; unrecognized: number }
  paused: boolean
  current_job: number | null
  speed_ips: number
  eta_s: number | null
  folders: { status: string }[]
}

function useStatus() {
  return useQuery({
    queryKey: ['stats'],
    queryFn: () => api.get<MiniStats>('/api/stats'),
    refetchInterval: (q) => {
      const d = q.state.data
      return d && (d.current_job || (d.images.ready_pending > 0 && !d.paused)) ? 4000 : 30_000
    },
  })
}

function fmtEta(s: number | null) {
  if (!s) return ''
  if (s < 90) return 'under 2 min left'
  if (s < 3600) return `about ${Math.round(s / 60)} min left`
  return `about ${(s / 3600).toFixed(1)} h left`
}

/** One-line library status: indexing progress, paused, drive offline, or up to date. */
function StatusCard({ compact, inSheet }: { compact?: boolean; inSheet?: boolean }) {
  const { data: d } = useStatus()
  if (!d) return null
  const total = d.images.total
  const done = d.images.indexed
  const pct = total ? Math.floor((done / total) * 100) : 0
  const offline = d.folders.filter((f) => f.status !== 'online').length
  const ready = d.images.ready_pending
  const working = !!d.current_job || (ready > 0 && !d.paused)
  let title: string
  let sub: string
  let tone = 'text-muted'
  if (!d.folders.length) {
    title = 'No folders yet'
    sub = 'Add one in Settings'
  } else if (working) {
    title = ready > 0 ? `Finding faces · ${pct}%` : 'Indexing library…'
    sub = ready > 0 ? `${ready.toLocaleString()} photos to go${d.eta_s ? ' · ' + fmtEta(d.eta_s) : ''}` : 'Local background processing'
    tone = 'text-accent'
  } else if (d.paused && d.images.pending > 0) {
    title = 'Indexing paused'
    sub = `${d.images.pending.toLocaleString()} photos waiting`
    tone = 'text-warn'
  } else if (d.images.pending > 0) {
    title = 'Waiting for folders'
    sub = `${d.images.pending.toLocaleString()} photos waiting`
    tone = 'text-warn'
  } else {
    title = 'Up to date'
    sub = `${total.toLocaleString()} photos`
  }
  if (compact) {
    return (
      <div className={cn('h-1 rounded-full bg-line overflow-hidden mx-3', !working && 'opacity-0')} title={title}>
        <div className="h-full bg-accent transition-[width] duration-700" style={{ width: `${pct}%` }} />
      </div>
    )
  }
  return (
    <Link to="/overview" className={cn('block rounded-xl px-3 py-2.5 bg-elev/70 border border-line hover:bg-elev transition-colors', !inSheet && 'mx-2.5 mb-1')}>
      <div className={cn('text-[13px] font-medium flex items-center gap-1.5', tone)}>
        {working && <span className="relative flex h-2 w-2"><span className="absolute inline-flex h-full w-full rounded-full bg-accent opacity-60 animate-ping" /><span className="relative inline-flex h-2 w-2 rounded-full bg-accent" /></span>}
        {title}
      </div>
      <div className="text-[12px] text-muted truncate">{sub}</div>
      {working && ready > 0 && (
        <div className="h-1 rounded-full bg-line overflow-hidden mt-2">
          <div className="h-full bg-accent transition-[width] duration-700" style={{ width: `${pct}%` }} />
        </div>
      )}
      {offline > 0 && <div className="text-[12px] text-warn mt-1">{offline === 1 ? '1 drive offline' : `${offline} drives offline`}</div>}
    </Link>
  )
}

function Badge({ n, strong }: { n: number; strong?: boolean }) {
  if (!n) return null
  return (
    <span className={cn('text-[11px] rounded-full px-1.5 min-w-5 text-center tabular-nums', strong ? 'bg-accent text-accent-fg' : 'bg-sunken text-muted')}>
      {n > 999 ? '999+' : n.toLocaleString()}
    </span>
  )
}

export default function Layout({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('rg-sidebar') === '1')
  const qc = useQueryClient()
  const loc = useLocation()
  const { data: stats } = useStatus()
  const [more, setMore] = useState(false)
  const badges = { review: stats?.faces.suggested ?? 0, unknown: stats?.faces.unrecognized ?? 0 }
  const inMore = !BOTTOM.some((b) => (b.end ? loc.pathname === b.to : loc.pathname.startsWith(b.to)))
  const navItem = (item: Item) => (
    <NavLink
      key={item.to}
      to={item.to}
      end={item.end}
      title={collapsed ? item.label : undefined}
      className={({ isActive }) =>
        cn(
          'relative flex items-center gap-3 rounded-[10px] h-9 text-[14px] transition-colors',
          collapsed ? 'justify-center' : 'px-2.5',
          isActive ? 'text-accent font-medium' : 'text-fg/85 hover:bg-elev',
        )
      }
    >
      {({ isActive }) => (
        <>
      {isActive && <motion.span layoutId="side-pill" className="absolute inset-0 rounded-[10px] bg-sel" transition={{ type: 'spring', stiffness: 520, damping: 40 }} />}
      <item.icon size={18} strokeWidth={1.8} className="relative" />
      {!collapsed && <span className="relative flex-1 truncate">{item.label}</span>}
      {!collapsed && item.badge && <Badge n={badges[item.badge]} strong={item.badge === 'review'} />}
      {collapsed && item.badge === 'review' && badges.review > 0 && <span className="absolute top-1.5 right-2.5 h-2 w-2 rounded-full bg-accent" />}
        </>
      )}
    </NavLink>
  )

  function toggle() {
    setCollapsed((c) => {
      localStorage.setItem('rg-sidebar', c ? '0' : '1')
      return !c
    })
  }
  async function logout() {
    await api.post('/api/auth/logout').catch(() => {})
    navigator.serviceWorker?.controller?.postMessage('logout')
    setCsrf(null)
    qc.clear()
    qc.invalidateQueries({ queryKey: ['auth'] })
    location.href = '/'
  }

  return (
    <div className="min-h-dvh">
      {/* desktop sidebar */}
      <aside
        className={cn(
          'hidden md:flex fixed inset-y-0 left-0 z-40 flex-col border-r border-line bg-bg/80 glass transition-[width] duration-300 pt-safe',
          collapsed ? 'w-[68px]' : 'w-[232px]',
        )}
      >
        <div className={cn('flex items-center h-14 px-4', collapsed ? 'justify-center' : 'justify-between')}>
          {!collapsed && <span className="font-display font-semibold tracking-tight text-[15px]">Rudra Gallery</span>}
          <button onClick={toggle} className="text-muted hover:text-fg p-1.5 rounded-lg hover:bg-elev" aria-label="Toggle sidebar">
            {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
        </div>
        <nav className="flex-1 overflow-y-auto no-scrollbar px-2.5 py-1">
          {GROUPS.map((g, i) => (
            <div key={i} className={cn(i > 0 && 'mt-4')}>
              {g.title && !collapsed && <div className="px-2.5 mb-1 text-[11px] font-semibold uppercase tracking-wider text-faint">{g.title}</div>}
              {g.title && collapsed && <div className="mx-3 mb-2 border-t border-line" />}
              <div className="space-y-0.5">{g.items.map(navItem)}</div>
            </div>
          ))}
        </nav>
        {collapsed ? <StatusCard compact /> : <StatusCard />}
        <div className="px-2.5 pb-2.5 pt-1 space-y-0.5">
          {FOOTER.map(navItem)}
          <button onClick={logout} className={cn('w-full flex items-center gap-3 h-9 rounded-[10px] text-muted hover:text-fg hover:bg-elev text-[14px]', collapsed ? 'justify-center' : 'px-2.5')} title={collapsed ? 'Lock' : undefined}>
            <LogOut size={18} strokeWidth={1.8} />
            {!collapsed && 'Lock'}
          </button>
        </div>
      </aside>

      <main className={cn('pb-[calc(64px+env(safe-area-inset-bottom))] md:pb-0 transition-[padding] duration-300', collapsed ? 'md:pl-[68px]' : 'md:pl-[232px]')}>
        <div key={loc.pathname} className="page-in">{children}</div>
      </main>

      {/* mobile bottom bar */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-40 glass border-t border-line pb-safe">
        <div className="absolute top-0 inset-x-0"><StatusCard compact /></div>
        <div className="grid grid-cols-5 h-[54px] px-1">
          {[...BOTTOM, null].map((item) => {
            const isMore = item === null
            const active = isMore ? inMore : item.end ? loc.pathname === item.to : loc.pathname.startsWith(item.to)
            const Icon = isMore ? Menu : item.icon
            const body = (
              <>
                <span className="relative grid place-items-center h-7 w-14">
                  {active && <motion.span layoutId="tab-pill" className="absolute inset-0 rounded-full bg-sel" transition={{ type: 'spring', stiffness: 520, damping: 38 }} />}
                  <motion.span key={active ? 'on' : 'off'} className="relative grid" initial={active ? { scale: 0.7, y: 2 } : false} animate={{ scale: 1, y: 0 }} transition={{ type: 'spring', stiffness: 700, damping: 17 }}><Icon size={21} strokeWidth={active ? 2.2 : 1.8} /></motion.span>
                  {isMore && badges.review > 0 && <span className="absolute top-0 right-3 h-2 w-2 rounded-full bg-accent ring-2 ring-bg" />}
                </span>
                <span className={cn('text-[10.5px] leading-none', active ? 'font-semibold' : 'font-medium')}>{isMore ? 'More' : item.label}</span>
              </>
            )
            const cls = cn('flex flex-col items-center justify-center gap-1 transition-colors active:opacity-70', active ? 'text-accent' : 'text-muted')
            if (isMore) return <button key="more" onClick={() => { tick(); setMore(true) }} className={cls} aria-label="More">{body}</button>
            return (
              <NavLink
                key={item.to}
                to={item.to}
                className={cls}
                onClick={(e) => {
                  tick()
                  // native-app habit: tapping the tab you are on scrolls back to the top
                  if (loc.pathname === item.to) {
                    e.preventDefault()
                    window.scrollTo({ top: 0, behavior: 'smooth' })
                  }
                }}
              >
                {body}
              </NavLink>
            )
          })}
        </div>
      </nav>
      <Dialog open={more} onOpenChange={setMore} title="More">
        <StatusCard inSheet />
        <div className="mt-3 space-y-4" onClick={(e) => (e.target as HTMLElement).closest('a') && setMore(false)}>
          {[...GROUPS.map((g) => ({ title: g.title, items: g.items.filter((i) => !BOTTOM.some((b) => b.to === i.to)) })), { title: 'App', items: FOOTER }].map((g, i) => (
            <div key={i}>
              {g.title && <div className="px-1 mb-1 text-[12px] font-semibold uppercase tracking-wider text-faint">{g.title}</div>}
              <div className="rise rounded-2xl bg-elev border border-line divide-y divide-[var(--line)] overflow-hidden" style={{ animationDelay: `${60 + i * 50}ms` }}>
                {g.items.map((item) => (
                  <Link key={item.to} to={item.to} className="flex items-center gap-3 px-4 h-[52px] text-[16px] active:bg-sunken transition-colors">
                    <span className="h-8 w-8 rounded-[9px] bg-sel grid place-items-center"><item.icon size={17} strokeWidth={2} className="text-accent" /></span>
                    <span className="flex-1">{item.label}</span>
                    {item.badge && <Badge n={badges[item.badge]} strong={item.badge === 'review'} />}
                    <ChevronRight size={16} className="text-faint" />
                  </Link>
                ))}
              </div>
            </div>
          ))}
          <button onClick={logout} className="w-full flex items-center gap-3 px-4 h-12 text-[15px] rounded-2xl bg-elev border border-line text-danger">
            <LogOut size={19} strokeWidth={1.8} />Lock
          </button>
        </div>
      </Dialog>
    </div>
  )
}
