import { useQuery } from '@tanstack/react-query'
import { FolderPlus, Heart, ImagePlus, Sparkles, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import FolderPicker from '../components/FolderPicker'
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
  const [picking, setPicking] = useState(false)
  const folders = useQuery({ queryKey: ['folders'], queryFn: () => api.get<{ folders: unknown[]; can_edit: boolean }>('/api/folders'), enabled: mode === 'all' })

  const empty =
    mode === 'all' ? (
      folders.data && folders.data.folders.length === 0 ? (
        <Empty icon={<ImagePlus size={44} />} title="Add your photo folders">
          Pick a folder on your host device or on an external drive. Originals stay exactly where they are and are never changed.
          <div className="mt-5">
            {folders.data.can_edit ? (
              <Button variant="primary" size="lg" onClick={() => setPicking(true)}><FolderPlus size={18} />Choose a folder</Button>
            ) : (
              <span className="text-[14px]">Open HomeLens on your host device to add folders.</span>
            )}
          </div>
          <FolderPicker open={picking} onOpenChange={setPicking} />
        </Empty>
      ) : (
        <Empty icon={<ImagePlus size={44} />} title="Scanning your folders…">
          Photos appear here as soon as they are scanned. Follow progress in <Link className="text-accent" to="/overview">Overview</Link>.
        </Empty>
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
