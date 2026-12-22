// Typed client for the Voice Clone API (/api/*).

export interface SettingSpec {
  key: string
  label: string
  type: 'float' | 'int'
  min: number
  max: number
  step: number
  default: number | null
  description: string
}

export interface Engine {
  name: string
  label: string
  sample_rate: number
  watermarked: boolean
  languages: { code: string; name: string }[]
  settings: SettingSpec[]
  state: string
  chunk_chars?: number
  loaded?: boolean
}

export interface EnginesResponse {
  voice_languages: { code: string; name: string; can_generate: boolean }[]
  default: string
  max_text_chars: number
  long_text_max_chars?: number
  items: Engine[]
}

export interface Health {
  status: string
  version: string
  device: { type: string; gpu_name: string | null; vram_gb: number | null }
  engine: { name: string; label: string; watermarked: boolean }
  model_state: 'loading' | 'ready' | 'error'
  switching?: boolean
  switching_to?: string | null
  model_error: string | null
  model_load_seconds: number | null
  queue_size: number
  max_text_chars: number
  data_dir: string
  consent_notice: string
}

export interface Voice {
  id: number
  name: string
  description: string
  language: string
  languages: string[]
  duration_sec: number
  sample_rate: number
  consent_confirmed: boolean
  consent_note: string
  created_at: string
  updated_at: string
  audio_url: string
  warnings?: string[]
}

export type JobStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'

export interface Job {
  job_id: number
  status: JobStatus
  position: number | null
  gen_time_sec: number | null
  duration_sec: number | null
  error: string | null
  audio_url: string | null
  engine?: string
  long_mode?: boolean
  chunks_total?: number | null
  chunks_done?: number | null
  cancelling?: boolean
}

export interface Generation extends Job {
  id: number
  voice_id: number
  voice_name: string | null
  text: string
  language: string
  engine: string
  settings: Record<string, number>
  created_at: string
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
  pages: number
}

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, init)
  } catch {
    throw new ApiError('Cannot reach the Voice Clone server. Check that it is running.', 0)
  }
  if (!res.ok) {
    let message = `Request failed (${res.status}).`
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') message = body.detail
    } catch {
      /* not JSON */
    }
    throw new ApiError(message, res.status)
  }
  return res.json() as Promise<T>
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export interface VoiceForm {
  name?: string
  language?: string
  description?: string
  consent_note?: string
  consent_confirmed?: boolean
  file?: Blob
  fileName?: string
}

function voiceFormData(f: VoiceForm): FormData {
  const fd = new FormData()
  if (f.name !== undefined) fd.append('name', f.name)
  if (f.language !== undefined) fd.append('language', f.language)
  if (f.description !== undefined) fd.append('description', f.description)
  if (f.consent_note !== undefined) fd.append('consent_note', f.consent_note)
  if (f.consent_confirmed !== undefined) fd.append('consent_confirmed', String(f.consent_confirmed))
  if (f.file) fd.append('file', f.file, f.fileName || 'recording.webm')
  return fd
}

export const api = {
  health: () => req<Health>('/api/health'),
  engines: () => req<EnginesResponse>('/api/engines'),

  voices: (q = '') => req<{ items: Voice[]; total: number }>(`/api/voices${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  createVoice: (f: VoiceForm) => req<Voice>('/api/voices', { method: 'POST', body: voiceFormData(f) }),
  updateVoice: (id: number, f: VoiceForm) =>
    req<Voice>(`/api/voices/${id}`, { method: 'PATCH', body: voiceFormData(f) }),
  deleteVoice: (id: number) => req<{ ok: boolean; message: string }>(`/api/voices/${id}`, { method: 'DELETE' }),

  generate: (body: { voice_id: number; text: string; language: string; engine?: string; long_mode?: boolean; settings: Record<string, number> }) =>
    req<{ job_id: number; status: JobStatus; position: number }>('/api/generate', json('POST', body)),
  job: (id: number) => req<Job>(`/api/jobs/${id}`),
  cancelJob: (id: number) => req<{ ok: boolean; message: string }>(`/api/jobs/${id}/cancel`, { method: 'POST' }),
  generation: (id: number) => req<Generation>(`/api/generations/${id}`),
  generations: (p: { page: number; page_size: number; voice_id?: number | null; q?: string }) => {
    const qs = new URLSearchParams({ page: String(p.page), page_size: String(p.page_size) })
    if (p.voice_id) qs.set('voice_id', String(p.voice_id))
    if (p.q) qs.set('q', p.q)
    return req<Page<Generation>>(`/api/generations?${qs}`)
  },
  deleteGeneration: (id: number) =>
    req<{ ok: boolean; message: string }>(`/api/generations/${id}`, { method: 'DELETE' }),

  openFolder: (target: 'outputs' | 'data' | 'logs') =>
    req<{ ok: boolean; path: string }>('/api/system/open-folder', json('POST', { target })),
}

// --- small formatters ---------------------------------------------------------
export function fmtSeconds(sec: number | null | undefined): string {
  if (sec == null) return '-'
  if (sec < 60) return `${sec.toFixed(1)} s`
  const m = Math.floor(sec / 60)
  const s = Math.round(sec % 60)
  return `${m}:${String(s).padStart(2, '0')} min`
}

export function fmtClock(sec: number): string {
  const s = Math.max(0, Math.floor(sec))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export function fmtDate(iso: string): string {
  const d = new Date(iso)
  return d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
}

/** 'en' -> 'English', 'en,bn' -> 'English + Bangla' */
export function languageName(engines: EnginesResponse | undefined, code: string): string {
  return code
    .split(',')
    .filter(Boolean)
    .map((c) => engines?.voice_languages?.find((l) => l.code === c)?.name ?? c.toUpperCase())
    .join(' + ')
}
