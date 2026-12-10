import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence } from 'framer-motion'
import { ArrowLeft, Check, EyeOff, Image as ImageIcon, MoreHorizontal, Pencil, Pin, Trash2, UserMinus, Users, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import FaceGrid, { type FaceCell } from '../components/FaceGrid'
import PersonPicker from '../components/PersonPicker'
import PhotoGrid from '../components/PhotoGrid'
import Viewer from '../components/Viewer'
import { Button, Dialog, Empty, Input, Skeleton } from '../components/ui'
import { useToast } from '../lib/toast'
import { api, faceUrl, type ImageItem } from '../lib/api'
import { cn, fmtDate, plural } from '../lib/utils'

interface PersonDetail {
  id: number
  name: string
  notes: string
  hidden: number
  cover: number | null
  photos: number
  first: number | null
  last: number | null
  tags: string[]
  stats: { confirmed: number; auto: number; suggested: number; rejected: number }
  references: { id: number; quality: number; pinned: number; image_id: number }[]
  reference_candidates: { id: number; quality: number; image_id: number }[]
  related: { id: number; name: string; shared: number; cover: number | null }[]
}

type Tab = 'photos' | 'suggested' | 'faces' | 'references' | 'about'

export default function PersonPage() {
  const { id } = useParams()
  const pid = Number(id)
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const [tab, setTab] = useState<Tab>('photos')
  const [editName, setEditName] = useState(false)
  const [name, setName] = useState('')
  const [menu, setMenu] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const q = useQuery({ queryKey: ['person', pid], queryFn: () => api.get<PersonDetail>(`/api/people/${pid}`) })
  const p = q.data
  const params = useMemo(() => ({ people: [pid] }), [pid])

  const refresh = () => qc.invalidateQueries()

  async function save(patch: Record<string, unknown>, msg?: string) {
    await api.patch(`/api/people/${pid}`, patch)
    if (msg) toast(msg)
    refresh()
  }

  if (q.isLoading) return <div className="p-8"><Skeleton className="h-24 w-24 rounded-full" /></div>
  if (!p) return <Empty icon={<Users size={44} />} title="Person not found" />

  const header = (
    <div className="px-4 md:px-8 pt-[calc(env(safe-area-inset-top)+12px)] md:pt-6 pb-2">
      <button onClick={() => nav('/people')} className="flex items-center gap-1 text-accent text-[15px] mb-4"><ArrowLeft size={18} />People</button>
      <div className="flex items-center gap-5">
        <div className="h-24 w-24 md:h-28 md:w-28 rounded-full overflow-hidden bg-elev shrink-0">
          {p.cover && <img src={faceUrl(p.cover)} className="w-full h-full object-cover" alt={p.name} />}
        </div>
        <div className="min-w-0 flex-1">
          {editName ? (
            <form
              className="flex gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                if (name.trim()) save({ name: name.trim() }, 'Renamed')
                setEditName(false)
              }}
            >
              <Input autoFocus value={name} onChange={(e) => setName(e.target.value)} className="text-xl font-bold" />
              <Button variant="primary">Save</Button>
            </form>
          ) : (
            <button onClick={() => { setName(p.name); setEditName(true) }} className="group flex items-center gap-2 max-w-full">
              <h1 className="font-display text-[28px] md:text-[34px] font-bold tracking-tight truncate">{p.name}</h1>
              <Pencil size={16} className="text-muted opacity-0 group-hover:opacity-100 shrink-0" />
            </button>
          )}
          <div className="text-muted text-[15px]">
            {plural(p.photos, 'photo')}
            {p.first && ` · ${fmtDate(p.first, { year: 'numeric', month: 'short' })} – ${fmtDate(p.last, { year: 'numeric', month: 'short' })}`}
            {p.hidden ? ' · Hidden' : ''}
          </div>
        </div>
        <div className="relative">
          <Button size="icon" variant="ghost" onClick={() => setMenu((m) => !m)} aria-label="More"><MoreHorizontal size={20} /></Button>
          {menu && (
            <div className="absolute right-0 top-11 z-40 w-56 rounded-2xl bg-bg border border-line shadow-xl p-1.5" onMouseLeave={() => setMenu(false)}>
              <MenuItem icon={<EyeOff size={16} />} onClick={() => { save({ hidden: !p.hidden }, p.hidden ? 'Unhidden' : 'Hidden from People'); setMenu(false) }}>{p.hidden ? 'Unhide' : 'Hide person'}</MenuItem>
              <MenuItem icon={<Trash2 size={16} />} danger onClick={() => { setConfirmDelete(true); setMenu(false) }}>Delete profile…</MenuItem>
            </div>
          )}
        </div>
      </div>
      <div className="grid grid-cols-4 gap-2 mt-5 max-w-xl">
        <Stat n={p.stats.confirmed} label="Confirmed" />
        <Stat n={p.stats.auto} label="Auto-matched" />
        <Stat n={p.stats.suggested} label="Suggested" accent={p.stats.suggested > 0} />
        <Stat n={p.stats.rejected} label="Rejected" />
      </div>
      <div className="flex gap-1 mt-5 overflow-x-auto no-scrollbar -mx-1 px-1">
        {(['photos', 'suggested', 'faces', 'references', 'about'] as Tab[]).map((t) => (
          <button key={t} onClick={() => setTab(t)} className={cn('h-9 px-4 rounded-full text-[14px] font-medium whitespace-nowrap capitalize', tab === t ? 'bg-fg text-bg' : 'bg-elev text-fg')}>
            {t === 'faces' ? 'Confirmed faces' : t === 'suggested' ? `Suggested${p.stats.suggested ? ` (${p.stats.suggested})` : ''}` : t}
          </button>
        ))}
      </div>
    </div>
  )

  return (
    <div className="pb-10">
      {tab === 'photos' ? (
        <PhotoGrid key={pid} params={params} header={header} empty={<Empty icon={<ImageIcon size={40} />} title="No confirmed photos yet">Confirm suggested matches to build this timeline.</Empty>} />
      ) : (
        <>
          {header}
          <div className="px-4 md:px-8 mt-4">
            {tab === 'suggested' && <FaceTab pid={pid} state="suggested" />}
            {tab === 'faces' && <FaceTab pid={pid} state="known" coverId={p.cover} />}
            {tab === 'references' && <References p={p} />}
            {tab === 'about' && <About p={p} onSave={save} />}
          </div>
        </>
      )}
      <Dialog open={confirmDelete} onOpenChange={setConfirmDelete} title={`Delete “${p.name}”?`}>
        <p className="text-[15px] text-muted mb-5">This removes the profile, its confirmed faces, references and rejection memory. Your photos are not affected. This cannot be undone.</p>
        <div className="flex gap-2 justify-end">
          <Button variant="ghost" onClick={() => setConfirmDelete(false)}>Cancel</Button>
          <Button variant="danger" onClick={async () => { await api.del(`/api/people/${pid}`); toast('Profile deleted'); refresh(); nav('/people') }}>Delete</Button>
        </div>
      </Dialog>
    </div>
  )
}

function Stat({ n, label, accent }: { n: number; label: string; accent?: boolean }) {
  return (
    <div className="rounded-2xl bg-elev border border-line px-3 py-2.5">
      <div className={cn('text-xl font-semibold tabular-nums', accent && 'text-accent')}>{n.toLocaleString()}</div>
      <div className="text-[12px] text-muted">{label}</div>
    </div>
  )
}

function MenuItem({ icon, children, onClick, danger }: { icon: React.ReactNode; children: React.ReactNode; onClick: () => void; danger?: boolean }) {
  return (
    <button onClick={onClick} className={cn('w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[14px] hover:bg-elev text-left', danger && 'text-danger')}>
      {icon}{children}
    </button>
  )
}

function FaceTab({ pid, state, coverId }: { pid: number; state: 'suggested' | 'known'; coverId?: number | null }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [sel, setSel] = useState<Set<number>>(new Set())
  const [picker, setPicker] = useState(false)
  const [viewer, setViewer] = useState<{ items: ImageItem[]; index: number } | null>(null)
  const q = useQuery({
    queryKey: ['person-faces', pid, state],
    queryFn: () => api.get<{ faces: (FaceCell & { state: string })[] }>(`/api/people/${pid}/faces?state=${state}&limit=1000`),
  })
  const faces = q.data?.faces ?? []
  const toggle = (id: number) => setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const ids = [...sel]
  async function act(url: string, body: unknown, msg: string) {
    await api.post(url, body)
    toast(msg)
    setSel(new Set())
    qc.invalidateQueries()
  }
  async function openPhoto(f: FaceCell) {
    const d = await api.get<{ id: number; w: number; h: number; taken_at: number; filename: string; size: number; favorite: boolean; v: string; ext: string }>(`/api/images/${f.image_id}`)
    setViewer({ items: [{ ...d, added_at: 0, faces: 0 }], index: 0 })
  }

  if (q.isLoading) return <Skeleton className="h-32 w-full" />
  if (!faces.length)
    return <Empty icon={<Check size={40} />} title={state === 'suggested' ? 'Nothing to review' : 'No confirmed faces'}>{state === 'suggested' ? 'New suggestions appear after indexing and whenever you confirm more faces.' : ''}</Empty>

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 mb-4 sticky top-0 z-20 py-2 glass -mx-4 px-4 md:-mx-8 md:px-8">
        <span className="text-[13px] text-muted mr-auto">
          {sel.size ? `${sel.size} selected` : state === 'suggested' ? 'Tap faces to select, double-tap to view photo. Highest similarity first.' : 'Select faces to remove, move or set as references.'}
        </span>
        <Button size="sm" variant="ghost" onClick={() => setSel(sel.size === faces.length ? new Set() : new Set(faces.map((f) => f.id)))}>{sel.size === faces.length ? 'Clear' : 'Select all'}</Button>
        {state === 'suggested' ? (
          <>
            <Button size="sm" variant="primary" disabled={!sel.size} onClick={() => act('/api/faces/confirm', { face_ids: ids, person_id: pid }, `Confirmed ${ids.length}`)}><Check size={15} />Confirm</Button>
            <Button size="sm" variant="secondary" disabled={!sel.size} onClick={() => act('/api/faces/reject', { face_ids: ids, person_id: pid }, `Rejected ${ids.length}`)}><X size={15} />Not this person</Button>
          </>
        ) : (
          <>
            <Button size="sm" disabled={sel.size !== 1} onClick={() => api.patch(`/api/people/${pid}`, { cover_face_id: ids[0] }).then(() => { toast('Profile photo updated'); qc.invalidateQueries() })}>Set as profile photo</Button>
            <Button size="sm" disabled={!sel.size} onClick={async () => { for (const f of ids) await api.post('/api/faces/reference', { face_id: f, person_id: pid, on: true, pinned: true }); toast('Added as references'); setSel(new Set()); qc.invalidateQueries() }}><Pin size={15} />Reference</Button>
            <Button size="sm" disabled={!sel.size} onClick={() => setPicker(true)}><Users size={15} />Move to…</Button>
            <Button size="sm" variant="secondary" className="text-danger" disabled={!sel.size} onClick={() => act('/api/faces/reject', { face_ids: ids, person_id: pid }, `Removed ${ids.length}`)}><UserMinus size={15} />Not this person</Button>
          </>
        )}
      </div>
      <FaceGrid faces={faces.map((f) => ({ ...f, badge: f.state === 'auto' ? 'auto' : f.id === coverId ? 'cover' : undefined, score: state === 'suggested' ? f.score : undefined }))} selected={sel} onToggle={toggle} onOpen={openPhoto} />
      <PersonPicker open={picker} onOpenChange={setPicker} faceIds={ids} fromPersonId={pid} title="Move faces to…" onDone={() => setSel(new Set())} />
      <AnimatePresence>{viewer && <Viewer items={viewer.items} index={0} onIndex={() => {}} onClose={() => setViewer(null)} />}</AnimatePresence>
    </div>
  )
}

function References({ p }: { p: PersonDetail }) {
  const qc = useQueryClient()
  const toast = useToast()
  async function set(face: number, on: boolean) {
    await api.post('/api/faces/reference', { face_id: face, person_id: p.id, on, pinned: on })
    toast(on ? 'Reference added' : 'Reference removed')
    qc.invalidateQueries({ queryKey: ['person', p.id] })
  }
  return (
    <div className="space-y-8">
      <div>
        <h3 className="font-semibold mb-1">Pinned references ({p.references.length})</h3>
        <p className="text-[13px] text-muted mb-3">
          Recognition compares new faces against up to 30 diverse, high-quality confirmed faces. Pinned references are always included. 5–20 varied faces (angles, lighting, ages, glasses) work best.
        </p>
        {p.references.length ? (
          <FaceGrid faces={p.references.map((r) => ({ ...r, is_ref: 1 }))} onOpen={(f) => set(f.id, false)} />
        ) : <p className="text-muted text-sm">None pinned — the best confirmed faces are used automatically.</p>}
        {p.references.length > 0 && <p className="text-[12px] text-muted mt-2">Tap a pinned face to unpin it.</p>}
      </div>
      <div>
        <h3 className="font-semibold mb-3">Automatically eligible confirmed faces</h3>
        {p.reference_candidates.length ? (
          <>
            <FaceGrid faces={p.reference_candidates} onOpen={(f) => set(f.id, true)} />
            <p className="text-[12px] text-muted mt-2">Tap to pin as a reference.</p>
          </>
        ) : <p className="text-muted text-sm">Confirm more good-quality faces to build the reference library.</p>}
      </div>
    </div>
  )
}

function About({ p, onSave }: { p: PersonDetail; onSave: (patch: Record<string, unknown>, msg?: string) => Promise<void> }) {
  const [notes, setNotes] = useState(p.notes)
  const [tags, setTags] = useState(p.tags.join(', '))
  return (
    <div className="max-w-xl space-y-6">
      <div>
        <label className="text-[13px] text-muted font-semibold uppercase tracking-wider">Notes</label>
        <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={4} className="mt-2 w-full rounded-xl bg-elev border border-line p-3 outline-none focus:border-accent" />
      </div>
      <div>
        <label className="text-[13px] text-muted font-semibold uppercase tracking-wider">Tags (comma separated)</label>
        <Input className="mt-2" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="family, school, work" />
      </div>
      <Button variant="primary" onClick={() => onSave({ notes, tags: tags.split(',').map((t) => t.trim()).filter(Boolean) }, 'Saved')}>Save</Button>
      {p.related.length > 0 && (
        <div>
          <h3 className="font-semibold mb-3">Appears with</h3>
          <div className="flex flex-wrap gap-4">
            {p.related.map((r) => (
              <Link key={r.id} to={`/people/${r.id}`} className="flex flex-col items-center w-20 text-center">
                <div className="h-16 w-16 rounded-full bg-elev overflow-hidden">{r.cover && <img src={faceUrl(r.cover)} className="w-full h-full object-cover" alt="" />}</div>
                <span className="text-[13px] mt-1 truncate w-full">{r.name}</span>
                <span className="text-[11px] text-muted">{plural(r.shared, 'photo')}</span>
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
