import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, ScanFace, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import FaceGrid from '../components/FaceGrid'
import { Button, Empty, PageHeader, Skeleton } from '../components/ui'
import { useToast } from '../lib/toast'
import { api, faceUrl } from '../lib/api'

interface Sugg { id: number; image_id: number; quality: number; person_id: number; score: number; margin: number; person_name: string }

export default function ReviewPage() {
  const qc = useQueryClient()
  const toast = useToast()
  const q = useQuery({ queryKey: ['review'], queryFn: () => api.get<{ faces: Sugg[] }>('/api/faces/review?limit=1500') })
  const groups = useMemo(() => {
    const m = new Map<number, { name: string; faces: Sugg[] }>()
    for (const f of q.data?.faces ?? []) {
      if (!m.has(f.person_id)) m.set(f.person_id, { name: f.person_name, faces: [] })
      m.get(f.person_id)!.faces.push(f)
    }
    return [...m.entries()]
  }, [q.data])
  const [sel, setSel] = useState<Record<number, Set<number>>>({})

  async function act(pid: number, kind: 'confirm' | 'reject', ids: number[]) {
    await api.post(`/api/faces/${kind}`, { face_ids: ids, person_id: pid })
    toast(kind === 'confirm' ? `Confirmed ${ids.length}` : `Rejected ${ids.length}`)
    setSel((s) => ({ ...s, [pid]: new Set() }))
    qc.invalidateQueries()
  }

  return (
    <div className="pb-24">
      <PageHeader title="Review Matches" subtitle="Suggestions are never applied until you confirm them." />
      <div className="px-4 md:px-8 space-y-10">
        {q.isLoading && <Skeleton className="h-40" />}
        {q.data && groups.length === 0 && <Empty icon={<ScanFace size={44} />} title="Nothing to review">Name some faces in Unrecognized Faces; similar faces will be suggested here.</Empty>}
        {groups.map(([pid, g]) => {
          const s = sel[pid] ?? new Set<number>()
          const ids = s.size ? [...s] : g.faces.map((f) => f.id)
          return (
            <section key={pid}>
              <div className="flex flex-wrap items-center gap-3 mb-3">
                <Link to={`/people/${pid}`} className="flex items-center gap-2 mr-auto">
                  <img src={faceUrl(g.faces[0].id)} className="h-8 w-8 rounded-full object-cover" alt="" />
                  <span className="font-semibold text-[17px]">Is this {g.name}?</span>
                  <span className="text-muted text-sm">{g.faces.length}</span>
                </Link>
                <Button size="sm" variant="primary" onClick={() => act(pid, 'confirm', ids)}><Check size={15} />{s.size ? `Confirm ${s.size}` : 'Confirm all'}</Button>
                <Button size="sm" onClick={() => act(pid, 'reject', ids)}><X size={15} />{s.size ? `Reject ${s.size}` : 'Reject all'}</Button>
              </div>
              <FaceGrid
                size="sm"
                faces={g.faces}
                selected={s}
                onToggle={(id) => setSel((all) => { const n = new Set(all[pid] ?? []); if (n.has(id)) n.delete(id); else n.add(id); return { ...all, [pid]: n } })}
              />
            </section>
          )
        })}
      </div>
    </div>
  )
}
