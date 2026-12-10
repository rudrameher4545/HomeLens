import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Crown } from 'lucide-react'
import { useState } from 'react'
import { Button, Empty, PageHeader, Skeleton } from '../components/ui'
import { useToast } from '../lib/toast'
import { api, thumbUrl, type ImageItem } from '../lib/api'
import { cn, fmtBytes, fmtDate } from '../lib/utils'

type Item = ImageItem & { path: string; sha256: string }
interface Group { items: Item[]; suggested_keep: number }

export default function DuplicatesPage() {
  const [kind, setKind] = useState<'exact' | 'similar'>('exact')
  const q = useQuery({ queryKey: ['dupes', kind], queryFn: () => api.get<{ groups: Group[] }>(`/api/duplicates?kind=${kind}&limit=300`) })
  const qc = useQueryClient()
  const toast = useToast()
  const [selection, setSelection] = useState<{ data: typeof q.data; keep: Record<number, number> }>({ data: q.data, keep: {} })
  if (selection.data !== q.data) setSelection({ data: q.data, keep: {} })

  function keepId(group: Group) {
    return selection.keep[group.suggested_keep] ?? group.suggested_keep
  }

  async function resolve(groups: Group[]) {
    const ids = groups.flatMap((group) => group.items.filter((it) => it.id !== keepId(group)).map((it) => it.id))
    if (!ids.length) return
    await api.post('/api/images/trash', { ids })
    toast(`Moved ${ids.length} to Trash (originals untouched)`)
    qc.invalidateQueries()
  }

  const groups = q.data?.groups ?? []
  return (
    <div className="pb-24">
      <PageHeader
        title="Duplicates"
        subtitle={kind === 'exact' ? 'Byte-identical files (SHA-256).' : 'Visually similar images (perceptual hash ≤ 4 bits apart).'}
        actions={groups.length > 0 && <Button size="sm" variant="primary" onClick={() => resolve(groups)}>Keep best · trash {groups.reduce((n, g) => n + g.items.length - 1, 0)}</Button>}
      />
      <div className="px-4 md:px-8">
        <div className="inline-flex rounded-full bg-elev border border-line p-1 mb-6">
          {(['exact', 'similar'] as const).map((k) => (
            <button key={k} onClick={() => setKind(k)} className={cn('h-8 px-4 rounded-full text-[14px] font-medium', kind === k ? 'bg-bg shadow-sm' : 'text-muted')}>{k === 'exact' ? 'Exact copies' : 'Similar'}</button>
          ))}
        </div>
        <p className="text-[13px] text-muted mb-6 max-w-2xl">“Trash” only hides copies inside the app — files on disk are never deleted automatically. The crown marks the copy that will be kept; tap another to change it.</p>
        {q.isLoading && <Skeleton className="h-40" />}
        {q.data && groups.length === 0 && <Empty icon={<Copy size={44} />} title="No duplicates found" />}
        <div className="stagger space-y-6">
          {groups.map((g) => (
            <div key={g.suggested_keep} className="rounded-2xl bg-elev border border-line p-3">
              <div className="flex gap-3 overflow-x-auto no-scrollbar">
                {g.items.map((it) => (
                  <button key={it.id} onClick={() => setSelection(({ data, keep }) => ({ data, keep: { ...keep, [g.suggested_keep]: it.id } }))} className={cn('shrink-0 w-44 text-left rounded-xl p-1.5 transition', keepId(g) === it.id ? 'bg-sel' : 'opacity-75 hover:opacity-100')}>
                    <div className="relative h-36 rounded-lg overflow-hidden bg-sunken">
                      <img src={thumbUrl(it.id, 's', it.v)} className="w-full h-full object-contain" alt="" loading="lazy" />
                      {keepId(g) === it.id && <span className="absolute top-1.5 left-1.5 bg-accent text-white rounded-full h-6 w-6 grid place-items-center"><Crown size={13} /></span>}
                    </div>
                    <div className="text-[12px] mt-1.5 font-medium truncate">{it.filename}</div>
                    <div className="text-[11px] text-muted">{it.w}×{it.h} · {fmtBytes(it.size)}</div>
                    <div className="text-[11px] text-muted">{fmtDate(it.taken_at, { dateStyle: 'medium' })}</div>
                    <div className="text-[10px] text-faint truncate" title={it.path}>{it.path}</div>
                  </button>
                ))}
              </div>
              <div className="flex justify-end mt-2"><Button size="sm" onClick={() => resolve([g])}>Keep selected · trash {g.items.length - 1}</Button></div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
