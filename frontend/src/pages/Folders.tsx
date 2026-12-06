import { useQuery } from '@tanstack/react-query'
import { ChevronRight, Folder as FolderIcon, HardDrive, WifiOff } from 'lucide-react'
import { useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import PhotoGrid from '../components/PhotoGrid'
import { Empty, PageHeader, Skeleton } from '../components/ui'
import { api, thumbUrl, type Folder } from '../lib/api'
import { fmtDate } from '../lib/utils'

interface Dirs { dir: string; count_here: number; children: { name: string; path: string; count: number; sample: number }[] }

export default function FoldersPage() {
  const [sp, setSp] = useSearchParams()
  const fid = sp.get('f') ? Number(sp.get('f')) : null
  const dir = sp.get('d') ?? ''
  const folders = useQuery({ queryKey: ['folders'], queryFn: () => api.get<{ folders: Folder[] }>('/api/folders') })
  const dirs = useQuery({ queryKey: ['dirs', fid, dir], queryFn: () => api.get<Dirs>(`/api/folders/${fid}/dirs?dir=${encodeURIComponent(dir)}`), enabled: fid != null })
  const params = useMemo(() => ({ folder_id: fid ?? undefined, dir }), [fid, dir])

  if (fid == null) {
    return (
      <div className="pb-10">
        <PageHeader title="Folders" subtitle="Browse your library exactly as it is organised on disk." />
        <div className="stagger px-4 md:px-8 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {folders.isLoading && <Skeleton className="h-20" />}
          {folders.data?.folders.map((f) => (
            <button key={f.id} onClick={() => setSp({ f: String(f.id) })} className="lift flex items-center gap-3 rounded-2xl bg-elev border border-line p-4 text-left hover:bg-sunken transition">
              <span className="h-11 w-11 rounded-xl bg-sel text-accent grid place-items-center">{f.path.startsWith('/Volumes/') ? <HardDrive size={20} /> : <FolderIcon size={20} />}</span>
              <span className="flex-1 min-w-0">
                <span className="block font-medium truncate">{f.label}</span>
                <span className="block text-[13px] text-muted truncate">{f.image_count.toLocaleString()} photos · {f.status === 'online' ? `scanned ${fmtDate(f.last_scan_at, { dateStyle: 'short', timeStyle: 'short' })}` : f.status}</span>
              </span>
              {!f.available && <WifiOff size={16} className="text-warn" />}
            </button>
          ))}
        </div>
        {folders.data?.folders.length === 0 && <Empty icon={<FolderIcon size={44} />} title="No folders">Add library folders in <Link className="text-accent" to="/settings">Settings</Link>.</Empty>}
      </div>
    )
  }

  const folder = folders.data?.folders.find((f) => f.id === fid)
  const crumbs = dir ? dir.split('/') : []
  return (
    <PhotoGrid
      key={`${fid}:${dir}`}
      params={params}
      header={
        <div className="px-4 md:px-8 pt-[calc(env(safe-area-inset-top)+16px)] md:pt-6 pb-3">
          <div className="flex items-center flex-wrap gap-1 text-[15px] mb-3">
            <button className="text-accent" onClick={() => setSp({})}>Folders</button>
            <ChevronRight size={15} className="text-faint" />
            <button className="text-accent" onClick={() => setSp({ f: String(fid) })}>{folder?.label ?? '…'}</button>
            {crumbs.map((c, i) => (
              <span key={i} className="flex items-center gap-1">
                <ChevronRight size={15} className="text-faint" />
                <button className={i === crumbs.length - 1 ? 'font-semibold' : 'text-accent'} onClick={() => setSp({ f: String(fid), d: crumbs.slice(0, i + 1).join('/') })}>{c}</button>
              </span>
            ))}
          </div>
          {folder && !folder.available && <div className="mb-3 rounded-xl bg-elev border border-line px-3 py-2 text-[14px] text-warn flex items-center gap-2"><WifiOff size={16} />Drive not connected — showing cached previews. Records are kept until it reconnects.</div>}
          {dirs.data && dirs.data.children.length > 0 && (
            <div className="flex gap-3 overflow-x-auto no-scrollbar pb-2 -mx-1 px-1">
              {dirs.data.children.map((c) => (
                <button key={c.path} onClick={() => setSp({ f: String(fid), d: c.path })} className="shrink-0 w-32 text-left">
                  <div className="h-24 w-32 rounded-xl overflow-hidden bg-elev relative">
                    <img src={thumbUrl(c.sample, 's')} className="w-full h-full object-cover" alt="" loading="lazy" />
                    <span className="absolute inset-0 bg-gradient-to-t from-black/50 to-transparent" />
                    <FolderIcon size={16} className="absolute left-2 bottom-2 text-white" />
                  </div>
                  <div className="text-[13px] font-medium mt-1 truncate">{c.name}</div>
                  <div className="text-[12px] text-muted">{c.count.toLocaleString()}</div>
                </button>
              ))}
            </div>
          )}
        </div>
      }
      empty={<Empty icon={<FolderIcon size={40} />} title="No photos directly in this folder">Open a sub-folder above.</Empty>}
    />
  )
}
