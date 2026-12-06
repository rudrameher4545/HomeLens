import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Album as AlbumIcon, ChevronRight, Copy, Folder, Heart, LayoutDashboard, Plus, ScanFace, Sparkles, Trash2, UserRoundSearch } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Button, Dialog, Empty, Input, PageHeader, Skeleton } from '../components/ui'
import { api, thumbUrl, type Album } from '../lib/api'
import { plural } from '../lib/utils'

const LIBRARY = [
  { to: '/favorites', label: 'Favorites', icon: Heart },
  { to: '/recent', label: 'Recently Added', icon: Sparkles },
  { to: '/folders', label: 'Folders', icon: Folder },
  { to: '/unknown', label: 'Unrecognized Faces', icon: UserRoundSearch },
  { to: '/review', label: 'Review Matches', icon: ScanFace },
  { to: '/duplicates', label: 'Duplicates', icon: Copy },
  { to: '/trash', label: 'Trash', icon: Trash2 },
  { to: '/overview', label: 'AI Processing', icon: LayoutDashboard },
]

export default function AlbumsPage() {
  const q = useQuery({ queryKey: ['albums'], queryFn: () => api.get<{ albums: Album[] }>('/api/albums') })
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const qc = useQueryClient()
  const nav = useNavigate()
  async function create() {
    const r = await api.post<{ id: number }>('/api/albums', { name: name.trim() })
    qc.invalidateQueries({ queryKey: ['albums'] })
    setOpen(false)
    setName('')
    nav(`/albums/${r.id}`)
  }
  return (
    <div className="pb-10">
      <PageHeader title="Albums" actions={<Button size="sm" variant="primary" onClick={() => setOpen(true)}><Plus size={16} />New album</Button>} />
      <div className="px-4 md:px-8">
        {q.isLoading ? (
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-4">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="aspect-square rounded-2xl" />)}</div>
        ) : q.data?.albums.length === 0 ? (
          <Empty icon={<AlbumIcon size={44} />} title="No albums yet">Create an album, or select photos and choose “Album”.</Empty>
        ) : (
          <div className="stagger grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-x-4 gap-y-6">
            {q.data?.albums.map((a) => (
              <Link key={a.id} to={`/albums/${a.id}`} className="group">
                <div className="aspect-square rounded-2xl overflow-hidden bg-elev">
                  {a.cover ? <img src={thumbUrl(a.cover, 'm')} className="w-full h-full object-cover group-hover:scale-[1.03] transition-transform duration-300" alt="" loading="lazy" /> : <div className="w-full h-full grid place-items-center text-faint"><AlbumIcon size={36} /></div>}
                </div>
                <div className="mt-2 font-medium text-[15px] truncate">{a.name}</div>
                <div className="text-[13px] text-muted">{plural(a.n, 'item')}</div>
              </Link>
            ))}
          </div>
        )}
        <h2 className="font-display font-bold text-[22px] tracking-tight mt-10 mb-3 md:hidden">Library</h2>
        <div className="md:hidden rounded-2xl bg-elev border border-line divide-y divide-[var(--line)]">
          {LIBRARY.map((l) => (
            <Link key={l.to} to={l.to} className="flex items-center gap-3 px-4 h-12">
              <l.icon size={19} className="text-accent" />
              <span className="flex-1 text-[15px]">{l.label}</span>
              <ChevronRight size={17} className="text-faint" />
            </Link>
          ))}
        </div>
      </div>
      <Dialog open={open} onOpenChange={setOpen} title="New album">
        <Input autoFocus placeholder="Album name" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && name.trim() && create()} />
        <Button variant="primary" className="w-full mt-4" disabled={!name.trim()} onClick={create}>Create</Button>
      </Dialog>
    </div>
  )
}
