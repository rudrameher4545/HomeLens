import { useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { Download, FolderPlus, Heart, HeartOff, RotateCcw, Tag, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import { api, originalUrl, type Album } from '../lib/api'
import { Button, Dialog, Input } from './ui'
import { useToast } from '../lib/toast'

export default function SelectionBar({ ids, onDone, trashMode, onChanged }: { ids: number[]; onDone: () => void; trashMode?: boolean; onChanged: () => void }) {
  const toast = useToast()
  const [albumOpen, setAlbumOpen] = useState(false)
  const [tagOpen, setTagOpen] = useState(false)
  const n = ids.length

  async function run(fn: () => Promise<unknown>, msg: string, clear = true) {
    try {
      await fn()
      toast(msg)
      onChanged()
      if (clear) onDone()
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Failed', 'err')
    }
  }

  function download() {
    ids.slice(0, 30).forEach((id, i) => {
      setTimeout(() => {
        const a = document.createElement('a')
        a.href = originalUrl(id, { download: true })
        a.download = ''
        document.body.appendChild(a)
        a.click()
        a.remove()
      }, i * 350)
    })
    if (ids.length > 30) toast('Downloading the first 30 items')
  }

  const btn = 'flex flex-col items-center gap-0.5 text-[11px] px-2 py-1 rounded-xl hover:bg-elev disabled:opacity-40 min-w-[56px]'
  return (
    <>
      <motion.div
        initial={{ y: 80, opacity: 0 }}
        animate={{ y: 0, opacity: 1 }}
        exit={{ y: 80, opacity: 0 }}
        transition={{ type: 'spring', damping: 28, stiffness: 340 }}
        className="fixed z-50 left-1/2 -translate-x-1/2 bottom-[calc(68px+env(safe-area-inset-bottom))] md:bottom-6 glass border border-line rounded-2xl shadow-2xl px-2 py-1.5 flex items-center gap-1 max-w-[96vw] overflow-x-auto no-scrollbar"
      >
        <button className={btn} onClick={onDone} aria-label="Cancel selection"><X size={20} />{n} selected</button>
        <div className="w-px h-8 bg-line mx-1" />
        {trashMode ? (
          <button className={btn} disabled={!n} onClick={() => run(() => api.post('/api/images/restore', { ids }), `Restored ${n}`)}>
            <RotateCcw size={20} />Restore
          </button>
        ) : (
          <>
            <button className={btn} disabled={!n} onClick={() => run(() => api.post('/api/images/favorite', { ids, value: true }), 'Added to Favorites', false)}>
              <Heart size={20} />Favorite
            </button>
            <button className={btn} disabled={!n} onClick={() => run(() => api.post('/api/images/favorite', { ids, value: false }), 'Removed from Favorites', false)}>
              <HeartOff size={20} />Unfavorite
            </button>
            <button className={btn} disabled={!n} onClick={() => setAlbumOpen(true)}><FolderPlus size={20} />Album</button>
            <button className={btn} disabled={!n} onClick={() => setTagOpen(true)}><Tag size={20} />Tag</button>
            <button className={btn} disabled={!n} onClick={download}><Download size={20} />Download</button>
            <button className={btn + ' text-danger'} disabled={!n} onClick={() => run(() => api.post('/api/images/trash', { ids }), `Moved ${n} to Trash`)}>
              <Trash2 size={20} />Trash
            </button>
          </>
        )}
      </motion.div>
      <AddToAlbum open={albumOpen} onOpenChange={setAlbumOpen} ids={ids} onDone={() => { setAlbumOpen(false); onDone() }} />
      <TagDialog open={tagOpen} onOpenChange={setTagOpen} ids={ids} onDone={() => { setTagOpen(false); onChanged() }} />
    </>
  )
}

export function AddToAlbum({ open, onOpenChange, ids, onDone }: { open: boolean; onOpenChange: (o: boolean) => void; ids: number[]; onDone: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const albums = useQuery({ queryKey: ['albums'], queryFn: () => api.get<{ albums: Album[] }>('/api/albums'), enabled: open })
  const [name, setName] = useState('')
  async function addTo(id: number, label: string) {
    await api.patch(`/api/albums/${id}`, { add: ids })
    qc.invalidateQueries({ queryKey: ['albums'] })
    toast(`Added to “${label}”`)
    onDone()
  }
  async function create() {
    if (!name.trim()) return
    await api.post('/api/albums', { name: name.trim(), image_ids: ids })
    qc.invalidateQueries({ queryKey: ['albums'] })
    toast(`Created “${name.trim()}”`)
    setName('')
    onDone()
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Add to Album">
      <div className="flex gap-2 mb-4">
        <Input placeholder="New album name" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && create()} />
        <Button variant="primary" onClick={create} disabled={!name.trim()}>Create</Button>
      </div>
      <div className="max-h-72 overflow-auto -mx-2">
        {albums.data?.albums.map((a) => (
          <button key={a.id} onClick={() => addTo(a.id, a.name)} className="w-full text-left px-3 py-2.5 rounded-xl hover:bg-elev flex justify-between">
            <span>{a.name}</span><span className="text-muted text-sm">{a.n}</span>
          </button>
        ))}
        {albums.data?.albums.length === 0 && <p className="text-muted text-sm px-3">No albums yet.</p>}
      </div>
    </Dialog>
  )
}

function TagDialog({ open, onOpenChange, ids, onDone }: { open: boolean; onOpenChange: (o: boolean) => void; ids: number[]; onDone: () => void }) {
  const [tag, setTag] = useState('')
  const toast = useToast()
  const tags = useQuery({ queryKey: ['tags'], queryFn: () => api.get<{ tags: { name: string; n: number }[] }>('/api/tags'), enabled: open })
  async function apply(name: string, remove = false) {
    await api.post('/api/images/tags', { ids, add: remove ? [] : [name], remove: remove ? [name] : [] })
    toast(remove ? `Removed tag “${name}”` : `Tagged “${name}”`)
    tags.refetch()
    onDone()
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Tags">
      <div className="flex gap-2 mb-4">
        <Input placeholder="Add a tag" value={tag} onChange={(e) => setTag(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && tag.trim() && apply(tag.trim())} />
        <Button variant="primary" disabled={!tag.trim()} onClick={() => apply(tag.trim())}>Add</Button>
      </div>
      <div className="flex flex-wrap gap-2">
        {tags.data?.tags.map((t) => (
          <span key={t.name} className="inline-flex items-center gap-1 rounded-full bg-elev border border-line pl-3 pr-1 h-8 text-sm">
            <button onClick={() => apply(t.name)}>{t.name}</button>
            <button onClick={() => apply(t.name, true)} className="h-6 w-6 grid place-items-center rounded-full hover:bg-sunken text-muted" aria-label={`Remove ${t.name}`}><X size={13} /></button>
          </span>
        ))}
      </div>
    </Dialog>
  )
}
