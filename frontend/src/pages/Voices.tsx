import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Mic, Pencil, Plus, RefreshCcw, Search, ShieldCheck, Trash2 } from 'lucide-react'
import { api, fmtDate, fmtSeconds, languageName, type Voice } from '../api'
import { PlayButton } from '../components/audio'
import { ConfirmDialog, Empty, Skeleton, useDebounced, useToast } from '../components/ui'
import { EditVoiceDialog, VoiceDialog } from '../components/VoiceDialog'

type Modal = { kind: 'add' } | { kind: 'edit' | 'replace' | 'delete'; voice: Voice } | null

export default function Voices() {
  const toast = useToast()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [search, setSearch] = useState('')
  const q = useDebounced(search)
  const [modal, setModal] = useState<Modal>(null)
  const voices = useQuery({ queryKey: ['voices', q], queryFn: () => api.voices(q) })
  const engines = useQuery({ queryKey: ['engines'], queryFn: api.engines, staleTime: 60000 })

  useEffect(() => {
    if (params.get('add')) {
      setModal({ kind: 'add' })
      setParams({}, { replace: true })
    }
  }, [params, setParams])

  const remove = useMutation({
    mutationFn: (id: number) => api.deleteVoice(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['voices'] })
      toast.success('Voice moved to trash.')
      setModal(null)
    },
    onError: (e) => toast.error(e),
  })

  const list = voices.data?.items ?? []
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Voices</h1>
          <p className="muted">Your reference clips. Each voice needs consent from its owner.</p>
        </div>
        <button className="btn primary" onClick={() => setModal({ kind: 'add' })}><Plus size={16} />Add voice</button>
      </div>

      {(list.length > 0 || search) && (
        <div className="input-icon" style={{ marginBottom: 14, maxWidth: 360 }}>
          <Search size={16} />
          <input className="input" placeholder="Search voices" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search voices" />
        </div>
      )}

      {voices.isLoading ? (
        <div className="voice-grid">{[0, 1, 2].map((i) => <div key={i} className="card voice-card"><Skeleton h={38} /><Skeleton h={14} w="70%" /><Skeleton h={34} /></div>)}</div>
      ) : list.length === 0 ? (
        <div className="card">
          {search ? (
            <Empty icon={<Search size={24} />} title="No voices match" text={`Nothing found for "${search}".`} />
          ) : (
            <Empty icon={<Mic size={24} />} title="No voices yet" text="Upload a 10 to 20 second clip, or record one with your microphone."
                   action={<button className="btn primary" onClick={() => setModal({ kind: 'add' })}><Plus size={16} />Add your first voice</button>} />
          )}
        </div>
      ) : (
        <div className="voice-grid">
          {list.map((v) => (
            <article key={v.id} className="card voice-card">
              <div className="row">
                <span className="avatar">{v.name.slice(0, 1)}</span>
                <div className="grow">
                  <h3 className="truncate">{v.name}</h3>
                  <div className="small muted truncate">{v.description || `Added ${fmtDate(v.created_at)}`}</div>
                </div>
              </div>
              <div className="row wrap" style={{ gap: 6 }}>
                <span className="chip blue">{languageName(engines.data, v.language)}</span>
                <span className="chip">{fmtSeconds(v.duration_sec)}</span>
                {v.consent_confirmed && <span className="chip green" title={v.consent_note || 'Consent confirmed'}><ShieldCheck size={12} />Consent</span>}
              </div>
              <div className="actions">
                <PlayButton url={v.audio_url} label={`${v.name} reference clip`} solid />
                <span className="grow" />
                <button className="icon-btn" title="Edit" aria-label={`Edit ${v.name}`} onClick={() => setModal({ kind: 'edit', voice: v })}><Pencil size={16} /></button>
                <button className="icon-btn" title="Replace clip" aria-label={`Replace clip of ${v.name}`} onClick={() => setModal({ kind: 'replace', voice: v })}><RefreshCcw size={16} /></button>
                <button className="icon-btn danger" title="Delete" aria-label={`Delete ${v.name}`} onClick={() => setModal({ kind: 'delete', voice: v })}><Trash2 size={16} /></button>
              </div>
            </article>
          ))}
        </div>
      )}

      {modal?.kind === 'add' && <VoiceDialog onClose={() => setModal(null)} />}
      {modal?.kind === 'replace' && <VoiceDialog replace={modal.voice} onClose={() => setModal(null)} />}
      {modal?.kind === 'edit' && <EditVoiceDialog voice={modal.voice} onClose={() => setModal(null)} />}
      {modal?.kind === 'delete' && (
        <ConfirmDialog
          title="Delete this voice?"
          message={<>"<b>{modal.voice.name}</b>" will be moved to the trash folder. Clips you already generated with it stay in History.</>}
          confirmLabel="Move to trash"
          busy={remove.isPending}
          onConfirm={() => remove.mutate(modal.voice.id)}
          onClose={() => setModal(null)}
        />
      )}
    </div>
  )
}
