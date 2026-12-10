import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, FolderPlus, HardDrive, RefreshCcw, ShieldCheck, Trash2, WifiOff } from 'lucide-react'
import { useState } from 'react'
import FolderPicker from '../components/FolderPicker'
import { Button, Dialog, Input, PageHeader, Row, Section, Switch } from '../components/ui'
import { useToast } from '../lib/toast'
import { api, discoveryOptions, setCsrf, type Folder } from '../lib/api'
import { useTheme, type Theme } from '../lib/theme'
import { cn, fmtBytes, fmtDate } from '../lib/utils'

interface Net {
  port: number; lan_enabled: boolean; https_enabled: boolean; lan_active: boolean; bind: string; local_url: string
  lan_ips: string[]; lan_urls: string[]; mdns_url: string | null; qr_svg: string | null
  cert: { dns?: string[]; ips?: string[]; expires?: number }; ca_exists: boolean; cert_covers_ip: boolean; blocker: string | null
}
interface SettingsResp {
  settings: Record<string, unknown> & {
    recognition_mode: string; auto_assign: boolean; det_threshold: number; det_input_size: number; min_face_px: number
    ai_provider: string; max_workers: number; thumb_quality: number; cache_limit_mb: number; scan_interval_min: number
    calibration: null | Record<string, number>
  }
  network: Net
}

export default function SettingsPage() {
  const q = useQuery({ queryKey: ['settings'], queryFn: () => api.get<SettingsResp>('/api/settings') })
  const options = useQuery({ queryKey: ['discovery-options'], queryFn: discoveryOptions })
  const qc = useQueryClient()
  const toast = useToast()
  const [theme, setTheme] = useTheme()
  const s = q.data?.settings

  async function patch(body: Record<string, unknown>) {
    try {
      await api.patch('/api/settings', body)
      qc.invalidateQueries({ queryKey: ['settings'] })
      toast('Saved')
    } catch (e) {
      toast((e as Error).message, 'err')
    }
  }
  const sel = 'h-9 rounded-lg bg-bg border border-line px-2 text-[14px] outline-none'

  return (
    <div className="pb-20">
      <PageHeader title="Settings" />
      <div className="stagger px-4 md:px-8 max-w-3xl">
        <Section title="Privacy" desc="Original photos are never modified. Local search, maps, memories and editing run on your Mac.">
          <Row label="Claude text features" hint="Only the query text or approved album metadata is sent to Claude.">
            <span className="text-sm text-muted">{options.data ? (options.data.claude ? 'Available on request' : 'Off') : '—'}</span>
          </Row>
          <Row label="ChatGPT photo export" hint="Enable with RG_CHATGPT_EXPORT=1 on the Mac and restart.">
            <span className="text-sm text-muted">{options.data ? (options.data.chatgpt_export ? 'Available on request' : 'Off') : '—'}</span>
          </Row>
        </Section>
        <FoldersSection />
        <AndroidSection />

        <Section title="Appearance">
          <Row label="Theme">
            <div className="inline-flex rounded-full bg-bg border border-line p-0.5">
              {(['system', 'light', 'dark', 'oled'] as Theme[]).map((t) => (
                <button key={t} onClick={() => setTheme(t)} className={cn('h-8 px-3 rounded-full text-[13px] capitalize', theme === t ? 'bg-fg text-bg' : 'text-muted')}>{t === 'oled' ? 'Black' : t}</button>
              ))}
            </div>
          </Row>
        </Section>

        {s && (
          <>
            <Section
              title="Face recognition"
              desc={
                <>
                  Strict is the default: wrong matches are worse than unnamed faces. Automatic assignment stays off until recognition has been calibrated on your own confirmed labels (needs ≥2 people with ≥4 confirmed faces) — until then every match is only a suggestion.
                  {s.calibration && ` Last calibration: ${s.calibration.people} people, ${s.calibration.n_genuine} genuine / ${s.calibration.n_impostor} impostor comparisons, strict threshold ${s.calibration.strict_threshold}.`}
                </>
              }
            >
              <Row label="Recognition mode" hint={s.recognition_mode === 'strict' ? 'Highest precision' : s.recognition_mode === 'balanced' ? 'More matches, slightly more risk' : 'Never assign automatically'}>
                <select className={sel} value={s.recognition_mode} onChange={(e) => patch({ recognition_mode: e.target.value })}>
                  <option value="strict">Strict</option><option value="balanced">Balanced</option><option value="manual">Manual review only</option>
                </select>
              </Row>
              <Row label="Automatic assignment" hint={s.calibration ? 'Confident matches are applied without review' : 'Available after calibration (Overview → Recalibrate)'}>
                <Switch checked={s.auto_assign} disabled={!s.calibration} onChange={(v) => patch({ auto_assign: v })} />
              </Row>
              <Row label="Face detection sensitivity" hint="Lower finds more (and more false) faces. Applies to newly processed photos.">
                <select className={sel} value={s.det_threshold} onChange={(e) => patch({ det_threshold: Number(e.target.value) })}>
                  <option value={0.4}>High (0.40)</option><option value={0.5}>Normal (0.50)</option><option value={0.6}>Low (0.60)</option><option value={0.7}>Very low (0.70)</option>
                </select>
              </Row>
              <Row label="Detector resolution" hint="640 px checks promising group photos again at 1280 px. A higher setting applies that resolution to every photo.">
                <select className={sel} value={s.det_input_size} onChange={(e) => patch({ det_input_size: Number(e.target.value) })}>
                  {[480, 640, 800, 960, 1280].map((v) => <option key={v} value={v}>{v}px</option>)}
                </select>
              </Row>
              <Row label="Minimum face size">
                <select className={sel} value={s.min_face_px} onChange={(e) => patch({ min_face_px: Number(e.target.value) })}>
                  {[16, 24, 32, 48, 64].map((v) => <option key={v} value={v}>{v}px</option>)}
                </select>
              </Row>
            </Section>

            <Section title="Processing & cache">
              <Row label="AI accelerator" hint="CoreML uses the Apple Neural Engine/GPU; CPU is the fallback.">
                <select className={sel} value={s.ai_provider} onChange={(e) => patch({ ai_provider: e.target.value })}>
                  <option value="auto">Automatic (CoreML)</option><option value="coreml">CoreML</option><option value="cpu">CPU only</option>
                </select>
              </Row>
              <Row label="Scanning workers" hint="Parallel decode/thumbnail threads">
                <select className={sel} value={s.max_workers} onChange={(e) => patch({ max_workers: Number(e.target.value) })}>
                  {[1, 2, 3, 4, 6].map((v) => <option key={v} value={v}>{v}</option>)}
                </select>
              </Row>
              <Row label="Thumbnail quality">
                <select className={sel} value={s.thumb_quality} onChange={(e) => patch({ thumb_quality: Number(e.target.value) })}>
                  {[60, 70, 80, 90].map((v) => <option key={v} value={v}>{v}</option>)}
                </select>
              </Row>
              <Row label="Thumbnail cache limit">
                <select className={sel} value={s.cache_limit_mb} onChange={(e) => patch({ cache_limit_mb: Number(e.target.value) })}>
                  {[1024, 2048, 4096, 8192, 16384, 32768].map((v) => <option key={v} value={v}>{fmtBytes(v * 1024 * 1024)}</option>)}
                </select>
              </Row>
              <Row label="Check folders for changes" hint="Detects new photos and reconnected drives">
                <select className={sel} value={s.scan_interval_min} onChange={(e) => patch({ scan_interval_min: Number(e.target.value) })}>
                  <option value={0}>Manually</option><option value={5}>Every 5 min</option><option value={10}>Every 10 min</option><option value={30}>Every 30 min</option><option value={60}>Hourly</option>
                </select>
              </Row>
            </Section>
            <NetworkSection net={q.data!.network} />
          </>
        )}
        <SecuritySection />
        <DataSection />
        <AuditSection />
      </div>
    </div>
  )
}

function FoldersSection() {
  const qc = useQueryClient()
  const toast = useToast()
  const q = useQuery({ queryKey: ['folders'], queryFn: () => api.get<{ folders: Folder[]; can_edit: boolean }>('/api/folders'), refetchInterval: 5000 })
  const [excl, setExcl] = useState<Record<number, string>>({})
  const [removing, setRemoving] = useState<Folder | null>(null)
  const [picking, setPicking] = useState(false)
  const canEdit = q.data?.can_edit
  return (
    <Section title="Library folders" desc={canEdit ? 'Originals are read in place and never modified. External drives may be unplugged at any time — their photos are kept and resync when reconnected.' : 'Folders can only be added or removed on the Mac itself (open the app in a browser on the Mac).'}>
      {q.data?.folders.map((f) => (
        <div key={f.id} className="px-4 py-3">
          <div className="flex items-center gap-3">
            <HardDrive size={18} className="text-muted shrink-0" />
            <div className="min-w-0 flex-1">
              <div className="text-[15px] font-medium truncate">{f.label || f.path}</div>
              <div className="text-[12px] text-muted truncate" title={f.path}>{f.path}</div>
              <div className="text-[12px] text-muted">
                {f.image_count.toLocaleString()} photos · <span className={f.status === 'online' ? 'text-ok' : 'text-warn'}>{f.status}</span>
                {f.last_scan_at && ` · scanned ${fmtDate(f.last_scan_at, { dateStyle: 'short', timeStyle: 'short' })}`}
              </div>
              {!f.available && <div className="text-[12px] text-warn flex items-center gap-1"><WifiOff size={12} />Not connected — records preserved</div>}
            </div>
            <Button size="icon" variant="ghost" title="Rescan" onClick={() => api.post('/api/folders/rescan', { folder_ids: [f.id] }).then(() => toast('Rescan queued'))}><RefreshCcw size={16} /></Button>
            {canEdit && <Button size="icon" variant="ghost" title="Remove" onClick={() => setRemoving(f)}><Trash2 size={16} /></Button>}
          </div>
          {canEdit && (
            <div className="flex gap-2 mt-2 ml-7">
              <Input className="h-9 text-[13px]" placeholder="Excluded sub-folders, comma separated (e.g. Screenshots, WhatsApp/Sent)" value={excl[f.id] ?? f.excluded.join(', ')} onChange={(e) => setExcl({ ...excl, [f.id]: e.target.value })} />
              <Button size="sm" onClick={async () => { await api.patch(`/api/folders/${f.id}`, { excluded: (excl[f.id] ?? '').split(',').map((x) => x.trim()).filter(Boolean) }); toast('Exclusions saved — rescan to apply'); qc.invalidateQueries({ queryKey: ['folders'] }) }}>Save</Button>
            </div>
          )}
        </div>
      ))}
      {canEdit && (
        <button onClick={() => setPicking(true)} className="w-full flex items-center gap-3 px-4 py-3 text-accent text-[15px] font-medium hover:bg-bg/60 rounded-b-2xl">
          <FolderPlus size={18} />Add folder or drive…
        </button>
      )}
      {q.data && !q.data.folders.length && !canEdit && <div className="px-4 py-3 text-[14px] text-muted">No folders yet.</div>}
      <FolderPicker open={picking} onOpenChange={setPicking} />
      <Dialog open={!!removing} onOpenChange={(o) => !o && setRemoving(null)} title="Stop tracking this folder?">
        <p className="text-muted text-[15px] mb-2 break-all">{removing?.path}</p>
        <p className="text-[15px] mb-5">Removes its photos from the app, including detected faces and labels on those photos. <b>Files on disk are not touched.</b></p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setRemoving(null)}>Cancel</Button>
          <Button variant="danger" onClick={async () => { await api.del(`/api/folders/${removing!.id}`); setRemoving(null); qc.invalidateQueries(); toast('Folder removed') }}>Remove</Button>
        </div>
      </Dialog>
    </Section>
  )
}

/** Download link for the Android app built on the Mac (android/build_apk.sh). Hidden inside the app itself. */
function AndroidSection() {
  const inApp = navigator.userAgent.includes('; wv)')
  const q = useQuery({ queryKey: ['android-app'], queryFn: () => api.get<{ available: boolean; size?: number; built_at?: number }>('/api/system/android'), enabled: !inApp })
  if (inApp || !q.data) return null
  const isAndroid = /Android/i.test(navigator.userAgent)
  return (
    <Section
      title="Android app"
      desc={q.data.available
        ? 'Opens full-screen like a normal app and trusts only this gallery’s certificate. Android will ask you to allow installing from your browser or Files app, once.'
        : <>Not built yet. On the Mac run <code className="text-fg">./android/build_apk.sh</code> in the project folder, then come back here.</>}
    >
      <Row label="Rudra Gallery for Android" hint={q.data.available ? `${fmtBytes(q.data.size)} · built ${fmtDate(q.data.built_at)}${isAndroid ? '' : ' · open this page on your Android phone'}` : 'Android 10 or newer'}>
        {q.data.available && (
          <a href="/api/system/android/RudraGallery.apk" download className="press inline-flex items-center gap-1.5 h-9 px-4 rounded-full bg-accent text-accent-fg text-[14px] font-medium">
            <Download size={15} />Get app
          </a>
        )}
      </Row>
    </Section>
  )
}

function NetworkSection({ net }: { net: Net }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [port, setPort] = useState(String(net.port))
  async function put(body: Record<string, unknown>) {
    try {
      await api.put('/api/system/network', body)
      toast('Saved — restart the server to apply (./restart.sh)')
      qc.invalidateQueries({ queryKey: ['settings'] })
    } catch (e) {
      toast((e as Error).message, 'err')
    }
  }
  return (
    <Section
      title="Wi-Fi access from phone & tablet"
      desc="Photos only leave the Mac over encrypted HTTPS with a certificate from your own local authority. Nothing is exposed to the internet — no port forwarding, UPnP or tunnels. Changes apply after ./restart.sh."
    >
      {net.lan_active ? (
        <div className="px-4 py-4 flex flex-col sm:flex-row gap-5 items-center">
          {net.qr_svg && <div className="bg-white p-2 rounded-xl w-40 h-40 shrink-0 [&_svg]:w-full [&_svg]:h-full" dangerouslySetInnerHTML={{ __html: net.qr_svg }} />}
          <div className="text-[14px] space-y-1 min-w-0">
            <div className="font-medium">Scan with your phone camera</div>
            {net.lan_urls.map((u) => <div key={u} className="font-mono text-[13px] break-all">{u}</div>)}
            {net.mdns_url && <div className="font-mono text-[13px] text-muted break-all">{net.mdns_url}</div>}
            {!net.cert_covers_ip && <div className="text-warn text-[13px]">Your Mac’s IP changed since the certificate was made — regenerate it below.</div>}
          </div>
        </div>
      ) : (
        <div className="px-4 py-3 text-[14px] text-muted flex gap-2"><ShieldCheck size={18} className="shrink-0 text-accent" />{net.blocker}</div>
      )}
      <Row label="1 · HTTPS certificate" hint={net.cert?.expires ? `Valid for ${[...(net.cert.ips ?? []), ...(net.cert.dns ?? [])].join(', ')} until ${fmtDate(net.cert.expires)}` : 'Creates a private CA on this Mac and a server certificate'}>
        <Button size="sm" onClick={() => api.post('/api/system/https/generate').then(() => { toast('Certificate generated'); qc.invalidateQueries({ queryKey: ['settings'] }) }).catch((e) => toast(e.message, 'err'))}>{net.cert?.expires ? 'Regenerate' : 'Generate'}</Button>
      </Row>
      {net.ca_exists && (
        <Row label="2 · Install the CA on your phone" hint="AirDrop this file to your iPhone, install the profile, then enable it in Settings › General › About › Certificate Trust Settings. See README for Android.">
          <a href="/api/system/https/ca.pem" download><Button size="sm"><Download size={15} />rootCA.pem</Button></a>
        </Row>
      )}
      <Row label="3 · Use HTTPS"><Switch checked={net.https_enabled} onChange={(v) => put({ https_enabled: v })} /></Row>
      <Row label="4 · Allow Wi-Fi devices" hint="Listens on your local network (requires HTTPS)"><Switch checked={net.lan_enabled} disabled={!net.https_enabled} onChange={(v) => put({ lan_enabled: v })} /></Row>
      <Row label="Port">
        <Input className="w-24 h-9" value={port} onChange={(e) => setPort(e.target.value.replace(/\D/g, ''))} />
        <Button size="sm" onClick={() => put({ port: Number(port) })}>Save</Button>
      </Row>
    </Section>
  )
}

function SecuritySection() {
  const toast = useToast()
  const [cur, setCur] = useState('')
  const [next, setNext] = useState('')
  async function change() {
    try {
      const r = await api.post<{ csrf: string }>('/api/auth/password', { current: cur, new: next })
      setCsrf(r.csrf)
      setCur('')
      setNext('')
      toast('Password changed — other devices were signed out')
    } catch (e) {
      toast((e as Error).message, 'err')
    }
  }
  return (
    <Section title="Password" desc="Changing the password signs out every other device.">
      <div className="px-4 py-3 grid sm:grid-cols-[1fr_1fr_auto] gap-2">
        <Input type="password" placeholder="Current password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} />
        <Input type="password" placeholder="New password (10+ chars)" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
        <Button variant="primary" disabled={!cur || next.length < 10} onClick={change}>Change</Button>
      </div>
    </Section>
  )
}

function DataSection() {
  const qc = useQueryClient()
  const toast = useToast()
  const b = useQuery({ queryKey: ['backups'], queryFn: () => api.get<{ backups: { name: string; size: number; created: number }[]; dir: string }>('/api/system/backups') })
  const [restore, setRestore] = useState<string | null>(null)
  const [purge, setPurge] = useState(false)
  const [phrase, setPhrase] = useState('')
  return (
    <Section title="Data, backup & privacy" desc={<>Backups contain face data (biometric) and are stored privately in {b.data?.dir}. Deleting face data does not remove older backups — delete those files manually if needed.</>}>
      <Row label="Back up database now" hint="Consistent online SQLite backup">
        <Button size="sm" onClick={() => api.post('/api/system/backup').then(() => { toast('Backup created'); b.refetch() })}>Back up</Button>
      </Row>
      {b.data?.backups.slice(0, 6).map((x) => (
        <Row key={x.name} label={<span className="font-mono text-[13px]">{x.name}</span>} hint={`${fmtBytes(x.size)} · ${fmtDate(x.created, { dateStyle: 'medium', timeStyle: 'short' })}`}>
          <Button size="sm" variant="ghost" onClick={() => setRestore(x.name)}>Restore…</Button>
        </Row>
      ))}
      <Row label="Export people labels & metadata" hint="JSON — names, confirmed labels, albums, tags, favourites. No face embeddings.">
        <a href="/api/system/export" download><Button size="sm"><Download size={15} />Export</Button></a>
      </Row>
      <Row label={<span className="text-danger">Delete all face data</span>} hint="Removes detections, embeddings, people and labels. Photos are untouched.">
        <Button size="sm" variant="danger" onClick={() => setPurge(true)}>Delete…</Button>
      </Row>
      <Dialog open={!!restore} onOpenChange={(o) => !o && setRestore(null)} title="Restore backup?">
        <p className="text-[15px] mb-5">The current database is backed up first, then replaced by <span className="font-mono">{restore}</span>. Only available on the Mac itself.</p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setRestore(null)}>Cancel</Button>
          <Button variant="danger" onClick={async () => { try { await api.post('/api/system/restore', { name: restore }); toast('Restored'); qc.invalidateQueries() } catch (e) { toast((e as Error).message, 'err') } setRestore(null) }}>Restore</Button>
        </div>
      </Dialog>
      <Dialog open={purge} onOpenChange={setPurge} title="Delete all face data?">
        <p className="text-[15px] mb-3">This permanently deletes every detected face, embedding, person profile, confirmation and rejection. It cannot be undone. Indexing is paused afterwards.</p>
        <p className="text-[14px] text-muted mb-2">Type <b>DELETE FACE DATA</b> to confirm.</p>
        <Input value={phrase} onChange={(e) => setPhrase(e.target.value)} />
        <div className="flex justify-end gap-2 mt-4">
          <Button variant="ghost" onClick={() => setPurge(false)}>Cancel</Button>
          <Button variant="danger" disabled={phrase !== 'DELETE FACE DATA'} onClick={async () => { try { await api.post('/api/system/purge-faces', { confirm: phrase }); toast('Face data deleted'); qc.invalidateQueries() } catch (e) { toast((e as Error).message, 'err') } setPurge(false); setPhrase('') }}>Delete permanently</Button>
        </div>
      </Dialog>
    </Section>
  )
}

function AuditSection() {
  const [open, setOpen] = useState(false)
  const q = useQuery({ queryKey: ['audit'], queryFn: () => api.get<{ entries: { id: number; ts: number; action: string; target: string | null; ip: string | null }[] }>('/api/audit?limit=200'), enabled: open })
  return (
    <Section title="Audit log">
      <Row label="Sign-ins, deletions, exports and other sensitive actions"><Button size="sm" onClick={() => setOpen((v) => !v)}>{open ? 'Hide' : 'Show'}</Button></Row>
      {open && (
        <div className="max-h-80 overflow-auto">
          {q.data?.entries.map((e) => (
            <div key={e.id} className="px-4 py-2 text-[13px] flex gap-3">
              <span className="text-muted w-36 shrink-0">{fmtDate(e.ts, { dateStyle: 'short', timeStyle: 'medium' })}</span>
              <span className="font-medium">{e.action}</span>
              <span className="text-muted truncate flex-1">{e.target}</span>
              <span className="text-faint">{e.ip}</span>
            </div>
          ))}
        </div>
      )}
    </Section>
  )
}
