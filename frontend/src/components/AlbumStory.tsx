import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, discoveryOptions } from '../lib/api'
import { useToast } from '../lib/toast'
import { Button, Dialog, Input } from './ui'

type Preview = {
  preview_key: string
  metadata: { first_date: string | null; last_date: string | null; photo_count: number; places: string[]; people: string[] }
}

export default function AlbumStory({ albumId, close }: { albumId: number; close: () => void }) {
  const url = `/api/discovery/albums/${albumId}/story`
  const qc = useQueryClient()
  const toast = useToast()
  const options = useQuery({ queryKey: ['discovery-options'], queryFn: discoveryOptions })
  const preview = useQuery({ queryKey: ['story-metadata', albumId], queryFn: () => api.get<Preview>(url) })
  const [draft, setDraft] = useState<{ title: string; story: string } | null>(null)
  const generate = useMutation({
    mutationFn: (preview_key: string) => api.post<{ title: string; story: string }>(url, { consent: true, preview_key }),
    onSuccess: setDraft,
  })
  const save = useMutation({
    mutationFn: ({ title, story }: NonNullable<typeof draft>) => api.patch(`/api/albums/${albumId}`, { name: title.trim(), description: story.trim() }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['album', albumId] })
      qc.invalidateQueries({ queryKey: ['albums'] })
      toast('Album story saved')
      close()
    },
  })
  const info = preview.data?.metadata
  const error = options.error || preview.error || generate.error || save.error

  return (
    <Dialog open onOpenChange={close} title="Album story">
      {draft ? (
        <form onSubmit={e => { e.preventDefault(); save.mutate(draft) }} className="space-y-3">
          <label className="block text-sm">Title<Input className="mt-1" value={draft.title} maxLength={120} onChange={e => setDraft({ ...draft, title: e.target.value })} /></label>
          <label className="block text-sm">Story
            <textarea className="mt-1 w-full rounded-xl bg-elev border border-line px-3 py-2" rows={5} maxLength={2000} value={draft.story}
              onChange={e => setDraft({ ...draft, story: e.target.value })} />
          </label>
          <Button type="submit" variant="primary" disabled={save.isPending || !draft.title.trim() || !draft.story.trim()}>Save to album</Button>
        </form>
      ) : (
        <>
          <p className="mb-4 text-sm text-muted">Claude receives the metadata below when you request a draft.</p>
          {preview.isPending && <p className="text-sm text-muted" role="status">Reading album metadata…</p>}
          {info && (
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm rounded-xl border border-line p-3">
              <dt className="text-muted">Photos</dt><dd>{info.photo_count}</dd>
              <dt className="text-muted">Dates</dt><dd>{[...new Set([info.first_date, info.last_date].filter(Boolean))].join(' – ') || 'No capture dates'}</dd>
              <dt className="text-muted">Places</dt><dd>{info.places.join(' · ') || 'No GPS place labels'}</dd>
              <dt className="text-muted">People</dt><dd>{info.people.join(', ') || 'No named people'}</dd>
            </dl>
          )}
          {options.data && !options.data.claude && <p className="mt-3 text-sm text-muted">Set ANTHROPIC_API_KEY on your host device to enable Claude.</p>}
          <Button variant="primary" className="mt-4" disabled={!info?.photo_count || !options.data?.claude || generate.isPending}
            onClick={() => { if (preview.data) generate.mutate(preview.data.preview_key) }}>
            {generate.isPending ? 'Drafting…' : 'Send metadata and draft story'}
          </Button>
        </>
      )}
      {error && <p role="alert" className="mt-3 text-sm text-danger">{error.message}</p>}
    </Dialog>
  )
}
