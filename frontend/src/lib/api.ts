// Typed API client. Same-origin, cookie session + CSRF header for mutations.

let csrfToken: string | null = null
let onUnauthorized: (() => void) | null = null

export function setCsrf(t: string | null) {
  csrfToken = t
}
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(method: string, url: string, body?: unknown, binary = false): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['content-type'] = 'application/json'
  if (method !== 'GET' && csrfToken) headers['x-csrf-token'] = csrfToken
  const res = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'same-origin',
  })
  if (res.status === 401 && !url.startsWith('/api/auth/')) onUnauthorized?.()
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, msg)
  }
  const ct = res.headers.get('content-type') || ''
  return (binary ? res.blob() : ct.includes('application/json') ? res.json() : res.text()) as Promise<T>
}

export const api = {
  get: <T>(url: string) => request<T>('GET', url),
  post: <T>(url: string, body?: unknown) => request<T>('POST', url, body ?? {}),
  postBlob: (url: string, body: unknown) => request<Blob>('POST', url, body, true),
  patch: <T>(url: string, body: unknown) => request<T>('PATCH', url, body),
  put: <T>(url: string, body: unknown) => request<T>('PUT', url, body),
  del: <T>(url: string) => request<T>('DELETE', url),
}

export function discoveryOptions() {
  return api.get<{ claude: boolean; chatgpt_export: boolean; semantic: boolean }>('/api/discovery/options')
}

export function qs(params: Record<string, string | number | boolean | undefined | null | (string | number)[]>) {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '' || v === false) continue
    if (Array.isArray(v)) {
      if (v.length) p.set(k, v.join(','))
    } else p.set(k, v === true ? '1' : String(v))
  }
  const s = p.toString()
  return s ? `?${s}` : ''
}

export const thumbUrl = (id: number, size: 's' | 'm' | 'l', v?: string) =>
  `/api/images/${id}/thumb/${size}${v ? `?v=${encodeURIComponent(v)}` : ''}`
export const faceUrl = (id: number) => `/api/faces/${id}/crop`
export const streamUrl = (id: number) => `/api/images/${id}/stream`
export const originalUrl = (id: number, opts: { download?: boolean; display?: boolean } = {}) =>
  `/api/images/${id}/original${qs({ download: opts.download, display: opts.display })}`

// ---- types
export interface ImageItem {
  id: number
  w: number
  h: number
  taken_at: number
  added_at: number
  filename: string
  size: number
  favorite: boolean
  faces: number
  v: string
  ext: string
  kind?: 'image' | 'video'
  duration?: number | null
  distance?: number
}
export interface Page {
  items: ImageItem[]
  next_cursor: string | null
  total?: number
}
export interface FaceInfo {
  id: number
  box: [number, number, number, number]
  quality: number
  det_score: number
  person_id: number | null
  person_name: string | null
  state: 'confirmed' | 'auto' | 'suggested' | null
  score: number | null
  cluster_id: number | null
}
export interface ImageDetail {
  id: number
  filename: string
  folder: string
  folder_id: number
  rel_path: string
  rel_dir: string
  path: string
  size: number
  w: number
  h: number
  ext: string
  taken_at: number
  taken_source: string
  added_at: number
  camera_make: string | null
  camera_model: string | null
  exif: Record<string, unknown>
  sha256: string
  favorite: boolean
  rotation: number
  trashed: boolean
  face_status: string
  face_error: string | null
  online: boolean
  v: string
  web_safe: boolean
  faces: FaceInfo[]
  albums: { id: number; name: string }[]
  tags: string[]
  kind?: 'image' | 'video'
  duration?: number | null
  video_codec?: string | null
  poster_status?: 'ok' | 'no_ffmpeg' | 'failed' | null
}
export interface Person {
  id: number
  name: string
  hidden: number
  cover: number | null
  photos: number
  confirmed: number
  auto: number
  suggested: number
  review: 'pending' | 'ok'
  notes: string
}
export interface Album {
  id: number
  name: string
  description: string
  n: number
  cover: number | null
  updated_at: number
}
export interface Folder {
  id: number
  path: string
  label: string
  enabled: number
  excluded: string[]
  status: string
  last_scan_at: number | null
  last_error: string | null
  image_count: number
  available: boolean
}
