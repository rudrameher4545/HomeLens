import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Album, Copy, Folder, Heart, Images, LayoutDashboard, LogOut, PanelLeftClose, PanelLeftOpen, ScanFace, Search,
  Settings, Sparkles, Trash2, UserRoundSearch, Users,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { api, setCsrf } from '../lib/api'
import { cn } from '../lib/utils'

const SIDEBAR = [
  { to: '/overview', label: 'Overview', icon: LayoutDashboard },
  { to: '/', label: 'All Photos', icon: Images, end: true },
  { to: '/people', label: 'People', icon: Users },
  { to: '/albums', label: 'Albums', icon: Album },
  { to: '/folders', label: 'Folders', icon: Folder },
  { to: '/favorites', label: 'Favorites', icon: Heart },
  { to: '/recent', label: 'Recently Added', icon: Sparkles },
  { to: '/duplicates', label: 'Duplicates', icon: Copy },
  { to: '/unknown', label: 'Unrecognized Faces', icon: UserRoundSearch },
  { to: '/review', label: 'Review Matches', icon: ScanFace },
  { to: '/trash', label: 'Trash', icon: Trash2 },
  { to: '/search', label: 'Search', icon: Search },
  { to: '/settings', label: 'Settings', icon: Settings },
]

const BOTTOM = [
  { to: '/', label: 'Photos', icon: Images, end: true },
  { to: '/people', label: 'People', icon: Users },
  { to: '/search', label: 'Search', icon: Search },
  { to: '/albums', label: 'Albums', icon: Album },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export default function Layout({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('rg-sidebar') === '1')
  const qc = useQueryClient()
  const loc = useLocation()
  const review = useQuery({
    queryKey: ['review-count'],
    queryFn: () => api.get<{ faces: unknown[] }>('/api/faces/review?limit=999'),
    refetchInterval: 30_000,
  })
  const pending = review.data?.faces.length ?? 0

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
        <nav className="flex-1 overflow-y-auto no-scrollbar px-2.5 py-1 space-y-0.5">
          {SIDEBAR.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              title={collapsed ? item.label : undefined}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-[10px] h-9 text-[14px] transition-colors',
                  collapsed ? 'justify-center' : 'px-2.5',
                  isActive ? 'bg-sel text-accent font-medium' : 'text-fg/85 hover:bg-elev',
                )
              }
            >
              <item.icon size={18} strokeWidth={1.8} />
              {!collapsed && <span className="flex-1 truncate">{item.label}</span>}
              {!collapsed && item.to === '/review' && pending > 0 && (
                <span className="text-[11px] bg-accent text-accent-fg rounded-full px-1.5 min-w-5 text-center">{pending > 99 ? '99+' : pending}</span>
              )}
            </NavLink>
          ))}
        </nav>
        <button onClick={logout} className={cn('m-2.5 flex items-center gap-3 h-9 rounded-[10px] text-muted hover:text-fg hover:bg-elev text-[14px]', collapsed ? 'justify-center' : 'px-2.5')}>
          <LogOut size={18} strokeWidth={1.8} />
          {!collapsed && 'Lock'}
        </button>
      </aside>

      <main className={cn('pb-[calc(64px+env(safe-area-inset-bottom))] md:pb-0 transition-[padding] duration-300', collapsed ? 'md:pl-[68px]' : 'md:pl-[232px]')}>
        {children}
      </main>

      {/* mobile bottom bar */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-40 glass border-t border-line pb-safe">
        <div className="grid grid-cols-5 h-[56px]">
          {BOTTOM.map((item) => {
            const active = item.end ? loc.pathname === item.to : loc.pathname.startsWith(item.to)
            return (
              <NavLink key={item.to} to={item.to} className={cn('flex flex-col items-center justify-center gap-0.5 text-[10.5px] font-medium', active ? 'text-accent' : 'text-muted')}>
                <item.icon size={23} strokeWidth={active ? 2.1 : 1.7} />
                {item.label}
              </NavLink>
            )
          })}
        </div>
      </nav>
    </div>
  )
}
