import { Check, Pin } from 'lucide-react'
import { faceUrl } from '../lib/api'
import { cn } from '../lib/utils'

export interface FaceCell {
  id: number
  image_id: number
  quality: number
  score?: number | null
  is_ref?: number | boolean
  badge?: string
}

export default function FaceGrid({
  faces, selected, onToggle, onOpen, size = 'md',
}: {
  faces: FaceCell[]; selected?: Set<number>; onToggle?: (id: number) => void; onOpen?: (f: FaceCell) => void; size?: 'sm' | 'md'
}) {
  return (
    <div className={cn('grid gap-3', size === 'sm' ? 'grid-cols-5 sm:grid-cols-8 lg:grid-cols-12' : 'grid-cols-4 sm:grid-cols-6 lg:grid-cols-9')}>
      {faces.map((f) => {
        const sel = selected?.has(f.id)
        return (
          <button
            key={f.id}
            onClick={() => (onToggle ? onToggle(f.id) : onOpen?.(f))}
            onDoubleClick={() => onOpen?.(f)}
            className="relative aspect-square group"
            title={`Quality ${(f.quality * 100).toFixed(0)}%${f.score != null ? ` · similarity ${f.score.toFixed(2)}` : ''}`}
          >
            <img src={faceUrl(f.id)} alt="" loading="lazy" className={cn('w-full h-full rounded-full object-cover bg-elev transition', sel && 'scale-90 ring-4 ring-accent', f.quality < 0.35 && 'opacity-70')} />
            {sel && <span className="absolute bottom-0 right-0 h-6 w-6 rounded-full bg-accent text-white grid place-items-center ring-2 ring-bg"><Check size={14} strokeWidth={3} /></span>}
            {f.is_ref ? <span className="absolute top-0 right-0 h-6 w-6 rounded-full bg-fg text-bg grid place-items-center ring-2 ring-bg" title="Reference face"><Pin size={12} /></span> : null}
            {f.score != null && <span className="absolute bottom-0 left-1/2 -translate-x-1/2 text-[10px] bg-black/65 text-white rounded-full px-1.5">{f.score.toFixed(2)}</span>}
            {f.badge && <span className="absolute top-0 left-0 text-[10px] bg-black/65 text-white rounded-full px-1.5">{f.badge}</span>}
          </button>
        )
      })}
    </div>
  )
}
