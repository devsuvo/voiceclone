import { useEffect, useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { AudioLines, ChevronLeft, ChevronRight, Download, History as HistoryIcon, Pause, Play, Search, TextCursorInput, Trash2 } from 'lucide-react'
import { api, fmtDate, fmtSeconds, type Generation } from '../api'
import { WavePlayer } from '../components/audio'
import { ConfirmDialog, Empty, Skeleton, useDebounced, useToast } from '../components/ui'

const PAGE_SIZE = 10
const STATUS: Record<string, string> = { done: 'green', failed: 'red', running: 'blue', queued: 'amber' }

export default function History() {
  const toast = useToast()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const q = useDebounced(search)
  const [voiceId, setVoiceId] = useState<number | null>(null)
  const [page, setPage] = useState(1)
  const [open, setOpen] = useState<number | null>(null)
  const [toDelete, setToDelete] = useState<Generation | null>(null)
  useEffect(() => setPage(1), [q, voiceId])

  const voices = useQuery({ queryKey: ['voices', ''], queryFn: () => api.voices() })
  const gens = useQuery({
    queryKey: ['generations', page, q, voiceId],
    queryFn: () => api.generations({ page, page_size: PAGE_SIZE, q, voice_id: voiceId }),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => (query.state.data?.items.some((g) => g.status === 'queued' || g.status === 'running') ? 2500 : false),
  })

  const remove = useMutation({
    mutationFn: (id: number) => api.deleteGeneration(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['generations'] })
      toast.success('Clip moved to trash.')
      setToDelete(null)
    },
    onError: (e) => { toast.error(e); setToDelete(null) },
  })

  const data = gens.data
  const items = data?.items ?? []
  const filtered = !!q || voiceId != null

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>History</h1>
          <p className="muted">Everything you generated, newest first.</p>
        </div>
      </div>

      <div className="filters">
        <div className="input-icon">
          <Search size={16} />
          <input className="input" placeholder="Search text" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search text" />
        </div>
        <select className="select" value={voiceId ?? ''} onChange={(e) => setVoiceId(e.target.value ? Number(e.target.value) : null)} aria-label="Filter by voice">
          <option value="">All voices</option>
          {voices.data?.items.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
        </select>
      </div>

      <div className="card">
        {gens.isLoading ? (
          [0, 1, 2].map((i) => <div key={i} className="h-item stack" style={{ gap: 8 }}><Skeleton h={16} w="80%" /><Skeleton h={12} w="45%" /></div>)
        ) : items.length === 0 ? (
          filtered ? (
            <Empty icon={<Search size={24} />} title="Nothing found" text="Try a different search or voice filter." />
          ) : (
            <Empty icon={<HistoryIcon size={24} />} title="No clips yet" text="Clips you generate in the Studio appear here."
                   action={<Link to="/" className="btn primary"><AudioLines size={16} />Open Studio</Link>} />
          )
        ) : (
          items.map((g) => (
            <div key={g.id} className="h-item">
              <div className="h-top">
                <div className="grow">
                  <div className="h-text">{g.text}</div>
                  <div className="h-meta">
                    <span className={`chip ${STATUS[g.status] ?? ''}`}>{g.status === 'queued' && g.position ? `queued #${g.position}` : g.status}</span>
                    <span className="chip">{g.voice_name ?? 'Deleted voice'}</span>
                    <span className="small muted">{fmtDate(g.created_at)}</span>
                    {g.duration_sec != null && <span className="small muted">· {fmtSeconds(g.duration_sec)} audio</span>}
                    {g.gen_time_sec != null && <span className="small muted">· made in {fmtSeconds(g.gen_time_sec)}</span>}
                  </div>
                  {g.status === 'failed' && g.error && <div className="small" style={{ color: 'var(--red-dark)', marginTop: 6 }}>{g.error}</div>}
                </div>
                <div className="h-actions">
                  <button className="icon-btn solid" disabled={g.status !== 'done'} title={open === g.id ? 'Hide player' : 'Play'} aria-label={open === g.id ? 'Hide player' : 'Play clip'}
                          onClick={() => setOpen(open === g.id ? null : g.id)}>
                    {open === g.id ? <Pause size={16} /> : <Play size={16} />}
                  </button>
                  {g.status === 'done' && g.audio_url ? (
                    <a className="icon-btn" href={`${g.audio_url}?download=true`} download title="Download WAV" aria-label="Download WAV"><Download size={16} /></a>
                  ) : (
                    <button className="icon-btn" disabled aria-label="Download WAV"><Download size={16} /></button>
                  )}
                  <button className="icon-btn" title="Use this text again" aria-label="Use this text again"
                          onClick={() => navigate('/', { state: { reuse: { text: g.text, voiceId: g.voice_id, language: g.language, settings: g.settings } } })}>
                    <TextCursorInput size={16} />
                  </button>
                  <button className="icon-btn danger" disabled={g.status === 'running'} title="Delete" aria-label="Delete clip" onClick={() => setToDelete(g)}><Trash2 size={16} /></button>
                </div>
              </div>
              {open === g.id && g.audio_url && <div className="h-player"><WavePlayer url={g.audio_url} autoPlay /></div>}
            </div>
          ))
        )}
        {data && data.total > 0 && (
          <div className="pager">
            <span className="small muted">{data.total} clip{data.total === 1 ? '' : 's'} · page {data.page} of {data.pages}</span>
            <div className="row" style={{ gap: 6 }}>
              <button className="icon-btn" disabled={page <= 1} onClick={() => setPage((p) => p - 1)} aria-label="Previous page"><ChevronLeft size={17} /></button>
              <button className="icon-btn" disabled={page >= data.pages} onClick={() => setPage((p) => p + 1)} aria-label="Next page"><ChevronRight size={17} /></button>
            </div>
          </div>
        )}
      </div>

      {toDelete && (
        <ConfirmDialog title="Delete this clip?" message="The audio file will be moved to the trash folder." confirmLabel="Move to trash"
                       busy={remove.isPending} onConfirm={() => remove.mutate(toDelete.id)} onClose={() => setToDelete(null)} />
      )}
    </div>
  )
}
