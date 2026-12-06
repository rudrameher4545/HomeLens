import { useQuery } from '@tanstack/react-query'
import { Heart, ImagePlus, Sparkles, Trash2 } from 'lucide-react'
import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import PhotoGrid from '../components/PhotoGrid'
import { Button, Empty, PageHeader } from '../components/ui'
import { api } from '../lib/api'

type Mode = 'all' | 'favorites' | 'recent' | 'trash'
const TITLES: Record<Mode, string> = { all: 'Photos', favorites: 'Favorites', recent: 'Recently Added', trash: 'Trash' }

export default function PhotosPage({ mode = 'all' }: { mode?: Mode }) {
  const params = useMemo(() => {
    if (mode === 'favorites') return { favorite: true }
    if (mode === 'recent') return { added_days: 30, sort: 'added' }
    if (mode === 'trash') return { trashed: true }
    return {}
  }, [mode])
  const folders = useQuery({ queryKey: ['folders'], queryFn: () => api.get<{ folders: unknown[] }>('/api/folders'), enabled: mode === 'all' })

  const empty =
    mode === 'all' ? (
      folders.data && folders.data.folders.length === 0 ? (
        <Empty icon={<ImagePlus size={44} />} title="Add your photo folders">
          Choose one or more folders on this Mac (or your external SSD). Originals stay exactly where they are.
          <div className="mt-5"><Link to="/settings"><Button variant="primary">Open Settings</Button></Link></div>
        </Empty>
      ) : (
        <Empty icon={<ImagePlus size={44} />} title="No photos yet">Indexing is in progress — photos appear as soon as they are scanned.</Empty>
      )
    ) : mode === 'favorites' ? (
      <Empty icon={<Heart size={44} />} title="No favorites">Tap the heart on any photo to add it here.</Empty>
    ) : mode === 'recent' ? (
      <Empty icon={<Sparkles size={44} />} title="Nothing new">Photos added in the last 30 days appear here.</Empty>
    ) : (
      <Empty icon={<Trash2 size={44} />} title="Trash is empty">
        Trash only hides photos inside the app. Original files on disk are never deleted.
      </Empty>
    )

  return (
    <PhotoGrid
      key={mode}
      params={params}
      trashMode={mode === 'trash'}
      header={
        <PageHeader
          title={TITLES[mode]}
          subtitle={mode === 'trash' ? 'Hidden from your library. Originals on disk are untouched.' : undefined}
        />
      }
      empty={empty}
    />
  )
}
