// "Add voice" / "Replace clip" dialog (Upload or Record) and the "Edit voice" dialog.
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, FileAudio, Mic, RotateCcw, Square, TriangleAlert, Upload } from 'lucide-react'
import { api, fmtClock, type Voice } from '../api'
import { usePrefs } from '../prefs'
import { Dialog, useToast } from './ui'

const MAX_RECORD_SECONDS = 20
const ACCEPT = '.mp3,.wav,.m4a,.ogg,.webm'
const ALLOWED = ['mp3', 'wav', 'm4a', 'ogg', 'webm']
type ScriptLang = 'en' | 'bn'
/** Text to read while recording. Each one takes about 15 to 20 seconds at a normal speed. */
const SCRIPTS: Record<ScriptLang, { label: string; text: string }> = {
  en: {
    label: 'English',
    text:
      'Hello, this is my voice. I am reading this short paragraph in a calm and natural way, at my normal speed. ' +
      'The weather is nice today, and I am happy to try this voice clone app. One, two, three, four, five. ' +
      'Thank you for listening to me.',
  },
  bn: {
    label: 'Bangla',
    text:
      'হ্যালো, এটা আমার কণ্ঠ। আমি শান্তভাবে, স্বাভাবিক গতিতে এই ছোট লেখাটা পড়ছি। ' +
      'আজকের আবহাওয়া বেশ সুন্দর, আর এই ভয়েস ক্লোন অ্যাপটা ব্যবহার করতে আমার ভালো লাগছে। ' +
      'এক, দুই, তিন, চার, পাঁচ। আমার কথা শোনার জন্য আপনাকে ধন্যবাদ।',
  },
}
export const CONSENT_TEXT = 'This is my own voice, or I have the owner\'s permission to clone it.'

interface Clip { blob: Blob; name: string; url: string }

const COMMON = ['en', 'bn']

/** Pick one or more languages for a voice (e.g. English + Bangla). */
function LanguagePicker({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const engines = useQuery({ queryKey: ['engines'], queryFn: api.engines, staleTime: 60000 })
  const all = engines.data?.voice_languages ?? [{ code: 'en', name: 'English', can_generate: true }]
  const shown = [...new Set([...COMMON.filter((c) => all.some((l) => l.code === c)), ...value])]
  const rest = all.filter((l) => !shown.includes(l.code))
  const toggle = (code: string) => {
    const next = value.includes(code) ? value.filter((c) => c !== code) : [...value, code]
    if (next.length) onChange(next)
  }
  const pending = value.filter((c) => all.find((l) => l.code === c)?.can_generate === false)
  return (
    <div className="field">
      <span className="label">Languages this voice speaks <span className="small muted">(pick one or more)</span></span>
      <div className="row wrap" style={{ gap: 6 }}>
        {shown.map((code) => {
          const on = value.includes(code)
          return (
            <button key={code} type="button" className={`chip pick-chip ${on ? 'blue' : ''}`} aria-pressed={on} onClick={() => toggle(code)}>
              {on && <Check size={12} />}{all.find((l) => l.code === code)?.name ?? code.toUpperCase()}
            </button>
          )
        })}
        {rest.length > 0 && (
          <select className="select chip-select" value="" aria-label="Add another language"
                  onChange={(e) => e.target.value && onChange([...value, e.target.value])}>
            <option value="">+ Other…</option>
            {rest.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
          </select>
        )}
      </div>
      {pending.length > 0 && (
        <span className="small muted">
          {pending.map((c) => all.find((l) => l.code === c)?.name).join(', ')}: saved on the voice, but speech in this language needs its engine, which is not installed yet.
        </span>
      )}
    </div>
  )
}

// ---------- recorder ----------
function Recorder({ clip, onClip, script, onScript }: {
  clip: Clip | null
  onClip: (c: Clip | null) => void
  script: ScriptLang
  onScript: (s: ScriptLang) => void
}) {
  const prefs = usePrefs()
  const [recording, setRecording] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [level, setLevel] = useState(0)
  const [error, setError] = useState('')
  const canvas = useRef<HTMLCanvasElement>(null)
  const refs = useRef<{ rec?: MediaRecorder; stream?: MediaStream; ctx?: AudioContext; raf?: number; timer?: number; started?: number }>({})
  const animate = useRef(prefs.recordingAnimation)
  animate.current = prefs.recordingAnimation

  const cleanup = () => {
    const r = refs.current
    if (r.raf) cancelAnimationFrame(r.raf)
    if (r.timer) window.clearInterval(r.timer)
    r.stream?.getTracks().forEach((t) => t.stop())
    r.ctx?.close().catch(() => {})
    refs.current = {}
  }
  useEffect(() => cleanup, [])

  const stop = () => {
    const rec = refs.current.rec
    if (rec && rec.state !== 'inactive') rec.stop()
  }

  const start = async () => {
    setError('')
    onClip(null)
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('This browser cannot record audio. Use the Upload tab instead.')
      return
    }
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true } })
    } catch {
      setError('Microphone is blocked or not found. Allow microphone access for this page, then try again.')
      return
    }
    const mime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg'].find((m) => MediaRecorder.isTypeSupported(m)) || ''
    const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined)
    const chunks: Blob[] = []
    rec.ondataavailable = (e) => e.data.size && chunks.push(e.data)
    rec.onstop = () => {
      const type = rec.mimeType || 'audio/webm'
      const blob = new Blob(chunks, { type })
      cleanup()
      setRecording(false)
      setLevel(0)
      if (blob.size > 0) onClip({ blob, name: `recording.${type.includes('ogg') ? 'ogg' : 'webm'}`, url: URL.createObjectURL(blob) })
    }

    const ctx = new AudioContext()
    const analyser = ctx.createAnalyser()
    analyser.fftSize = 1024
    ctx.createMediaStreamSource(stream).connect(analyser)
    const buf = new Uint8Array(analyser.fftSize)
    const history: number[] = []
    const draw = () => {
      analyser.getByteTimeDomainData(buf)
      let sum = 0
      for (let i = 0; i < buf.length; i++) { const v = (buf[i] - 128) / 128; sum += v * v }
      const lvl = Math.min(1, Math.sqrt(sum / buf.length) * 3.2)
      setLevel(lvl)
      const c = canvas.current
      if (c && animate.current) {
        history.push(lvl)
        if (history.length > 64) history.shift()
        const g = c.getContext('2d')!
        const w = (c.width = c.clientWidth * 2)
        const h = (c.height = c.clientHeight * 2)
        g.clearRect(0, 0, w, h)
        g.fillStyle = '#ec1b23'
        const bw = w / 64
        history.forEach((v, i) => {
          const bh = Math.max(4, v * h)
          g.fillRect(i * bw + bw * 0.2, (h - bh) / 2, bw * 0.6, bh)
        })
      }
      refs.current.raf = requestAnimationFrame(draw)
    }

    refs.current = { rec, stream, ctx, started: Date.now() }
    rec.start()
    setRecording(true)
    setSeconds(0)
    draw()
    refs.current.timer = window.setInterval(() => {
      const s = (Date.now() - (refs.current.started || Date.now())) / 1000
      setSeconds(s)
      if (s >= MAX_RECORD_SECONDS) stop()
    }, 200)
  }

  return (
    <div className="stack" style={{ gap: 12 }}>
      <div>
        <div className="read-head">
          <span className="label">Read this aloud in your normal voice</span>
          <div className="row" style={{ gap: 6 }} role="group" aria-label="Script language">
            {(Object.keys(SCRIPTS) as ScriptLang[]).map((code) => (
              <button key={code} type="button" className={`chip script-chip ${script === code ? 'blue' : ''}`}
                      aria-pressed={script === code} onClick={() => onScript(code)}>
                {SCRIPTS[code].label}
              </button>
            ))}
          </div>
        </div>
        <div className="read-box" lang={script}>{SCRIPTS[script].text}</div>
      </div>
      <div className="rec-panel">
        {clip && !recording ? (
          <>
            <audio controls src={clip.url} style={{ width: '100%' }} />
            <button className="btn sm" onClick={start}><RotateCcw size={15} />Re-record</button>
          </>
        ) : (
          <>
            <button className={`rec-btn ${recording ? '' : 'idle'}`} onClick={recording ? stop : start}
                    aria-label={recording ? 'Stop recording' : 'Start recording'}>
              {recording ? <Square size={22} fill="currentColor" /> : <Mic size={24} />}
            </button>
            <div className={`rec-time ${recording ? 'live' : ''}`}>{fmtClock(seconds)} / {fmtClock(MAX_RECORD_SECONDS)}</div>
            <div className="meter" aria-label="Microphone level"><i className={level > 0.9 ? 'hot' : ''} style={{ width: `${level * 100}%` }} /></div>
            {recording && prefs.recordingAnimation && <canvas className="rec-canvas" ref={canvas} />}
            <span className="small muted">
              {recording ? `Recording… stops by itself at ${MAX_RECORD_SECONDS} s.` : 'Press the button and read for 10 to 20 seconds.'}
            </span>
          </>
        )}
      </div>
      {error && <div className="notice err"><TriangleAlert size={16} /><span>{error}</span></div>}
    </div>
  )
}

// ---------- upload ----------
function UploadBox({ clip, onClip }: { clip: Clip | null; onClip: (c: Clip | null) => void }) {
  const [over, setOver] = useState(false)
  const [error, setError] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const take = (file?: File | null) => {
    if (!file) return
    const ext = file.name.split('.').pop()?.toLowerCase() || ''
    if (!ALLOWED.includes(ext)) {
      setError(`".${ext}" is not supported. Use ${ALLOWED.join(', ')}.`)
      return
    }
    setError('')
    onClip({ blob: file, name: file.name, url: URL.createObjectURL(file) })
  }
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div
        className={`drop ${over ? 'over' : ''} ${clip ? 'has-file' : ''}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files[0]) }}
        role="button" tabIndex={0}
        onKeyDown={(e) => e.key === 'Enter' && input.current?.click()}
      >
        {clip ? <FileAudio size={24} color="#0915aa" /> : <Upload size={24} color="#94a3b8" />}
        <b className="ink truncate" style={{ maxWidth: '100%' }}>{clip ? clip.name : 'Drop an audio file here, or click to choose'}</b>
        <span className="small muted">{clip ? 'Click to choose a different file' : 'mp3, wav, m4a, ogg or webm · 10 to 20 seconds is best (from a longer file, 30 s of typical speech is picked)'}</span>
        <input ref={input} type="file" accept={ACCEPT} hidden onChange={(e) => take(e.target.files?.[0])} />
      </div>
      {clip && <audio controls src={clip.url} style={{ width: '100%' }} />}
      {error && <div className="notice err"><TriangleAlert size={16} /><span>{error}</span></div>}
    </div>
  )
}

// ---------- add / replace ----------
export function VoiceDialog({ replace, onClose }: { replace?: Voice; onClose: () => void }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [tab, setTab] = useState<'upload' | 'record'>('upload')
  const [clip, setClip] = useState<Clip | null>(null)
  const [name, setName] = useState('')
  const [languages, setLanguages] = useState<string[]>(['en'])
  // The script follows the voice's languages (Bangla picked -> Bangla text) until one is chosen by hand.
  const [pickedScript, setPickedScript] = useState<ScriptLang | null>(null)
  const voiceLanguages = replace ? (replace.languages?.length ? replace.languages : [replace.language]) : languages
  const script: ScriptLang = pickedScript ?? (voiceLanguages.includes('bn') ? 'bn' : 'en')
  const pickScript = (s: ScriptLang) => {
    setPickedScript(s)
    if (!languages.includes(s)) setLanguages([...languages, s])
  }
  const [description, setDescription] = useState('')
  const [consent, setConsent] = useState(false)
  const [consentNote, setConsentNote] = useState('')
  const [warnings, setWarnings] = useState<string[] | null>(null)

  const save = useMutation({
    mutationFn: () => {
      const audio = { file: clip!.blob, fileName: clip!.name, consent_confirmed: consent, consent_note: consentNote }
      return replace
        ? api.updateVoice(replace.id, audio)
        : api.createVoice({ ...audio, name: name.trim(), language: languages.join(','), description })
    },
    onSuccess: (voice) => {
      qc.invalidateQueries({ queryKey: ['voices'] })
      toast.success(replace ? 'Reference clip replaced.' : `Voice "${voice.name}" added.`)
      if (voice.warnings?.length) setWarnings(voice.warnings)
      else onClose()
    },
    onError: (e) => toast.error(e),
  })

  const switchTab = (t: 'upload' | 'record') => { setTab(t); setClip(null) }
  const canSave = !!clip && consent && (replace ? true : name.trim().length > 0) && !save.isPending

  if (warnings) {
    return (
      <Dialog small title="Saved, with a note" onClose={onClose}
              footer={<button className="btn primary" onClick={onClose}>OK</button>}>
        <p>The voice was saved. For a better clone, check these points:</p>
        {warnings.map((w) => <div key={w} className="notice warn"><TriangleAlert size={16} /><span>{w}</span></div>)}
      </Dialog>
    )
  }

  return (
    <Dialog
      title={replace ? `Replace clip: ${replace.name}` : 'Add voice'}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={!canSave} onClick={() => save.mutate()}>
            {save.isPending ? 'Saving…' : replace ? 'Replace clip' : 'Save voice'}
          </button>
        </>
      }
    >
      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === 'upload'} className={`tab ${tab === 'upload' ? 'active' : ''}`} onClick={() => switchTab('upload')}>
          <Upload size={16} />Upload
        </button>
        <button role="tab" aria-selected={tab === 'record'} className={`tab ${tab === 'record' ? 'active' : ''}`} onClick={() => switchTab('record')}>
          <Mic size={16} />Record
        </button>
      </div>
      {tab === 'upload' ? <UploadBox clip={clip} onClip={setClip} /> : <Recorder clip={clip} onClip={setClip} script={script} onScript={pickScript} />}

      {!replace && (
        <>
          <div className="field">
            <label htmlFor="v-name">Name</label>
            <input id="v-name" className="input" value={name} maxLength={80} placeholder="e.g. My voice" onChange={(e) => setName(e.target.value)} />
          </div>
          <LanguagePicker value={languages} onChange={setLanguages} />
          <div className="field">
            <label htmlFor="v-desc">Description (optional)</label>
            <input id="v-desc" className="input" value={description} placeholder="e.g. Calm, recorded on laptop mic" onChange={(e) => setDescription(e.target.value)} />
          </div>
        </>
      )}

      <div className="consent stack" style={{ gap: 9 }}>
        <label className="check">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          <span><b>{CONSENT_TEXT}</b> <span className="small">(required)</span></span>
        </label>
        <input className="input" value={consentNote} placeholder="Consent note (optional), e.g. my own voice" onChange={(e) => setConsentNote(e.target.value)} aria-label="Consent note" />
      </div>
    </Dialog>
  )
}

// ---------- edit ----------
export function EditVoiceDialog({ voice, onClose }: { voice: Voice; onClose: () => void }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [name, setName] = useState(voice.name)
  const [languages, setLanguages] = useState<string[]>(voice.languages?.length ? voice.languages : [voice.language])
  const [description, setDescription] = useState(voice.description)
  const [consentNote, setConsentNote] = useState(voice.consent_note)
  const save = useMutation({
    mutationFn: () => api.updateVoice(voice.id, { name: name.trim(), language: languages.join(','), description, consent_note: consentNote }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['voices'] })
      toast.success('Voice updated.')
      onClose()
    },
    onError: (e) => toast.error(e),
  })
  return (
    <Dialog
      title="Edit voice"
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? 'Saving…' : 'Save changes'}
          </button>
        </>
      }
    >
      <div className="field">
        <label htmlFor="e-name">Name</label>
        <input id="e-name" className="input" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
      </div>
      <LanguagePicker value={languages} onChange={setLanguages} />
      <div className="field">
        <label htmlFor="e-desc">Description</label>
        <input id="e-desc" className="input" value={description} onChange={(e) => setDescription(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="e-note">Consent note</label>
        <input id="e-note" className="input" value={consentNote} onChange={(e) => setConsentNote(e.target.value)} />
      </div>
    </Dialog>
  )
}
