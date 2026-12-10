import { Copy, Eraser, ImageUp, Loader2, Paintbrush, Sparkles, Sun, Wand2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, originalUrl, thumbUrl, type ImageItem } from '../lib/api'
import { tick } from '../lib/haptics'
import { cn } from '../lib/utils'
import { Button, Dialog } from './ui'
import { useToast } from '../lib/toast'

/**
 * "Edit with ChatGPT": hands the photo plus a ready-made instruction to the ChatGPT app.
 *
 * - Android app (our WebView): native bridge shares the file straight into the ChatGPT app.
 * - Phone browser: the system share sheet, with the photo attached (pick ChatGPT).
 * - Desktop: copies the photo to the clipboard and opens chatgpt.com - press Cmd/Ctrl+V there.
 * The prompt is always copied too, because some share targets drop the text.
 */

declare global {
  interface Window {
    RudraAndroid?: { shareToChatGPT: (url: string, prompt: string, filename: string) => void }
  }
}

const TASKS = [
  { icon: Wand2, label: 'Enhance', prompt: 'Enhance this photo: improve sharpness, colour and lighting so it looks natural and high quality. Keep everything else exactly the same.' },
  { icon: Eraser, label: 'Remove background', prompt: 'Remove the background from this photo and give me the subject on a transparent background (PNG).' },
  { icon: Sun, label: 'Fix lighting', prompt: 'Fix the lighting and exposure in this photo: brighten shadows, recover highlights, balance white. Keep it realistic.' },
  { icon: ImageUp, label: 'Upscale', prompt: 'Upscale this photo to a higher resolution and remove noise and blur, keeping details realistic.' },
  { icon: Paintbrush, label: 'Remove object', prompt: 'Remove the unwanted object/person from this photo and fill the area naturally: ' },
  { icon: Sparkles, label: 'Cartoon style', prompt: 'Turn this photo into a soft, colourful illustrated cartoon style, keeping the people recognisable.' },
] as const

async function fetchImage(item: ImageItem): Promise<File> {
  let r = await fetch(originalUrl(item.id, { display: true }), { credentials: 'same-origin' })
  let blob = r.ok ? await r.blob() : null
  // ChatGPT uploads are capped around 20 MB; very large originals go as the 1280px preview instead
  if (!blob || blob.size > 15 * 1024 * 1024) {
    r = await fetch(thumbUrl(item.id, 'l', item.v), { credentials: 'same-origin' })
    if (!r.ok) throw new Error(`Couldn't load the photo (${r.status})`)
    blob = await r.blob()
  }
  const type = blob.type || 'image/jpeg'
  const ext = type.includes('png') ? 'png' : type.includes('webp') ? 'webp' : 'jpg'
  const base = item.filename.replace(/\.[^.]+$/, '') || 'photo'
  return new File([blob], `${base}.${ext}`, { type })
}

/** Clipboards only take PNG images reliably. */
async function toPng(file: File): Promise<Blob> {
  if (file.type === 'image/png') return file
  const bmp = await createImageBitmap(file)
  const c = document.createElement('canvas')
  c.width = bmp.width
  c.height = bmp.height
  c.getContext('2d')!.drawImage(bmp, 0, 0)
  return new Promise((res, rej) => c.toBlob((b) => (b ? res(b) : rej(new Error('encode failed'))), 'image/png'))
}

async function copyText(t: string) {
  try {
    await navigator.clipboard.writeText(t)
    return true
  } catch {
    return false
  }
}

const isTouch = () => matchMedia('(pointer: coarse)').matches
// Android WebView (our app). Without the RudraAndroid bridge it is an old app build.
const inAndroidWebView = () => /; wv\)/.test(navigator.userAgent)

export default function AskChatGPT({ item, open, onOpenChange }: { item: ImageItem; open: boolean; onOpenChange: (o: boolean) => void }) {
  const toast = useToast()
  const [task, setTask] = useState(0)
  const [text, setText] = useState<string>(TASKS[0].prompt)
  const [busy, setBusy] = useState(false)

  function pick(i: number) {
    tick()
    setTask(i)
    setText(TASKS[i].prompt)
  }

  // Load the photo as soon as the sheet opens, so "Open in ChatGPT" can share it instantly:
  // phone share sheets refuse to open if the tap was too long ago (e.g. while a download ran).
  const fileRef = useRef<Promise<File> | null>(null)
  useEffect(() => {
    if (!open || window.RudraAndroid || !isTouch()) return
    const pending = fetchImage(item)
    pending.catch(() => {})
    fileRef.current = pending
    return () => { fileRef.current = null }
  }, [open, item])

  async function send() {
    const prompt = text.trim()
    // 1. our Android app: native share straight into the ChatGPT app (with the photo)
    if (window.RudraAndroid?.shareToChatGPT) {
      const url = new URL(originalUrl(item.id, { display: true }), location.href).href
      window.RudraAndroid.shareToChatGPT(url, prompt, item.filename)
      onOpenChange(false)
      return
    }
    if (inAndroidWebView()) {
      toast('Update the Android app (Settings > Android app) to send photos to ChatGPT', 'err')
      return
    }
    setBusy(true)
    try {
      // 2. phones: system share sheet with the photo attached -> pick ChatGPT
      if (isTouch()) {
        const file = await (fileRef.current ?? fetchImage(item))
        if (navigator.canShare?.({ files: [file] })) {
          void copyText(prompt)
          try {
            await navigator.share({ files: [file], text: prompt })
            toast('Instruction copied too - paste it if ChatGPT shows only the photo')
            onOpenChange(false)
          } catch (e) {
            if ((e as Error).name !== 'AbortError') throw e
          }
          return
        }
      }
      // 3. on the Mac itself: the server puts the photo on the Mac clipboard and opens the ChatGPT app
      try {
        const r = await api.post<{ ok: boolean; app: boolean }>(`/api/images/${item.id}/chatgpt-mac`, {})
        toast(`Photo copied - press ⌘V in ${r.app ? 'the ChatGPT app' : 'ChatGPT'}, then "Copy instruction"`)
        return
      } catch {
        /* another computer: fall back to the browser clipboard */
      }
      // 4. any other computer: browser clipboard, then open chatgpt.com
      const png = await toPng(await fetchImage(item))
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': png })])
      window.open('https://chatgpt.com/', '_blank', 'noopener')
      toast('Photo copied - press Ctrl+V / ⌘V in ChatGPT')
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not send to ChatGPT', 'err')
    } finally {
      setBusy(false)
    }
  }

  const desktop = !isTouch() && !window.RudraAndroid
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Edit with ChatGPT">
      <div className="flex items-center gap-3 mb-4">
        <img src={thumbUrl(item.id, 's', item.v)} alt="" className="h-16 w-16 rounded-xl object-cover bg-elev" />
        <div className="text-[13px] text-muted leading-snug">
          ChatGPT can receive this photo and instruction when you share or paste them. This is an external export.
        </div>
      </div>
      <div className="stagger grid grid-cols-3 gap-2 mb-4">
        {TASKS.map((t, i) => (
          <button
            key={t.label}
            onClick={() => pick(i)}
            className={cn(
              'press flex flex-col items-center gap-1.5 rounded-2xl border px-2 py-3 text-[12.5px] font-medium',
              task === i ? 'bg-sel border-accent text-accent' : 'bg-elev border-line text-fg',
            )}
          >
            <t.icon size={20} />
            {t.label}
          </button>
        ))}
      </div>
      <label className="block text-[12px] font-semibold uppercase tracking-wider text-faint mb-1.5">Instruction</label>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={3}
        className="w-full rounded-xl bg-elev border border-line px-3.5 py-2.5 text-[15px] outline-none focus:border-accent focus:ring-2 focus:ring-accent/20 resize-none"
      />
      <div className="flex gap-2 mt-4">
        {desktop && (
          <Button variant="secondary" onClick={async () => { const ok = await copyText(text.trim()); toast(ok ? 'Instruction copied' : 'Copy failed', ok ? 'ok' : 'err') }}>
            <Copy size={16} />Copy instruction
          </Button>
        )}
        <Button variant="primary" className="flex-1" onClick={send} disabled={busy || !text.trim()}>
          {busy ? <Loader2 size={18} className="animate-spin" /> : <Sparkles size={18} />}
          Continue to ChatGPT
        </Button>
      </div>
    </Dialog>
  )
}
