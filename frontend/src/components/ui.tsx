// Small shadcn/ui-style primitives (hand-authored, Radix-based where interaction matters).
import * as DialogPrimitive from '@radix-ui/react-dialog'
import { AnimatePresence, motion } from 'framer-motion'
import { X } from 'lucide-react'
import { createContext, forwardRef, useCallback, useContext, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode } from 'react'
import { tick } from '../lib/haptics'
import { cn } from '../lib/utils'

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'glass'
type Size = 'sm' | 'md' | 'icon' | 'lg'

export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size }>(
  ({ className, variant = 'secondary', size = 'md', ...props }, ref) => (
    <button
      ref={ref}
      className={cn(
        'inline-flex items-center justify-center gap-2 rounded-full font-medium transition active:scale-[0.97] disabled:opacity-40 disabled:pointer-events-none select-none outline-none focus-visible:ring-2 focus-visible:ring-accent/60',
        variant === 'primary' && 'bg-accent text-accent-fg hover:brightness-110',
        variant === 'secondary' && 'bg-elev text-fg hover:bg-sunken border border-line',
        variant === 'ghost' && 'text-fg hover:bg-elev',
        variant === 'danger' && 'bg-danger text-white hover:brightness-110',
        variant === 'glass' && 'glass text-fg border border-line hover:brightness-105',
        size === 'sm' && 'h-8 px-3 text-[13px]',
        size === 'md' && 'h-10 px-4 text-sm',
        size === 'lg' && 'h-12 px-6 text-[15px]',
        size === 'icon' && 'h-10 w-10',
        className,
      )}
      {...props}
    />
  ),
)

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(({ className, ...props }, ref) => (
  <input
    ref={ref}
    className={cn(
      'h-11 w-full rounded-xl bg-elev border border-line px-3.5 text-[15px] text-fg placeholder:text-faint outline-none focus:border-accent focus:ring-2 focus:ring-accent/20 transition',
      className,
    )}
    {...props}
  />
))

export function Switch({ checked, onChange, disabled }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <button
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn('relative h-[30px] w-[50px] shrink-0 rounded-full transition disabled:opacity-40', checked ? 'bg-ok' : 'bg-sunken border border-line')}
    >
      <span className={cn('absolute top-[2px] h-[26px] w-[26px] rounded-full bg-white shadow transition-all', checked ? 'left-[22px]' : 'left-[2px]')} />
    </button>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('skeleton rounded-lg', className)} />
}

export function Dialog({ open, onOpenChange, title, children, wide }: { open: boolean; onOpenChange: (o: boolean) => void; title: string; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null)
  const drag = useRef<{ y0: number; t0: number; dy: number } | null>(null)
  // Swipe the sheet's top bar down to dismiss it (phones). Desktop keeps a centred dialog.
  const onDown = (e: React.PointerEvent) => {
    if (e.pointerType === 'mouse' || (e.target as HTMLElement).closest('button')) return
    drag.current = { y0: e.clientY, t0: performance.now(), dy: 0 }
    try { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId) } catch { /* pointer gone */ }
    if (ref.current) ref.current.style.transition = 'none'
  }
  const onMove = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d || !ref.current) return
    d.dy = Math.max(0, e.clientY - d.y0) + Math.min(0, e.clientY - d.y0) * 0.15
    ref.current.style.setProperty('--drag', `${d.dy}px`)
  }
  const onUp = () => {
    const d = drag.current
    drag.current = null
    const el = ref.current
    if (!d || !el) return
    const v = d.dy / Math.max(1, performance.now() - d.t0)
    if (d.dy > 110 || (d.dy > 30 && v > 0.6)) {
      tick()
      onOpenChange(false)
    } else {
      el.style.transition = 'transform 260ms cubic-bezier(.2,.9,.25,1)'
      el.style.setProperty('--drag', '0px')
    }
  }
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="overlay fixed inset-0 z-[80] bg-black/45 backdrop-blur-[2px]" />
        <DialogPrimitive.Content
          ref={ref}
          onCloseAutoFocus={(e) => matchMedia('(pointer: coarse)').matches && e.preventDefault()}
          className={cn(
            'sheet fixed z-[81] bottom-0 sm:bottom-auto w-full max-h-[90dvh] sm:max-h-[85vh] flex flex-col rounded-t-[28px] sm:rounded-3xl bg-bg border border-line shadow-2xl outline-none',
            wide ? 'sm:w-[720px]' : 'sm:w-[440px]',
          )}
        >
          <div className="shrink-0 touch-none sm:touch-auto px-5 pt-2 sm:pt-5 pb-3 cursor-grab sm:cursor-auto" onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
            <div className="sm:hidden mx-auto mb-2.5 h-[5px] w-10 rounded-full bg-fg/20" />
            <div className="flex items-center justify-between gap-3">
              <DialogPrimitive.Title className="text-[19px] font-semibold tracking-tight truncate">{title}</DialogPrimitive.Title>
              <DialogPrimitive.Close asChild>
                <button className="press h-8 w-8 shrink-0 grid place-items-center rounded-full bg-elev text-muted hover:text-fg outline-none focus-visible:ring-2 focus-visible:ring-accent/60" aria-label="Close"><X size={17} strokeWidth={2.4} /></button>
              </DialogPrimitive.Close>
            </div>
          </div>
          <DialogPrimitive.Description className="sr-only">{title}</DialogPrimitive.Description>
          <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-5 pb-[calc(20px+env(safe-area-inset-bottom))]">{children}</div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}

// ---- toasts
type Toast = { id: number; text: string; tone?: 'ok' | 'err' }
const ToastCtx = createContext<(text: string, tone?: 'ok' | 'err') => void>(() => {})
export const useToast = () => useContext(ToastCtx)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const push = useCallback((text: string, tone?: 'ok' | 'err') => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t, { id, text, tone }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 3200)
  }, [])
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed z-[100] left-1/2 -translate-x-1/2 bottom-24 md:bottom-8 flex flex-col items-center gap-2 pointer-events-none">
        <AnimatePresence>
          {toasts.map((t) => (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, y: 12, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 8 }}
              className={cn('glass border border-line rounded-full px-4 py-2.5 text-sm shadow-lg', t.tone === 'err' && 'text-danger')}
            >
              {t.text}
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </ToastCtx.Provider>
  )
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex items-end justify-between gap-4 px-4 md:px-8 pt-[calc(env(safe-area-inset-top)+20px)] md:pt-8 pb-4">
      <div className="min-w-0">
        <h1 className="font-display text-[28px] md:text-[34px] font-bold tracking-tight leading-tight truncate">{title}</h1>
        {subtitle && <div className="text-muted text-[15px] mt-0.5">{subtitle}</div>}
      </div>
      {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
    </div>
  )
}

export function Empty({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="rise flex flex-col items-center justify-center text-center py-24 px-6 text-muted">
      <div className="mb-4 opacity-60">{icon}</div>
      <div className="text-fg text-lg font-semibold mb-1">{title}</div>
      <div className="max-w-sm text-[15px]">{children}</div>
    </div>
  )
}

export function Section({ title, children, desc }: { title: string; desc?: ReactNode; children: ReactNode }) {
  return (
    <section className="mb-8">
      <h2 className="text-[13px] uppercase tracking-wider text-muted font-semibold px-1 mb-2">{title}</h2>
      <div className="rounded-2xl bg-elev border border-line divide-y divide-[var(--line)]">{children}</div>
      {desc && <p className="text-[13px] text-muted px-1 mt-2">{desc}</p>}
    </section>
  )
}

export function Row({ label, hint, children }: { label: ReactNode; hint?: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4 px-4 py-3 min-h-[52px]">
      <div className="min-w-0">
        <div className="text-[15px]">{label}</div>
        {hint && <div className="text-[13px] text-muted">{hint}</div>}
      </div>
      <div className="shrink-0 flex items-center gap-2">{children}</div>
    </div>
  )
}
