import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, Cpu, Database, HardDrive, Pause, Play, RefreshCcw, RotateCcw, ScanFace, Sparkles, Target, Trash } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button, PageHeader, Skeleton } from '../components/ui'
import { useToast } from '../lib/toast'
import { api } from '../lib/api'
import { cn, fmtBytes, fmtDate, fmtDuration } from '../lib/utils'

interface Job { id: number; kind: string; status: string; done: number; total: number; failed: number; error: string | null; created_at: number; finished_at: number | null }
interface Stats {
  images: { total: number; indexed: number; pending: number; failed: number; errors: number; missing: number; trashed: number }
  videos?: number
  video_tools?: { ffmpeg: boolean; ffprobe: boolean }
  faces: { total: number; recognized: number; confirmed: number; auto: number; suggested: number; unrecognized: number }
  people: number
  speed_ips: number
  eta_s: number | null
  system: { cpu_percent: number; mem_percent: number; mem_used: number; mem_total: number; process_rss: number; disk_free: number; disk_total: number }
  thumb_cache_bytes: number
  db_bytes: number
  paused: boolean
  current_job: number | null
  jobs: Job[]
  folders: { id: number; path: string; status: string; image_count: number; last_scan_at: number | null; last_error: string | null }[]
  engine: { models_present: boolean; loaded: boolean; providers: string[] | null; model_id: string; error: string | null }
  thresholds: { mode: string; accept: number; margin: number; suggest: number; calibrated: boolean; auto_enabled: boolean }
  calibration: Record<string, number | string | boolean> | null
}

export default function OverviewPage() {
  const qc = useQueryClient()
  const toast = useToast()
  const q = useQuery({ queryKey: ['stats'], queryFn: () => api.get<Stats>('/api/stats'), refetchInterval: 2000 })
  const s = q.data
  async function act(action: string, msg: string) {
    try {
      await api.post('/api/jobs', { action })
      toast(msg)
      qc.invalidateQueries({ queryKey: ['stats'] })
    } catch (e) {
      toast((e as Error).message, 'err')
    }
  }
  if (!s) return <div className="p-8 space-y-4"><Skeleton className="h-10 w-60" /><Skeleton className="h-40" /></div>
  const pct = s.images.total ? (s.images.indexed / s.images.total) * 100 : 0
  const running = s.jobs.find((j) => j.status === 'running')

  return (
    <div className="pb-16">
      <PageHeader title="Overview" subtitle="Library and AI processing status — all figures are live measurements." />
      <div className="px-4 md:px-8 space-y-6">
        <div className="rounded-3xl bg-elev border border-line p-5 md:p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <div className="text-[13px] text-muted">Face indexing</div>
              <div className="text-[34px] font-bold tracking-tight tabular-nums">{pct.toFixed(1)}%</div>
              <div className="text-[14px] text-muted">
                {s.images.indexed.toLocaleString()} of {s.images.total.toLocaleString()} photos · {s.images.pending.toLocaleString()} remaining
                {s.speed_ips > 0 && ` · ${s.speed_ips.toFixed(1)} photos/s · ETA ${fmtDuration(s.eta_s)}`}
              </div>
              <div className="text-[13px] mt-1">
                {s.paused ? <span className="text-warn">Paused</span> : running ? <span className="text-ok">Running: {running.kind} {running.total ? `(${running.done}/${running.total})` : ''}</span> : <span className="text-muted">Idle</span>}
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="primary" onClick={() => act('start', 'Indexing started')}><Play size={15} />Start</Button>
              {s.paused ? <Button size="sm" onClick={() => act('resume', 'Resumed')}><Play size={15} />Resume</Button> : <Button size="sm" onClick={() => act('pause', 'Paused')}><Pause size={15} />Pause</Button>}
              <Button size="sm" onClick={() => act('cancel', 'Cancelled')}><Ban size={15} />Cancel</Button>
            </div>
          </div>
          <div className="h-2 rounded-full bg-sunken mt-5 overflow-hidden"><div className="h-full bg-accent rounded-full transition-all duration-700" style={{ width: `${pct}%` }} /></div>
          <div className="flex flex-wrap gap-2 mt-5">
            <Button size="sm" variant="ghost" onClick={() => act('rescan', 'Rescan queued')}><RefreshCcw size={15} />Rescan folders</Button>
            <Button size="sm" variant="ghost" onClick={() => act('reprocess_failed', 'Retrying failed images')}><RotateCcw size={15} />Reprocess failed</Button>
            <Button size="sm" variant="ghost" onClick={() => act('recognize', 'Recognition queued')}><ScanFace size={15} />Re-run recognition</Button>
            <Button size="sm" variant="ghost" onClick={() => act('rebuild_clusters', 'Clustering queued')}><Sparkles size={15} />Rebuild face clusters</Button>
            <Button size="sm" variant="ghost" onClick={() => act('recalibrate', 'Calibration queued')}><Target size={15} />Recalibrate recognition</Button>
            <Button size="sm" variant="ghost" onClick={() => act('clear_thumbs', 'Thumbnail cache cleared')}><Trash size={15} />Clear thumbnail cache</Button>
          </div>
        </div>

        <div className="stagger grid grid-cols-2 md:grid-cols-4 gap-3">
          <Tile label="Photos" value={s.images.total} />
          <Tile label="Indexed" value={s.images.indexed} />
          <Tile label="Remaining" value={s.images.pending} />
          <Tile label="Failed / unreadable" value={s.images.failed + s.images.errors} tone={s.images.failed + s.images.errors ? 'warn' : undefined} />
          <Tile label="Videos" value={s.videos ?? 0} hint={s.video_tools && !s.video_tools.ffmpeg ? 'Install ffmpeg for posters' : `${s.faces.total.toLocaleString()} faces detected`} />
          <Tile label="Recognized faces" value={s.faces.recognized} hint={`${s.faces.confirmed} confirmed · ${s.faces.auto} auto`} />
          <Tile label="Unrecognized faces" value={s.faces.unrecognized} hint={`${s.faces.suggested} suggested`} />
          <Tile label="Named people" value={s.people} />
        </div>

        <div className="stagger grid md:grid-cols-2 gap-3">
          <Card title="System" icon={<Cpu size={16} />}>
            <Meter label="CPU" pct={s.system.cpu_percent} text={`${s.system.cpu_percent.toFixed(0)}%`} />
            <Meter label="Memory" pct={s.system.mem_percent} text={`${fmtBytes(s.system.mem_used)} / ${fmtBytes(s.system.mem_total)}`} />
            <Meter label="Disk (app data volume)" pct={100 - (s.system.disk_free / s.system.disk_total) * 100} text={`${fmtBytes(s.system.disk_free)} free`} />
            <KV k="Server process memory" v={fmtBytes(s.system.process_rss)} />
          </Card>
          <Card title="Storage" icon={<Database size={16} />}>
            <KV k="Thumbnail cache" v={fmtBytes(s.thumb_cache_bytes)} />
            <KV k="Database" v={fmtBytes(s.db_bytes)} />
            <KV k="Missing files (kept)" v={s.images.missing.toLocaleString()} />
            <KV k="In app Trash" v={s.images.trashed.toLocaleString()} />
          </Card>
          <Card title="Recognition" icon={<ScanFace size={16} />}>
            <KV k="Model" v={s.engine.model_id} />
            <KV k="Models installed" v={s.engine.models_present ? 'Yes' : 'No — run scripts/download_models.py'} />
            <KV k="Execution provider" v={s.engine.providers?.[0]?.replace('ExecutionProvider', '') ?? 'loads on first use'} />
            <KV k="Mode" v={s.thresholds.mode} />
            <KV k="Thresholds" v={`accept ${s.thresholds.accept.toFixed(2)} · margin ${s.thresholds.margin.toFixed(2)} · suggest ${s.thresholds.suggest.toFixed(2)}`} />
            <KV k="Calibration" v={s.calibration ? `from ${s.calibration.people} people, ${s.calibration.n_impostor} impostor pairs` : 'Not calibrated — accuracy unvalidated'} />
            <KV k="Automatic assignment" v={s.thresholds.auto_enabled ? 'On' : 'Off (suggestions only)'} />
            {s.engine.error && <div className="text-danger text-[13px] px-4 pb-3">{s.engine.error}</div>}
          </Card>
          <Card title="Folders" icon={<HardDrive size={16} />}>
            {s.folders.length === 0 && <div className="px-4 py-3 text-muted text-[14px]">No folders configured.</div>}
            {s.folders.map((f) => (
              <div key={f.id} className="px-4 py-2.5 text-[14px]">
                <div className="flex justify-between gap-3"><span className="truncate">{f.path}</span><span className={cn('shrink-0', f.status === 'online' ? 'text-ok' : 'text-warn')}>{f.status}</span></div>
                <div className="text-[12px] text-muted">{f.image_count.toLocaleString()} photos · last scan {fmtDate(f.last_scan_at, { dateStyle: 'short', timeStyle: 'short' })}{f.last_error ? ` · ${f.last_error}` : ''}</div>
              </div>
            ))}
          </Card>
        </div>

        <Card title="Recent jobs">
          {s.jobs.length === 0 && <div className="px-4 py-3 text-muted text-[14px]">No jobs yet.</div>}
          {s.jobs.map((j) => (
            <div key={j.id} className="px-4 py-2.5 flex items-center justify-between gap-3 text-[14px]">
              <span className="capitalize">{j.kind}</span>
              <span className="text-muted text-[13px] flex-1 truncate">{j.total ? `${j.done}/${j.total}` : ''}{j.failed ? ` · ${j.failed} failed` : ''}{j.error ? ` · ${j.error}` : ''}</span>
              <span className={cn('text-[13px]', j.status === 'done' ? 'text-ok' : j.status === 'failed' ? 'text-danger' : j.status === 'running' ? 'text-accent' : 'text-muted')}>{j.status}</span>
              <span className="text-[12px] text-faint hidden sm:block">{fmtDate(j.created_at, { timeStyle: 'short', dateStyle: 'short' })}</span>
            </div>
          ))}
        </Card>
      </div>
    </div>
  )
}

function Tile({ label, value, hint, tone }: { label: string; value: number; hint?: string; tone?: 'warn' }) {
  return (
    <div className="rounded-2xl bg-elev border border-line p-4">
      <div className={cn('text-[26px] font-semibold tracking-tight tabular-nums', tone === 'warn' && 'text-warn')}>{value.toLocaleString()}</div>
      <div className="text-[13px] text-muted">{label}</div>
      {hint && <div className="text-[12px] text-faint mt-0.5">{hint}</div>}
    </div>
  )
}
function Card({ title, icon, children }: { title: string; icon?: ReactNode; children: ReactNode }) {
  return (
    <div className="rounded-2xl bg-elev border border-line">
      <div className="flex items-center gap-2 px-4 pt-3.5 pb-1 text-[13px] font-semibold uppercase tracking-wider text-muted">{icon}{title}</div>
      <div className="divide-y divide-[var(--line)]">{children}</div>
    </div>
  )
}
function KV({ k, v }: { k: string; v: ReactNode }) {
  return <div className="flex justify-between gap-4 px-4 py-2.5 text-[14px]"><span className="text-muted">{k}</span><span className="text-right">{v}</span></div>
}
function Meter({ label, pct, text }: { label: string; pct: number; text: string }) {
  return (
    <div className="px-4 py-2.5 text-[14px]">
      <div className="flex justify-between"><span className="text-muted">{label}</span><span className="tabular-nums">{text}</span></div>
      <div className="h-1.5 rounded-full bg-sunken mt-1.5 overflow-hidden"><div className={cn('h-full rounded-full', pct > 85 ? 'bg-danger' : 'bg-accent')} style={{ width: `${Math.min(100, pct)}%` }} /></div>
    </div>
  )
}
