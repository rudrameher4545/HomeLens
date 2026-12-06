import { useQuery } from '@tanstack/react-query'
import { Search as SearchIcon, SlidersHorizontal, Sparkles, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import PhotoGrid, { type GridParams } from '../components/PhotoGrid'
import { Empty, Input, Switch } from '../components/ui'
import { api, faceUrl, type Album, type Person } from '../lib/api'
import { cn } from '../lib/utils'

const QUICK: { label: string; set: GridParams }[] = [
  { label: 'Added this week', set: { added_days: 7 } },
  { label: '3+ people', set: { min_faces: 3 } },
  { label: 'Unrecognized faces', set: { unknown: true } },
  { label: 'Favorites', set: { favorite: true } },
  { label: 'HEIC', set: { ext: 'heic' } },
  { label: '4K+', set: { min_width: 3840 } },
]

function toTs(d: string, end = false) {
  if (!d) return undefined
  const t = new Date(d + (end ? 'T23:59:59' : 'T00:00:00')).getTime() / 1000
  return end ? t + 1 : t
}

export default function SearchPage() {
  const [sp, setSp] = useSearchParams()
  const [text, setText] = useState(sp.get('q') ?? '')
  const [debounced, setDebounced] = useState(text)
  const [people, setPeople] = useState<number[]>(() => (sp.get('people') ? sp.get('people')!.split(',').map(Number) : []))
  const [only, setOnly] = useState(false)
  const [quick, setQuick] = useState<number | null>(null)
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [album, setAlbum] = useState('')
  const [ext, setExt] = useState('')
  const [minW, setMinW] = useState('')
  const [tag, setTag] = useState('')
  const [showFilters, setShowFilters] = useState(false)
  useEffect(() => {
    const t = setTimeout(() => setDebounced(text), 250)
    return () => clearTimeout(t)
  }, [text])
  useEffect(() => {
    setSp(debounced ? { q: debounced } : {}, { replace: true })
  }, [debounced, setSp])

  const peopleQ = useQuery({ queryKey: ['people', 0], queryFn: () => api.get<{ people: Person[] }>('/api/people') })
  const albumsQ = useQuery({ queryKey: ['albums'], queryFn: () => api.get<{ albums: Album[] }>('/api/albums') })
  const tagsQ = useQuery({ queryKey: ['tags'], queryFn: () => api.get<{ tags: { name: string }[] }>('/api/tags') })

  const params = useMemo<GridParams>(() => ({
    q: debounced.trim() || undefined,
    people,
    only: only && people.length > 0,
    date_from: toTs(from),
    date_to: toTs(to, true),
    album_id: album || undefined,
    ext: ext || undefined,
    min_width: minW || undefined,
    tags: tag || undefined,
    ...(quick != null ? QUICK[quick].set : {}),
  }), [debounced, people, only, from, to, album, ext, minW, tag, quick])
  const active = Object.values(params).some((v) => (Array.isArray(v) ? v.length : v !== undefined && v !== false))

  const togglePerson = (id: number) => setPeople((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]))
  const sel = 'h-10 rounded-xl bg-elev border border-line px-3 text-[14px] outline-none'

  const header = (
    <div className="px-4 md:px-8 pt-[calc(env(safe-area-inset-top)+16px)] md:pt-8 pb-3">
      <h1 className="font-display text-[28px] md:text-[34px] font-bold tracking-tight mb-4">Search</h1>
      <div className="relative">
        <SearchIcon size={18} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
        <Input className="pl-10 pr-20" placeholder="People, files, folders, albums, tags…" value={text} onChange={(e) => setText(e.target.value)} />
        {text && <button onClick={() => setText('')} className="absolute right-12 top-1/2 -translate-y-1/2 text-muted" aria-label="Clear"><X size={17} /></button>}
        <button onClick={() => setShowFilters((v) => !v)} className={cn('absolute right-2 top-1/2 -translate-y-1/2 h-8 w-8 grid place-items-center rounded-lg', showFilters ? 'bg-sel text-accent' : 'text-muted')} aria-label="Filters"><SlidersHorizontal size={17} /></button>
      </div>
      <div className="flex gap-2 overflow-x-auto no-scrollbar mt-3 -mx-1 px-1">
        {QUICK.map((qk, i) => (
          <button key={qk.label} onClick={() => setQuick(quick === i ? null : i)} className={cn('h-8 px-3.5 rounded-full text-[13px] whitespace-nowrap border', quick === i ? 'bg-fg text-bg border-transparent' : 'bg-elev border-line')}>{qk.label}</button>
        ))}
      </div>
      {(peopleQ.data?.people.length ?? 0) > 0 && (
        <div className="mt-4">
          <div className="flex items-center justify-between mb-2">
            <span className="text-[13px] text-muted font-semibold uppercase tracking-wider">People {people.length > 1 && '(all of them together)'}</span>
            {people.length > 0 && (
              <label className="flex items-center gap-2 text-[13px]">Only these people <Switch checked={only} onChange={setOnly} /></label>
            )}
          </div>
          <div className="flex gap-3 overflow-x-auto no-scrollbar -mx-1 px-1 pb-1">
            {peopleQ.data!.people.map((p) => (
              <button key={p.id} onClick={() => togglePerson(p.id)} className="shrink-0 w-16 flex flex-col items-center">
                <div className={cn('h-14 w-14 rounded-full overflow-hidden bg-elev ring-offset-2 ring-offset-bg', people.includes(p.id) && 'ring-[3px] ring-accent')}>
                  {p.cover && <img src={faceUrl(p.cover)} className="w-full h-full object-cover" alt="" loading="lazy" />}
                </div>
                <span className="text-[12px] mt-1 truncate w-full text-center">{p.name}</span>
              </button>
            ))}
          </div>
        </div>
      )}
      {showFilters && (
        <div className="stagger grid grid-cols-2 md:grid-cols-6 gap-2 mt-4">
          <label className="text-[12px] text-muted">From<input type="date" className={cn(sel, 'w-full mt-1')} value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label className="text-[12px] text-muted">To<input type="date" className={cn(sel, 'w-full mt-1')} value={to} onChange={(e) => setTo(e.target.value)} /></label>
          <label className="text-[12px] text-muted">Album
            <select className={cn(sel, 'w-full mt-1')} value={album} onChange={(e) => setAlbum(e.target.value)}>
              <option value="">Any</option>
              {albumsQ.data?.albums.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </label>
          <label className="text-[12px] text-muted">Type
            <select className={cn(sel, 'w-full mt-1')} value={ext} onChange={(e) => setExt(e.target.value)}>
              <option value="">Any</option>
              {['jpg', 'png', 'heic', 'webp', 'tiff', 'gif'].map((x) => <option key={x} value={x === 'tiff' ? 'tif,tiff' : x === 'heic' ? 'heic,heif' : x}>{x.toUpperCase()}</option>)}
            </select>
          </label>
          <label className="text-[12px] text-muted">Min width
            <select className={cn(sel, 'w-full mt-1')} value={minW} onChange={(e) => setMinW(e.target.value)}>
              <option value="">Any</option><option value="1280">1280 px</option><option value="1920">1920 px</option><option value="3840">3840 px</option><option value="6000">6000 px</option>
            </select>
          </label>
          <label className="text-[12px] text-muted">Tag
            <select className={cn(sel, 'w-full mt-1')} value={tag} onChange={(e) => setTag(e.target.value)}>
              <option value="">Any</option>
              {tagsQ.data?.tags.map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}
            </select>
          </label>
        </div>
      )}
      <div className="mt-4 rounded-xl border border-dashed border-line px-3 py-2 text-[12px] text-muted flex items-start gap-2">
        <Sparkles size={14} className="mt-0.5 shrink-0" />
        <span>Natural-language scene search (“people on a sofa”, “flowers”) needs a local CLIP model and is <b>not available in this version</b>. Person, text, date and metadata search work fully offline.</span>
      </div>
    </div>
  )

  if (!active)
    return (
      <div>
        {header}
        <Empty icon={<SearchIcon size={40} />} title="Search your library">Pick people (several = photos with all of them), type a name, file or folder, or use filters.</Empty>
      </div>
    )
  return <PhotoGrid key={JSON.stringify(params)} params={params} header={header} empty={<Empty icon={<SearchIcon size={40} />} title="No results" />} />
}
