import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ImagePlus, Pencil, Sparkles, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import AlbumStory from '../components/AlbumStory'
import PhotoGrid from '../components/PhotoGrid'
import { Button, Dialog, Empty, Input } from '../components/ui'
import { useToast } from '../lib/toast'
import { api, type Album } from '../lib/api'
import { plural } from '../lib/utils'

export default function AlbumPage() {
  const { id } = useParams()
  const aid = Number(id)
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const q = useQuery({ queryKey: ['album', aid], queryFn: () => api.get<Album>(`/api/albums/${aid}`) })
  const params = useMemo(() => ({ album_id: aid }), [aid])
  const [story, setStory] = useState(false)
  const [edit, setEdit] = useState(false)
  const [del, setDel] = useState(false)
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const a = q.data

  return (
    <>
      <PhotoGrid
        key={aid}
        params={params}
        header={
          <div className="px-4 md:px-8 pt-[calc(env(safe-area-inset-top)+12px)] md:pt-6 pb-4">
            <button onClick={() => nav('/albums')} className="flex items-center gap-1 text-accent text-[15px] mb-3"><ArrowLeft size={18} />Albums</button>
            <div className="flex items-end justify-between gap-3">
              <div className="min-w-0">
                <h1 className="font-display text-[28px] md:text-[34px] font-bold tracking-tight truncate">{a?.name ?? '…'}</h1>
                <div className="text-muted text-[15px]">{a ? plural(a.n, 'item') : ''}</div>
              </div>
              <div className="flex gap-1">
                <Button size="icon" variant="ghost" onClick={() => { setName(a?.name ?? ''); setDesc(a?.description ?? ''); setEdit(true) }} aria-label="Edit album"><Pencil size={18} /></Button>
                <Button size="icon" variant="ghost" onClick={() => setDel(true)} aria-label="Delete album"><Trash2 size={18} /></Button>
              </div>
            </div>
            {a?.description && <p className="mt-3 max-w-[65ch] whitespace-pre-wrap text-[15px] text-muted">{a.description}</p>}
            {a && a.n > 0 && <Button variant="secondary" size="sm" className="mt-3" onClick={() => setStory(true)}><Sparkles size={15} />Draft album story</Button>}
          </div>
        }
        empty={<Empty icon={<ImagePlus size={40} />} title="Empty album">Select photos anywhere and choose “Album” to add them.</Empty>}
      />
      {story && <AlbumStory albumId={aid} close={() => setStory(false)} />}
      <Dialog open={edit} onOpenChange={setEdit} title="Edit album">
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name" />
        <Input className="mt-3" value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="Description" />
        <Button variant="primary" className="w-full mt-4" onClick={async () => { await api.patch(`/api/albums/${aid}`, { name, description: desc }); qc.invalidateQueries(); setEdit(false); toast('Saved') }}>Save</Button>
      </Dialog>
      <Dialog open={del} onOpenChange={setDel} title="Delete album?">
        <p className="text-muted mb-5">The album is removed. Photos stay in your library.</p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setDel(false)}>Cancel</Button>
          <Button variant="danger" onClick={async () => { await api.del(`/api/albums/${aid}`); qc.invalidateQueries(); nav('/albums') }}>Delete</Button>
        </div>
      </Dialog>
    </>
  )
}
