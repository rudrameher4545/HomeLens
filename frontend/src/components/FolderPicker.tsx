import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Folder, FolderPlus, HardDrive, Home, Image as ImageIcon, Keyboard, Loader2 } from 'lucide-react'
import { useState } from 'react'
import { api, ApiError, qs } from '../lib/api'
import { cn } from '../lib/utils'
import { Button, Dialog, Input } from './ui'
import { useToast } from '../lib/toast'

interface Place { name: string; path: string; kind: 'home' | 'folder' | 'drive' }
interface Listing {
  path: string; name: string; parent: string | null; dirs: string[]; more_dirs: number
  images_here: number; count_truncated: boolean; blocker: string | null
}

const join = (a: string, b: string) => (a.endsWith('/') ? a + b : `${a}/${b}`)

/** Browse this Mac's folders and drives and add one to the library. Only works on the Mac itself. */
export default function FolderPicker({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [path, setPath] = useState<string | null>(null)
  const [typing, setTyping] = useState(false)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)

  const places = useQuery({ queryKey: ['fs-places'], queryFn: () => api.get<{ places: Place[] }>('/api/fs/places'), enabled: open })
  const start = path ?? places.data?.places.find((p) => p.kind === 'drive')?.path ?? places.data?.places.find((p) => p.name === 'Pictures')?.path ?? null
  const list = useQuery({
    queryKey: ['fs-browse', start],
    queryFn: () => api.get<Listing>(`/api/fs/browse${qs({ path: start! })}`),
    enabled: open && !!start,
    retry: false,
  })
  const cur = list.data

  async function add(p: string) {
    setBusy(true)
    try {
      await api.post('/api/folders', { path: p })
      toast('Folder added — scanning started')
      qc.invalidateQueries()
      onOpenChange(false)
      setPath(null)
      setTyping(false)
      setTyped('')
    } catch (e) {
      toast(e instanceof ApiError ? e.message : 'Could not add folder', 'err')
    } finally {
      setBusy(false)
    }
  }

  const crumbs = cur ? crumbsFor(cur.path, places.data?.places ?? []) : []

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Add a photo folder" wide>
      <div className="flex flex-col sm:flex-row gap-4 min-h-[420px]">
        {/* places */}
        <div className="sm:w-44 shrink-0 flex sm:flex-col gap-1 overflow-x-auto no-scrollbar -mx-1 px-1 sm:mx-0 sm:px-0">
          {places.data?.places.map((p) => {
            const Icon = p.kind === 'drive' ? HardDrive : p.kind === 'home' ? Home : Folder
            const active = cur?.path === p.path || (!!cur && p.kind !== 'home' && cur.path.startsWith(p.path + '/'))
            return (
              <button
                key={p.path}
                onClick={() => { setPath(p.path); setTyping(false) }}
                className={cn(
                  'flex items-center gap-2 h-9 px-2.5 rounded-[10px] text-[14px] whitespace-nowrap shrink-0 text-left',
                  active ? 'bg-sel text-accent font-medium' : 'hover:bg-elev text-fg/85',
                )}
              >
                <Icon size={16} className="shrink-0" />
                <span className="truncate">{p.name}</span>
              </button>
            )
          })}
          <button
            onClick={() => setTyping(true)}
            className={cn('flex items-center gap-2 h-9 px-2.5 rounded-[10px] text-[14px] whitespace-nowrap shrink-0 sm:mt-auto', typing ? 'bg-sel text-accent font-medium' : 'hover:bg-elev text-muted')}
          >
            <Keyboard size={16} />Type a path
          </button>
        </div>

        {/* browser */}
        <div className="flex-1 min-w-0 flex flex-col rounded-2xl border border-line bg-elev overflow-hidden">
          {typing ? (
            <div className="p-4 space-y-3">
              <p className="text-[14px] text-muted">Paste the full path of a folder on your host device or a connected drive.</p>
              <Input autoFocus placeholder="/Volumes/My Drive/Photos" value={typed} onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && typed.trim() && add(typed.trim())} />
              <Button variant="primary" disabled={!typed.trim() || busy} onClick={() => add(typed.trim())}><FolderPlus size={16} />Add folder</Button>
            </div>
          ) : (
            <>
              <div className="flex items-center gap-1 px-2 h-11 border-b border-line">
                <Button size="icon" variant="ghost" className="h-8 w-8 shrink-0" disabled={!cur?.parent} onClick={() => cur?.parent && setPath(cur.parent)} aria-label="Up one folder">
                  <ChevronLeft size={18} />
                </Button>
                <div className="flex items-center gap-0.5 min-w-0 overflow-x-auto no-scrollbar text-[13px]">
                  {crumbs.map((c, i) => (
                    <span key={c.path} className="flex items-center gap-0.5 shrink-0">
                      {i > 0 && <ChevronRight size={13} className="text-faint" />}
                      <button onClick={() => setPath(c.path)} className={cn('px-1.5 py-1 rounded-md hover:bg-bg', i === crumbs.length - 1 ? 'font-semibold' : 'text-muted')}>{c.name}</button>
                    </span>
                  ))}
                </div>
              </div>
              <div className="flex-1 overflow-y-auto max-h-[46vh] sm:max-h-[340px]">
                {list.isLoading || places.isLoading ? (
                  <div className="grid place-items-center h-40 text-muted"><Loader2 className="animate-spin" size={20} /></div>
                ) : list.isError ? (
                  <div className="p-4 text-[14px] text-warn">{(list.error as Error).message}</div>
                ) : cur && cur.dirs.length === 0 ? (
                  <div className="p-4 text-[14px] text-muted">No sub-folders here.</div>
                ) : (
                  cur?.dirs.map((d) => (
                    <button key={d} onClick={() => setPath(join(cur.path, d))} className="w-full flex items-center gap-3 px-4 h-11 text-left text-[14px] hover:bg-bg border-b border-line/60 last:border-0">
                      <Folder size={17} className="text-accent shrink-0" fill="currentColor" fillOpacity={0.18} />
                      <span className="flex-1 truncate">{d}</span>
                      <ChevronRight size={15} className="text-faint" />
                    </button>
                  ))
                )}
                {!!cur?.more_dirs && <div className="px-4 py-2 text-[12px] text-muted">+{cur.more_dirs} more folders not shown</div>}
              </div>
              {cur && (
                <div className="border-t border-line p-3 flex flex-col sm:flex-row sm:items-center gap-2">
                  <div className="flex-1 min-w-0 text-[13px]">
                    <div className="font-medium truncate">{cur.name}</div>
                    <div className={cn('flex items-center gap-1', cur.blocker ? 'text-warn' : 'text-muted')}>
                      {cur.blocker ? (
                        <span className="truncate">Can’t add: {cur.blocker}</span>
                      ) : (
                        <>
                          <ImageIcon size={12} />
                          {cur.images_here > 0
                            ? `${cur.images_here.toLocaleString()}${cur.count_truncated ? '+' : ''} photos here${cur.dirs.length ? ', plus everything in sub-folders' : ''}`
                            : 'Photos in all sub-folders are included'}
                        </>
                      )}
                    </div>
                  </div>
                  <Button variant="primary" disabled={!!cur.blocker || busy} onClick={() => add(cur.path)} className="shrink-0">
                    {busy ? <Loader2 size={16} className="animate-spin" /> : <FolderPlus size={16} />}
                    Add “{cur.name.length > 22 ? cur.name.slice(0, 21) + '…' : cur.name}”
                  </Button>
                </div>
              )}
            </>
          )}
        </div>
      </div>
      <p className="text-[12px] text-muted mt-3">Originals are only read, never changed or moved. External drives can be unplugged at any time.</p>
    </Dialog>
  )
}

/** Breadcrumbs that start at the matching place (drive, home…) instead of the filesystem root. */
function crumbsFor(path: string, places: Place[]) {
  const base = places
    .filter((p) => path === p.path || path.startsWith(p.path + '/'))
    .sort((a, b) => b.path.length - a.path.length)
    .find((p) => p.kind !== 'folder') ?? null
  const startPath = base?.path ?? ''
  const out: { name: string; path: string }[] = base ? [{ name: base.name, path: base.path }] : [{ name: '/', path: '/' }]
  const rest = path.slice(startPath.length).split('/').filter(Boolean)
  let acc = startPath
  for (const seg of rest) {
    acc = acc ? `${acc}/${seg}` : `/${seg}`
    out.push({ name: seg, path: acc })
  }
  return out
}
