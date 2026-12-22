import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { AudioLines, ChevronDown, CircleAlert, Dices, Download, Loader2, Mic, Plus, RefreshCw, RotateCcw, SlidersHorizontal, Square } from 'lucide-react'
import { api, fmtSeconds, languageName, type SettingSpec } from '../api'
import { PlayButton, WavePlayer } from '../components/audio'
import { useHealth } from '../components/Layout'
import { Empty, Skeleton, useToast } from '../components/ui'

// The draft survives moving between pages (and a reload).
interface Draft {
  voiceId: number | null
  text: string
  language: string
  settings: Record<string, number | null>
  jobId: number | null
}
const DRAFT_KEY = 'voiceclone.studio'
function loadDraft(): Draft {
  try {
    return { voiceId: null, text: '', language: '', settings: {}, jobId: null, ...JSON.parse(sessionStorage.getItem(DRAFT_KEY) || '{}') }
  } catch {
    return { voiceId: null, text: '', language: '', settings: {}, jobId: null }
  }
}

const hasBangla = (s: string) => /[\u0980-\u09FF]/.test(s)
const STAGE_TAG = /\[[A-Za-z][A-Za-z ,'-]{0,40}\]/

function decimals(step: number) {
  const s = String(step)
  return s.includes('.') ? s.split('.')[1].length : 0
}

function SettingControl({ spec, value, onChange }: { spec: SettingSpec; value: number | null; onChange: (v: number | null) => void }) {
  const wide = spec.type === 'int' && spec.max - spec.min > 100000
  if (wide) {
    return (
      <div className="field">
        <div className="row between">
          <label htmlFor={`s-${spec.key}`}>{spec.label}</label>
          <span className="small muted">{value == null ? 'Random each time' : 'Fixed'}</span>
        </div>
        <div className="row" style={{ gap: 6 }}>
          <input id={`s-${spec.key}`} className="input" type="number" inputMode="numeric" min={spec.min} max={spec.max} step={1}
                 placeholder="Empty = random" value={value ?? ''}
                 onChange={(e) => onChange(e.target.value === '' ? null : Math.max(spec.min, Math.min(spec.max, Math.floor(Number(e.target.value)))))} />
          <button className="icon-btn" style={{ width: 38, height: 38 }} title="Pick a random seed" aria-label="Pick a random seed"
                  onClick={() => onChange(Math.floor(Math.random() * 1000000))}><Dices size={17} /></button>
        </div>
        <span className="small muted">{spec.description}</span>
      </div>
    )
  }
  const v = value ?? spec.default ?? spec.min
  return (
    <div className="field">
      <div className="row between">
        <label htmlFor={`s-${spec.key}`}>{spec.label}</label>
        <span className="slider-value">{v.toFixed(decimals(spec.step))}</span>
      </div>
      <input id={`s-${spec.key}`} type="range" min={spec.min} max={spec.max} step={spec.step} value={v}
             onChange={(e) => onChange(Number(e.target.value))} />
      <span className="small muted">{spec.description}</span>
    </div>
  )
}

export default function Studio() {
  const toast = useToast()
  const qc = useQueryClient()
  const location = useLocation()
  const navigate = useNavigate()
  const health = useHealth()
  const voices = useQuery({ queryKey: ['voices', ''], queryFn: () => api.voices() })
  const engines = useQuery({ queryKey: ['engines'], queryFn: api.engines, staleTime: 60000 })
  const maxChars = engines.data?.max_text_chars ?? health.data?.max_text_chars ?? 500

  const [draft, setDraft] = useState<Draft>(loadDraft)
  const [advanced, setAdvanced] = useState(false)
  const [started, setStarted] = useState<number | null>(null)
  const [elapsed, setElapsed] = useState(0)
  const patch = (p: Partial<Draft>) => setDraft((d) => ({ ...d, ...p }))
  useEffect(() => sessionStorage.setItem(DRAFT_KEY, JSON.stringify(draft)), [draft])

  // "Use this text again" from History
  useEffect(() => {
    const reuse = (location.state as { reuse?: Partial<Draft> } | null)?.reuse
    if (reuse) {
      patch({ ...reuse, jobId: null })
      navigate('.', { replace: true, state: null })
    }
  }, [location.state, navigate])

  const list = voices.data?.items ?? []
  const voice = list.find((v) => v.id === draft.voiceId) ?? null
  useEffect(() => {
    if (!voices.data) return
    if (!voice && list.length) patch({ voiceId: list[0].id })
  }, [voices.data, voice, list])

  // language: the one picked by hand, else Bangla for Bangla text, else the voice's, else English
  const langs = (engines.data?.voice_languages ?? []).filter((l) => l.can_generate)
  const canSpeak = (code: string) => langs.some((l) => l.code === code)
  const textBangla = hasBangla(draft.text)
  const voiceLangs = (voice?.languages ?? []).filter(canSpeak)
  const voiceLang = voiceLangs.find((c) => (c === 'bn') === textBangla) ?? voiceLangs[0]
  const language = canSpeak(draft.language)
    ? draft.language
    : textBangla && canSpeak('bn') ? 'bn'
    : voiceLang ?? (canSpeak('en') ? 'en' : langs[0]?.code ?? 'en')
  // engine: picked from the language (the default engine wins when it speaks it)
  const speakers = (engines.data?.items ?? []).filter((e) => e.languages.some((l) => l.code === language))
  const engine = speakers.find((e) => e.name === engines.data?.default) ?? speakers[0] ?? engines.data?.items[0]

  const specs = engine?.settings ?? []
  const settingValue = (s: SettingSpec) => (s.key in draft.settings ? draft.settings[s.key] : s.default)
  const changed = specs.some((s) => settingValue(s) !== s.default)
  const payloadSettings = useMemo(() => {
    const out: Record<string, number> = {}
    for (const s of specs) {
      const v = settingValue(s)
      if (v != null) out[s.key] = Math.min(s.max, Math.max(s.min, v))
    }
    return out
  }, [specs, draft.settings])

  const job = useQuery({
    queryKey: ['job', draft.jobId],
    queryFn: () => api.job(draft.jobId!),
    enabled: draft.jobId != null,
    refetchInterval: (q) => (q.state.data && ['done', 'failed', 'cancelled'].includes(q.state.data.status) ? false : 1500),
    retry: false,
  })
  const status = job.data?.status
  const total = job.data?.chunks_total ?? 1
  const done = job.data?.chunks_done ?? 0
  const busy = draft.jobId != null && (!job.data || status === 'queued' || status === 'running') && !job.isError
  useEffect(() => {
    if (job.isError) patch({ jobId: null })
  }, [job.isError])

  const announced = useRef<number | null>(null)
  useEffect(() => {
    if (!job.data || announced.current === job.data.job_id) return
    if (status === 'done') {
      announced.current = job.data.job_id
      qc.invalidateQueries({ queryKey: ['generations'] })
      if (started) toast.success('Your clip is ready.')
      setStarted(null)
    } else if (status === 'failed' || status === 'cancelled') {
      announced.current = job.data.job_id
      qc.invalidateQueries({ queryKey: ['generations'] })
      setStarted(null)
    }
  }, [status, job.data])

  useEffect(() => {
    if (!busy || !started) return
    const t = window.setInterval(() => setElapsed((Date.now() - started) / 1000), 500)
    return () => window.clearInterval(t)
  }, [busy, started])

  const text = draft.text
  const longMax = engines.data?.long_text_max_chars ?? 20000
  const longMode = text.trim().length > maxChars
  const over = text.trim().length > longMax
  const parts = Math.max(1, Math.ceil(text.trim().length / (engine?.chunk_chars ?? 250)))
  const wrongScript = text.trim().length > 0 && (language === 'bn') !== textBangla
  const modelReady = health.data?.model_state === 'ready'
  const canGenerate = !!voice && text.trim().length > 0 && !over && modelReady && !busy

  const generate = useMutation({
    mutationFn: () => api.generate({ voice_id: voice!.id, text: text.trim(), language, engine: engine?.name, long_mode: longMode, settings: payloadSettings }),
    onSuccess: (r) => {
      announced.current = null
      setStarted(Date.now())
      setElapsed(0)
      patch({ jobId: r.job_id })
    },
    onError: (e) => toast.error(e),
  })
  const cancel = useMutation({
    mutationFn: () => api.cancelJob(draft.jobId!),
    onSuccess: (r) => { toast.success(r.message); job.refetch() },
    onError: (e) => toast.error(e),
  })
  const run = () => canGenerate && !generate.isPending && generate.mutate()
  const runRef = useRef(run)
  runRef.current = run
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); runRef.current() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const hint = !voice ? 'Pick a voice first.'
    : !modelReady ? 'Waiting for the model to finish loading.'
    : over ? `Shorten the text to ${longMax.toLocaleString()} characters.`
    : !text.trim() ? 'Type the text you want to hear.' : ''

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Studio</h1>
          <p className="muted">Pick a voice, type your text, and generate speech.</p>
        </div>
      </div>

      <div className="stack">
        <section className="card pad">
          <div className="card-head">
            <h2>1. Voice</h2>
            <Link to="/voices" className="btn sm"><Plus size={15} />Add voice</Link>
          </div>
          {voices.isLoading ? (
            <div className="picker"><Skeleton h={60} /><Skeleton h={60} /><Skeleton h={60} /></div>
          ) : list.length === 0 ? (
            <Empty icon={<Mic size={24} />} title="No voices yet" text="Add a short recording of your own voice to start cloning."
                   action={<Link to="/voices?add=1" className="btn primary"><Plus size={16} />Add your first voice</Link>} />
          ) : (
            <div className="picker">
              {list.map((v) => (
                <button key={v.id} className={`pick ${v.id === voice?.id ? 'selected' : ''}`} onClick={() => patch({ voiceId: v.id, language: '' })} aria-pressed={v.id === voice?.id}>
                  <span className="avatar">{v.name.slice(0, 1)}</span>
                  <span className="grow">
                    <span className="name truncate" style={{ display: 'block' }}>{v.name}</span>
                    <span className="row" style={{ gap: 6, marginTop: 2 }}>
                      <span className="chip blue">{languageName(engines.data, v.language)}</span>
                      <span className="small muted">{fmtSeconds(v.duration_sec)}</span>
                    </span>
                  </span>
                  <PlayButton url={v.audio_url} label={`${v.name} reference clip`} />
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="card pad">
          <div className="card-head">
            <h2>2. Text</h2>
            <span className="row" style={{ gap: 8 }}>
              {longMode && !over && <span className="chip blue">Long text · about {parts} parts</span>}
              <span className={`counter ${over ? 'over' : ''}`}>{text.length.toLocaleString()} / {(longMode ? longMax : maxChars).toLocaleString()}</span>
            </span>
          </div>
          <textarea className="textarea big" value={text} placeholder="Type what the voice should say…"
                    onChange={(e) => patch(hasBangla(e.target.value) !== textBangla ? { text: e.target.value, language: '' } : { text: e.target.value })}
                    lang={language} aria-label="Text to speak" />
          <div className="form-grid" style={{ marginTop: 12 }}>
            <div className="field">
              <label htmlFor="lang">Language</label>
              <select id="lang" className="select" value={language} onChange={(e) => patch({ language: e.target.value })}>
                {langs.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
              </select>
            </div>
            <div className="field">
              <span className="label">Engine</span>
              <div className="row" style={{ minHeight: 38 }}>
                <span className="chip">{engine?.label ?? '…'}</span>
                {engine?.watermarked && <span className="chip green">Watermark on</span>}
              </div>
            </div>
          </div>

          {wrongScript && (
            <div className="notice warn" style={{ marginTop: 12 }}>
              <CircleAlert size={16} />
              <span>
                {textBangla
                  ? <>The text is Bangla but the language is {langs.find((l) => l.code === language)?.name ?? language}. It will not sound right.</>
                  : <>The language is Bangla but the text has no Bangla letters. Type in Bangla script, or change the language.</>}
                {textBangla && canSpeak('bn') && <> <button className="link-btn" onClick={() => patch({ language: 'bn' })}>Switch to Bangla</button></>}
              </span>
            </div>
          )}
          {engine?.name === 'banglabox' && STAGE_TAG.test(text) && (
            <p className="small muted" style={{ marginTop: 10 }}>Tags such as [confident] are not spoken by the Bangla engine. They are removed before generating.</p>
          )}
          {longMode && !over && (
            <p className="small muted" style={{ marginTop: 10 }}>Long text is generated in about {parts} parts and joined into one clip. You can cancel while it runs.</p>
          )}

          <div className="advanced">
            <button className={`collapse-btn ${advanced ? 'open' : ''}`} onClick={() => setAdvanced((a) => !a)} aria-expanded={advanced}>
              <SlidersHorizontal size={16} />
              <span>Advanced</span>
              {changed && <span className="chip blue">Changed</span>}
              <ChevronDown size={17} className="chev" style={{ marginLeft: 'auto' }} />
            </button>
            {advanced && (
              <div style={{ paddingTop: 14 }}>
                <div className="slider-row">
                  {specs.map((s) => (
                    <SettingControl key={s.key} spec={s} value={settingValue(s)}
                                    onChange={(v) => patch({ settings: { ...draft.settings, [s.key]: v } })} />
                  ))}
                </div>
                <button className="btn sm" style={{ marginTop: 14 }} disabled={!changed} onClick={() => patch({ settings: {} })}>
                  <RotateCcw size={15} />Reset to default
                </button>
              </div>
            )}
          </div>

          <div className="studio-actions">
            <button className="btn primary lg" disabled={!canGenerate || generate.isPending} onClick={run}>
              {busy || generate.isPending ? <Loader2 size={18} className="spin" /> : <AudioLines size={18} />}
              {busy ? 'Generating…' : 'Generate'}
              {!busy && <span className="kbd">Ctrl + Enter</span>}
            </button>
            {hint && !busy && <span className="small muted">{hint}</span>}
          </div>
        </section>

        {draft.jobId != null && (
          <section className="card pad" aria-live="polite">
            {busy ? (
              <div className="stack" style={{ gap: 10 }}>
                <div className="row between wrap">
                  <h2>{job.data?.cancelling ? 'Stopping after this part…'
                    : status === 'running' && health.data?.switching ? 'Switching engine…'
                    : status === 'running' && health.data?.model_state === 'loading' ? 'Loading the model…'
                    : status === 'running' ? (total > 1 ? `Generating part ${Math.min(done + 1, total)} / ${total}` : 'Generating your clip…')
                    : job.data?.position && job.data.position > 1 ? `In queue, position ${job.data.position}` : 'Starting…'}</h2>
                  <div className="row" style={{ gap: 8 }}>
                    {started && <span className="chip">{fmtSeconds(elapsed)}</span>}
                    <button className="btn sm danger" disabled={cancel.isPending || job.data?.cancelling} onClick={() => cancel.mutate()}><Square size={13} />Cancel</button>
                  </div>
                </div>
                {status === 'running' && total > 1
                  ? <div className="plain-bar" style={{ cursor: 'default' }}><i style={{ width: `${Math.max(3, (done / total) * 100)}%` }} /></div>
                  : <div className={`progress ${status === 'running' ? '' : 'queued'}`}><i /></div>}
                <span className="small muted">
                  {health.data?.device.type === 'cuda' ? 'This usually takes a few seconds.' : 'Running on CPU: a short sentence can take a few minutes. You can leave this page; the job keeps running.'}
                </span>
              </div>
            ) : status === 'done' && job.data?.audio_url ? (
              <div className="stack" style={{ gap: 14 }}>
                <div className="row between wrap">
                  <h2>Result</h2>
                  <div className="row wrap" style={{ gap: 6 }}>
                    <span className="chip">{fmtSeconds(job.data.duration_sec)} audio</span>
                    <span className="chip">made in {fmtSeconds(job.data.gen_time_sec)}</span>
                  </div>
                </div>
                <WavePlayer url={job.data.audio_url} />
                <div className="row wrap">
                  <a className="btn primary" href={`${job.data.audio_url}?download=true`} download><Download size={16} />Download WAV</a>
                  <button className="btn" disabled={!canGenerate} onClick={run}><RefreshCw size={16} />Generate again</button>
                </div>
              </div>
            ) : status === 'cancelled' ? (
              <div className="row between wrap">
                <span className="muted">Generation cancelled.</span>
                <button className="btn" disabled={!canGenerate} onClick={run}><RefreshCw size={16} />Generate again</button>
              </div>
            ) : status === 'failed' ? (
              <div className="stack" style={{ gap: 12 }}>
                <div className="notice err"><CircleAlert size={16} /><span><b>Generation failed.</b> {job.data?.error || 'Unknown error.'}</span></div>
                <div><button className="btn" disabled={!canGenerate} onClick={run}><RefreshCw size={16} />Try again</button></div>
              </div>
            ) : null}
          </section>
        )}
      </div>
    </div>
  )
}
