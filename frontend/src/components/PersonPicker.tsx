import { useQuery, useQueryClient } from '@tanstack/react-query'
import { UserPlus } from 'lucide-react'
import { useState } from 'react'
import { api, faceUrl, type Person } from '../lib/api'
import { Button, Dialog, Input } from './ui'
import { useToast } from '../lib/toast'

/** Choose an existing person or create a new one, then confirm the given faces as that person. */
export default function PersonPicker({
  open, onOpenChange, faceIds, fromPersonId, onDone, title = 'Who is this?',
}: {
  open: boolean; onOpenChange: (o: boolean) => void; faceIds: number[]; fromPersonId?: number; onDone?: (pid: number) => void; title?: string
}) {
  const qc = useQueryClient()
  const toast = useToast()
  const [q, setQ] = useState('')
  const people = useQuery({ queryKey: ['people', 1], queryFn: () => api.get<{ people: Person[] }>('/api/people?include_hidden=1'), enabled: open })
  const list = (people.data?.people ?? []).filter((p) => p.id !== fromPersonId && p.name.toLowerCase().includes(q.toLowerCase()))

  async function choose(pid: number, name: string) {
    await api.post('/api/faces/confirm', { face_ids: faceIds, person_id: pid })
    if (fromPersonId) await api.post('/api/faces/reject', { face_ids: faceIds, person_id: fromPersonId }).catch(() => {})
    done(pid, `Confirmed as ${name}`)
  }
  async function create() {
    const name = q.trim()
    if (!name) return
    const r = await api.post<{ id: number }>('/api/people', { name, face_ids: faceIds, from_person_id: fromPersonId })
    done(r.id, `Created ${name}`)
  }
  function done(pid: number, msg: string) {
    toast(msg)
    qc.invalidateQueries()
    setQ('')
    onOpenChange(false)
    onDone?.(pid)
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={title}>
      <div className="flex gap-2 mb-3">
        {faceIds.slice(0, 6).map((f) => (
          <img key={f} src={faceUrl(f)} className="h-12 w-12 rounded-full object-cover bg-elev" alt="" />
        ))}
        {faceIds.length > 6 && <span className="text-muted self-center text-sm">+{faceIds.length - 6}</span>}
      </div>
      <Input autoFocus placeholder="Type a name…" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && (list[0] && list[0].name.toLowerCase() === q.trim().toLowerCase() ? choose(list[0].id, list[0].name) : create())} />
      <div className="max-h-72 overflow-auto mt-3 -mx-2">
        {q.trim() && !list.some((p) => p.name.toLowerCase() === q.trim().toLowerCase()) && (
          <button onClick={create} className="w-full flex items-center gap-3 px-3 py-2.5 rounded-xl hover:bg-elev text-accent">
            <span className="h-9 w-9 rounded-full bg-sel grid place-items-center"><UserPlus size={17} /></span>
            New person “{q.trim()}”
          </button>
        )}
        {list.map((p) => (
          <button key={p.id} onClick={() => choose(p.id, p.name)} className="w-full flex items-center gap-3 px-3 py-2 rounded-xl hover:bg-elev text-left">
            {p.cover ? <img src={faceUrl(p.cover)} className="h-9 w-9 rounded-full object-cover" alt="" /> : <span className="h-9 w-9 rounded-full bg-sunken" />}
            <span className="flex-1">{p.name}</span>
            <span className="text-muted text-sm">{p.photos}</span>
          </button>
        ))}
      </div>
      {fromPersonId && <p className="text-[13px] text-muted mt-3">These faces will also be remembered as “not” the current person.</p>}
      <div className="mt-4 flex justify-end"><Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button></div>
    </Dialog>
  )
}
