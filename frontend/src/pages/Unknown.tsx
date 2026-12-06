import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, UserRoundSearch } from 'lucide-react'
import { useState } from 'react'
import FaceGrid from '../components/FaceGrid'
import PersonPicker from '../components/PersonPicker'
import { Button, Empty, PageHeader, Skeleton } from '../components/ui'
import { api, faceUrl } from '../lib/api'
import { plural } from '../lib/utils'

interface Unknown {
  clusters: { cluster_id: number; n: number; cover: number; q: number }[]
  singles: { id: number; image_id: number; quality: number }[]
  total_unknown: number
  low_quality: number
}

export default function UnknownPage() {
  const q = useQuery({ queryKey: ['unknown'], queryFn: () => api.get<Unknown>('/api/faces/unknown?limit=300') })
  const [cluster, setCluster] = useState<number | null>(null)
  const [singleSel, setSingleSel] = useState<Set<number>>(new Set())
  const [picker, setPicker] = useState(false)

  if (cluster != null) return <ClusterView cid={cluster} onBack={() => setCluster(null)} />
  const d = q.data
  return (
    <div className="pb-24">
      <PageHeader
        title="Unrecognized Faces"
        subtitle={d ? `${d.total_unknown.toLocaleString()} unnamed faces · ${plural(d.clusters.length, 'group')} · ${d.low_quality.toLocaleString()} low-quality hidden` : undefined}
      />
      <div className="px-4 md:px-8">
        <p className="text-[14px] text-muted mb-6 max-w-2xl">
          Similar faces are grouped conservatively — a group may still mix people, so check before naming. Naming faces confirms them and makes them references for finding that person elsewhere.
        </p>
        {q.isLoading && <Skeleton className="h-40 w-full" />}
        {d && d.total_unknown === 0 && <Empty icon={<UserRoundSearch size={44} />} title="All caught up">Every detected face has a name, or indexing hasn’t found faces yet.</Empty>}
        {d && d.clusters.length > 0 && (
          <>
            <h2 className="font-semibold text-[17px] mb-3">Groups</h2>
            <div className="stagger grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-8 gap-x-4 gap-y-5 mb-10">
              {d.clusters.map((c) => (
                <button key={c.cluster_id} onClick={() => setCluster(c.cluster_id)} className="flex flex-col items-center">
                  <img src={faceUrl(c.cover)} className="aspect-square w-full rounded-full object-cover bg-elev hover:scale-105 transition" alt="" loading="lazy" />
                  <span className="text-[13px] text-muted mt-1.5">{plural(c.n, 'face')}</span>
                </button>
              ))}
            </div>
          </>
        )}
        {d && d.singles.length > 0 && (
          <>
            <div className="flex items-center justify-between mb-3">
              <h2 className="font-semibold text-[17px]">Ungrouped</h2>
              <Button size="sm" variant="primary" disabled={!singleSel.size} onClick={() => setPicker(true)}>Name {singleSel.size || ''}</Button>
            </div>
            <FaceGrid
              size="sm"
              faces={d.singles}
              selected={singleSel}
              onToggle={(id) => setSingleSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })}
            />
          </>
        )}
      </div>
      <PersonPicker open={picker} onOpenChange={setPicker} faceIds={[...singleSel]} onDone={() => setSingleSel(new Set())} />
    </div>
  )
}

function ClusterView({ cid, onBack }: { cid: number; onBack: () => void }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['cluster', cid], queryFn: () => api.get<{ faces: { id: number; image_id: number; quality: number }[] }>(`/api/clusters/${cid}/faces`) })
  const faces = q.data?.faces ?? []
  const [excluded, setExcluded] = useState<Set<number>>(new Set())
  const [picker, setPicker] = useState(false)
  const chosen = faces.filter((f) => !excluded.has(f.id)).map((f) => f.id)
  return (
    <div className="pb-24 px-4 md:px-8 pt-[calc(env(safe-area-inset-top)+12px)] md:pt-6">
      <button onClick={onBack} className="flex items-center gap-1 text-accent text-[15px] mb-4"><ArrowLeft size={18} />Unrecognized</button>
      <div className="flex items-end justify-between gap-4 mb-2">
        <h1 className="font-display text-[28px] font-bold tracking-tight">{plural(faces.length, 'face')}</h1>
        <Button variant="primary" disabled={!chosen.length} onClick={() => setPicker(true)}>Name {chosen.length} faces</Button>
      </div>
      <p className="text-[14px] text-muted mb-5">Tap any face that is <b>not</b> the same person to exclude it before naming.</p>
      {q.isLoading ? <Skeleton className="h-40" /> : (
        <FaceGrid faces={faces.map((f) => ({ ...f, badge: excluded.has(f.id) ? 'excluded' : undefined }))} selected={new Set(chosen)} onToggle={(id) => setExcluded((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })} />
      )}
      <PersonPicker
        open={picker}
        onOpenChange={setPicker}
        faceIds={chosen}
        onDone={() => { qc.invalidateQueries(); onBack() }}
      />
    </div>
  )
}
