import { motion } from 'framer-motion'
import { Copy, Eraser, ImageUp, Loader2, Paintbrush, Sparkles, Sun, Wand2 } from 'lucide-react'
import { useState } from 'react'
import { originalUrl, thumbUrl, type ImageItem } from '../lib/api'
import { tick } from '../lib/haptics'
import { cn } from '../lib/utils'
import { Button, Dialog, useToast } from './ui'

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

export function AiFab({ onClick }: { onClick: () => void }) {
  return (
    <motion.button
      initial={{ scale: 0.4, opacity: 0 }}
      animate={{ scale: 1, opacity: 1, transition: { type: 'spring', stiffness: 520, damping: 22, delay: 0.15 } }}
      exit={{ scale: 0.4, opacity: 0 }}
      whileTap={{ scale: 0.9 }}
      onClick={(e) => {
        e.stopPropagation()
        tick()
        onClick()
      }}
      aria-label="Edit with ChatGPT"
      title="Edit with ChatGPT"
      className="ai-fab absolute right-4 z-20 h-14 w-14 rounded-full grid place-items-center text-white shadow-[0_8px_28px_-6px_rgba(124,58,237,.7)] bottom-[calc(76px+env(safe-area-inset-bottom))]"
    >
      <Sparkles size={24} strokeWidth={2.1} />
    </motion.button>
  )
}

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

  async function send() {
    const prompt = text.trim()
    setBusy(true)
    try {
      // 1. our Android app: native share straight into the ChatGPT app
      if (window.RudraAndroid?.shareToChatGPT) {
        const url = new URL(originalUrl(item.id, { display: true }), location.href).href
        window.RudraAndroid.shareToChatGPT(url, prompt, item.filename)
        onOpenChange(false)
        return
      }
      const file = await fetchImage(item)
      // 2. phones: system share sheet with the photo attached
      if (isTouch() && navigator.canShare?.({ files: [file] })) {
        await copyText(prompt)
        try {
          await navigator.share({ files: [file], text: prompt })
          toast('Instruction copied too - paste it in ChatGPT if it is missing')
          onOpenChange(false)
        } catch (e) {
          if ((e as Error).name !== 'AbortError') throw e
        }
        return
      }
      // 3. desktop: photo on the clipboard, then open ChatGPT
      const png = await toPng(file)
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': png })])
      window.open('https://chatgpt.com/', '_blank', 'noopener')
      toast('Photo copied - press ⌘V / Ctrl+V in ChatGPT, then use "Copy instruction"')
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
          Pick a quick edit or write your own. The photo and instruction open in the ChatGPT app. Your original here is never changed.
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
        <Button className="flex-1 ai-grad text-white" onClick={send} disabled={busy || !text.trim()}>
          {busy ? <Loader2 size={18} className="animate-spin" /> : <Sparkles size={18} />}
          Open in ChatGPT
        </Button>
      </div>
    </Dialog>
  )
}
