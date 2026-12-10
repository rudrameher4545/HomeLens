import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Download, RotateCcw, RotateCw } from 'lucide-react'
import { useLayoutEffect, useRef, useState } from 'react'
import { api, discoveryOptions, thumbUrl, type ImageItem } from '../lib/api'
import { useBackToClose } from '../lib/useBackToClose'
import { cn } from '../lib/utils'
import AskChatGPT from './AskChatGPT'
import { Button } from './ui'

const DEFAULTS = { brightness: 1, contrast: 1, saturation: 1 }
const ADJUSTMENTS = [
  { key: 'brightness', label: 'Brightness', min: 0.5, max: 1.5 },
  { key: 'contrast', label: 'Contrast', min: 0.5, max: 1.5 },
  { key: 'saturation', label: 'Saturation', min: 0, max: 2 },
] as const
const PRESETS = [
  { label: 'Brighten', values: { brightness: 1.16, contrast: 1.02, saturation: 1.04 } },
  { label: 'Vivid', values: { brightness: 1.04, contrast: 1.13, saturation: 1.2 } },
  { label: 'B&W', values: { brightness: 1, contrast: 1.12, saturation: 0 } },
]

export default function LocalEditor({ item, close }: { item: ImageItem; close: () => void }) {
  const [adjust, setAdjust] = useState(DEFAULTS)
  const [rotation, setRotation] = useState(0)
  const [before, setBefore] = useState(false)
  const [external, setExternal] = useState(false)
  const backButton = useRef<HTMLButtonElement>(null)
  const options = useQuery({ queryKey: ['discovery-options'], queryFn: discoveryOptions })
  const goBack = useBackToClose(close)
  useLayoutEffect(() => {
    const gallery = document.getElementById('root')
    const wasInert = gallery?.inert ?? false
    if (gallery) gallery.inert = true
    backButton.current?.focus({ preventScroll: true })
    return () => {
      if (gallery) gallery.inert = wasInert
    }
  }, [])

  const download = useMutation({
    mutationFn: async () => {
      const blob = await api.postBlob(`/api/images/${item.id}/edited-copy`, { ...adjust, rotation })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${item.filename.replace(/\.[^.]+$/, '')}-edited.jpg`
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    },
  })
  const changed = rotation !== 0 || ADJUSTMENTS.some(({ key }) => adjust[key] !== DEFAULTS[key])
  const visibleRotation = before ? 0 : rotation
  const sideways = visibleRotation % 180 === 90

  function showEdits() {
    setBefore(false)
    if (download.isSuccess || download.isError) download.reset()
  }

  function rotate(degrees: number) {
    showEdits()
    setRotation(current => (current + degrees + 360) % 360)
  }

  return (
    <main
      aria-labelledby="photo-editor-title"
      className="fixed inset-0 z-[70] flex flex-col bg-bg text-fg"
      onKeyDown={e => { if (!external && e.key === 'Escape' && !e.repeat) goBack() }}
    >
      <header className="flex shrink-0 items-center gap-3 border-b border-line px-3 py-2 pt-[max(.5rem,env(safe-area-inset-top))] sm:gap-4 sm:px-6 sm:py-3">
        <Button ref={backButton} className="shrink-0" variant="ghost" onClick={goBack} aria-label="Back to photo">
          <ArrowLeft size={19} /><span className="hidden sm:inline">Back</span>
        </Button>
        <div className="min-w-0">
          <h1 id="photo-editor-title" className="text-lg font-semibold leading-tight tracking-tight sm:text-xl">Edit photo</h1>
          <p className="truncate text-xs text-muted" title={item.filename}>{item.filename}</p>
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain md:grid md:grid-cols-[minmax(0,1fr)_320px] md:overflow-hidden lg:grid-cols-[minmax(0,1fr)_360px]">
        <section aria-label="Photo preview" className="flex min-h-0 min-w-0 flex-col gap-2 px-3 pt-3 md:bg-sunken md:p-5">
          <div className="relative h-[clamp(10rem,36dvh,29rem)] overflow-hidden rounded-xl bg-sunken [container-type:size] md:h-auto md:flex-1 md:rounded-none">
            <img
              src={thumbUrl(item.id, 'l', item.v)}
              alt={before ? 'Photo before edits' : 'Photo preview'}
              className="absolute left-1/2 top-1/2 max-w-none select-none object-contain"
              draggable={false}
              style={{
                width: sideways ? '100cqh' : '100%',
                height: sideways ? '100cqw' : '100%',
                transform: `translate(-50%, -50%) rotate(${visibleRotation}deg)`,
                filter: before ? 'none' : `brightness(${adjust.brightness}) contrast(${adjust.contrast}) saturate(${adjust.saturation})`,
              }}
            />
          </div>
          <div className="flex items-center justify-center gap-2">
            <Button size="icon" variant="secondary" aria-label="Rotate left" title="Rotate left" onClick={() => rotate(-90)}><RotateCcw size={18} /></Button>
            <Button size="icon" variant="secondary" aria-label="Rotate right" title="Rotate right" onClick={() => rotate(90)}><RotateCw size={18} /></Button>
            <Button className="min-w-[112px]" variant={before ? 'primary' : 'secondary'} aria-pressed={before} disabled={!changed}
              onClick={() => setBefore(value => !value)}>Show original</Button>
          </div>
        </section>

        <section aria-label="Editing controls" className="space-y-4 px-4 py-3 md:space-y-6 md:overflow-y-auto md:border-l md:border-line md:p-5">
          <fieldset>
            <legend className="mb-2 text-sm font-semibold">Quick edits</legend>
            <div className="grid grid-cols-3 gap-2">
              {PRESETS.map(({ label, values }) => {
                const selected = ADJUSTMENTS.every(({ key }) => adjust[key] === values[key])
                return (
                  <Button key={label} className="px-2" variant={selected ? 'primary' : 'secondary'} aria-pressed={selected}
                    onClick={() => { showEdits(); setAdjust(values) }}>{label}</Button>
                )
              })}
            </div>
          </fieldset>

          <fieldset>
            <legend className="mb-2 w-full text-sm font-semibold">
              <span className="flex items-center justify-between gap-2">
                Fine-tune
                <Button size="sm" variant="ghost" className="font-normal" disabled={!changed} onClick={() => {
                  showEdits()
                  setAdjust(DEFAULTS)
                  setRotation(0)
                }}>Reset all</Button>
              </span>
            </legend>
            {ADJUSTMENTS.map(({ key, label, min, max }) => {
              const delta = Math.round((adjust[key] - 1) * 100)
              const value = `${delta > 0 ? '+' : ''}${delta}`
              return (
                <div key={key} className="mb-1 last:mb-0">
                  <div className="flex items-center justify-between text-sm">
                    <label htmlFor={`photo-edit-${key}`}>{label}</label>
                    <span className={cn('tabular-nums', delta ? 'text-accent' : 'text-muted')}>{value}</span>
                  </div>
                  <input id={`photo-edit-${key}`} type="range" className="block h-8 w-full cursor-pointer"
                    min={min} max={max} step="0.01" value={adjust[key]} aria-valuetext={delta ? value : 'Default'}
                    onChange={e => {
                      const value = e.currentTarget.valueAsNumber
                      showEdits()
                      setAdjust(prev => ({ ...prev, [key]: value }))
                    }} />
                </div>
              )
            })}
          </fieldset>

          {options.data?.chatgpt_export && (
            <Button variant="ghost" onClick={() => setExternal(true)}>Export to ChatGPT…</Button>
          )}
        </section>
      </div>

      <footer className="shrink-0 border-t border-line px-4 pt-2.5 pb-[max(.625rem,env(safe-area-inset-bottom))] sm:flex sm:items-center sm:justify-between sm:gap-4 sm:px-6">
        <div className="mb-2 text-xs text-muted sm:mb-0 sm:text-sm">
          {download.error
            ? <p role="alert" className="text-danger">{download.error.message}</p>
            : <p role="status">{download.isSuccess ? 'JPEG copy ready. Original unchanged.' : 'JPEG copy up to 4096 px. Your original stays unchanged.'}</p>}
        </div>
        <Button variant="primary" className="h-11 w-full shrink-0 sm:w-auto sm:min-w-40"
          disabled={download.isPending} onClick={() => download.mutate()}>
          <Download size={17} />{download.isPending ? 'Preparing copy…' : 'Download copy'}
        </Button>
      </footer>
      {external && <AskChatGPT item={item} open onOpenChange={() => setExternal(false)} />}
    </main>
  )
}
