import { useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { Eye, EyeOff, Merge, ScanFace, UserRoundSearch, Users } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Button, Dialog, Empty, PageHeader, Skeleton } from '../components/ui'
import { useToast } from '../lib/toast'
import { api, faceUrl, type Person } from '../lib/api'
import { cn, plural } from '../lib/utils'

export default function PeoplePage() {
  const [showHidden, setShowHidden] = useState(false)
  const [merging, setMerging] = useState<number[] | null>(null)
  const [mergeTarget, setMergeTarget] = useState<number | null>(null)
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const q = useQuery({ queryKey: ['people', showHidden ? 1 : 0], queryFn: () => api.get<{ people: Person[] }>(`/api/people?include_hidden=${showHidden ? 1 : 0}`) })
  const unknown = useQuery({ queryKey: ['unknown-summary'], queryFn: () => api.get<{ total_unknown: number; clusters: unknown[] }>('/api/faces/unknown?limit=1') })
  const review = useQuery({ queryKey: ['review-count'], queryFn: () => api.get<{ faces: unknown[] }>('/api/faces/review?limit=999') })
  const people = q.data?.people ?? []

  async function doMerge() {
    if (!merging || mergeTarget == null) return
    const sources = merging.filter((x) => x !== mergeTarget)
    await api.post(`/api/people/${mergeTarget}/merge`, { source_ids: sources })
    toast(`Merged ${sources.length + 1} profiles`)
    setMerging(null)
    setMergeTarget(null)
    qc.invalidateQueries()
  }

  return (
    <div className="pb-10">
      <PageHeader
        title="People"
        subtitle={q.data ? plural(people.length, 'person', 'people') : undefined}
        actions={
          <>
            <Button size="sm" variant={merging ? 'primary' : 'secondary'} onClick={() => (merging ? setMerging(null) : setMerging([]))}>
              <Merge size={15} />{merging ? 'Cancel' : 'Merge'}
            </Button>
            <Button size="icon" variant="ghost" onClick={() => setShowHidden((v) => !v)} title={showHidden ? 'Hide hidden people' : 'Show hidden people'}>
              {showHidden ? <EyeOff size={18} /> : <Eye size={18} />}
            </Button>
          </>
        }
      />
      <div className="stagger px-4 md:px-8 grid grid-cols-1 sm:grid-cols-2 gap-3 mb-6">
        <Link to="/unknown" className="flex items-center gap-3 rounded-2xl bg-elev border border-line p-4 hover:bg-sunken transition">
          <span className="h-11 w-11 rounded-full bg-sel text-accent grid place-items-center"><UserRoundSearch size={20} /></span>
          <span className="flex-1">
            <span className="block font-medium">Unrecognized faces</span>
            <span className="text-sm text-muted">{unknown.data ? `${unknown.data.total_unknown.toLocaleString()} faces to name` : '…'}</span>
          </span>
        </Link>
        <Link to="/review" className="flex items-center gap-3 rounded-2xl bg-elev border border-line p-4 hover:bg-sunken transition">
          <span className="h-11 w-11 rounded-full bg-sel text-accent grid place-items-center"><ScanFace size={20} /></span>
          <span className="flex-1">
            <span className="block font-medium">Review suggested matches</span>
            <span className="text-sm text-muted">{review.data ? `${review.data.faces.length} waiting` : '…'}</span>
          </span>
        </Link>
      </div>
      {merging && (
        <div className="mx-4 md:mx-8 mb-4 rounded-2xl bg-sel px-4 py-3 text-[14px] flex items-center justify-between gap-3">
          <span>Select the profiles that are the same person ({merging.length} selected).</span>
          <Button size="sm" variant="primary" disabled={merging.length < 2} onClick={() => setMergeTarget(merging[0])}>Merge…</Button>
        </div>
      )}
      {q.isLoading ? (
        <div className="px-4 md:px-8 grid grid-cols-3 sm:grid-cols-4 md:grid-cols-5 xl:grid-cols-7 gap-6">
          {Array.from({ length: 10 }).map((_, i) => <div key={i} className="flex flex-col items-center gap-2"><Skeleton className="aspect-square w-full rounded-full" /><Skeleton className="h-4 w-16" /></div>)}
        </div>
      ) : people.length === 0 ? (
        <Empty icon={<Users size={44} />} title="No people yet">
          Open <Link to="/unknown" className="text-accent">Unrecognized faces</Link> and name a few faces. Each confirmed face becomes a reference for finding that person in other photos.
        </Empty>
      ) : (
        <div className="px-4 md:px-8 grid grid-cols-3 sm:grid-cols-4 md:grid-cols-5 xl:grid-cols-7 gap-x-4 gap-y-6">
          {people.map((p, i) => {
            const sel = merging?.includes(p.id)
            return (
              <motion.button
                key={p.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: Math.min(i * 0.02, 0.3) }}
                onClick={() => (merging ? setMerging(sel ? merging.filter((x) => x !== p.id) : [...merging, p.id]) : nav(`/people/${p.id}`))}
                className="flex flex-col items-center text-center group"
              >
                <div className={cn('relative w-full aspect-square rounded-full overflow-hidden bg-elev ring-offset-2 ring-offset-bg transition', sel && 'ring-4 ring-accent', p.hidden && 'opacity-50')}>
                  {p.cover && <img src={faceUrl(p.cover)} alt={p.name} loading="lazy" className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300" />}
                  {p.suggested > 0 && <span className="absolute top-[8%] right-[8%] h-3 w-3 rounded-full bg-accent ring-2 ring-bg" title="Has suggestions to review" />}
                </div>
                <div className="mt-2 font-medium text-[14px] truncate w-full">{p.name}</div>
                <div className="text-[12px] text-muted">{plural(p.photos, 'photo')}</div>
              </motion.button>
            )
          })}
        </div>
      )}
      <Dialog open={mergeTarget != null} onOpenChange={(o) => !o && setMergeTarget(null)} title="Keep which name?">
        <div className="space-y-1 mb-4">
          {people.filter((p) => merging?.includes(p.id)).map((p) => (
            <button key={p.id} onClick={() => setMergeTarget(p.id)} className={cn('w-full flex items-center gap-3 rounded-xl px-3 py-2', mergeTarget === p.id ? 'bg-sel' : 'hover:bg-elev')}>
              {p.cover && <img src={faceUrl(p.cover)} className="h-9 w-9 rounded-full object-cover" alt="" />}
              <span className="flex-1 text-left">{p.name}</span>
              <span className="text-muted text-sm">{p.photos}</span>
            </button>
          ))}
        </div>
        <p className="text-[13px] text-muted mb-4">All confirmed faces, references and “not this person” decisions are combined into the chosen profile.</p>
        <Button variant="primary" className="w-full" onClick={doMerge}>Merge profiles</Button>
      </Dialog>
    </div>
  )
}
