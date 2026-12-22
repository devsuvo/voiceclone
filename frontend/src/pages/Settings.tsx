import { useMutation } from '@tanstack/react-query'
import { FolderOpen, ShieldCheck } from 'lucide-react'
import { api } from '../api'
import { useHealth } from '../components/Layout'
import { Skeleton, Switch, useToast } from '../components/ui'
import { setPrefs, usePrefs } from '../prefs'

const STATE_CHIP: Record<string, string> = { ready: 'green', loading: 'blue', error: 'red' }

export default function Settings() {
  const toast = useToast()
  const prefs = usePrefs()
  const { data: h, isLoading } = useHealth()
  const open = useMutation({
    mutationFn: (target: 'outputs' | 'data' | 'logs') => api.openFolder(target),
    onSuccess: () => toast.success('Folder opened.'),
    onError: (e) => toast.error(e),
  })

  const device = !h ? '' : h.device.type === 'cuda'
    ? `${h.device.gpu_name ?? 'NVIDIA GPU'}${h.device.vram_gb ? ` (${h.device.vram_gb} GB)` : ''}`
    : h.device.type === 'cpu' ? 'CPU (no NVIDIA GPU found)' : 'Detecting…'

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Settings</h1>
          <p className="muted">System status and display options.</p>
        </div>
      </div>

      <div className="stack">
        <section className="card pad">
          <div className="card-head"><h2>System</h2></div>
          {isLoading || !h ? (
            <div className="stack" style={{ gap: 10 }}><Skeleton /><Skeleton /><Skeleton w="60%" /></div>
          ) : (
            <>
              <div className="info-grid">
                <div className="info-row"><span>Device</span><span>{device}</span></div>
                <div className="info-row"><span>App version</span><span>{h.version}</span></div>
                <div className="info-row"><span>Engine</span><span>{h.engine.label}</span></div>
                <div className="info-row">
                  <span>Model state</span>
                  <span><span className={`chip ${STATE_CHIP[h.model_state] ?? ''}`}>{h.model_state}</span></span>
                </div>
                <div className="info-row"><span>Model load time</span><span>{h.model_load_seconds ? `${h.model_load_seconds} s` : '-'}</span></div>
                <div className="info-row"><span>Jobs in queue</span><span>{h.queue_size}</span></div>
              </div>
              {h.model_error && <div className="notice err" style={{ marginTop: 12 }}><span>{h.model_error}</span></div>}
            </>
          )}
        </section>

        <section className="card pad">
          <div className="card-head"><h2>Files</h2></div>
          <div className="label">Data folder</div>
          <div className="path" style={{ margin: '4px 0 14px' }}>{h?.data_dir ?? '…'}</div>
          <div className="row wrap">
            <button className="btn primary" disabled={open.isPending} onClick={() => open.mutate('outputs')}><FolderOpen size={16} />Open outputs folder</button>
            <button className="btn" disabled={open.isPending} onClick={() => open.mutate('data')}><FolderOpen size={16} />Open data folder</button>
          </div>
        </section>

        <section className="card pad">
          <div className="card-head"><h2>Display</h2></div>
          <div className="toggle-row">
            <div><div className="ink" style={{ fontWeight: 550 }}>Animated waveform while recording</div><div className="small muted">Moving bars under the timer. The level meter always stays.</div></div>
            <Switch checked={prefs.recordingAnimation} onChange={(v) => setPrefs({ recordingAnimation: v })} label="Animated waveform while recording" />
          </div>
          <div className="toggle-row">
            <div><div className="ink" style={{ fontWeight: 550 }}>Waveform in players</div><div className="small muted">Off shows a simple progress bar instead.</div></div>
            <Switch checked={prefs.waveformPlayers} onChange={(v) => setPrefs({ waveformPlayers: v })} label="Waveform in players" />
          </div>
          <div className="toggle-row">
            <div><div className="ink" style={{ fontWeight: 550 }}>Motion effects</div><div className="small muted">Moving progress bar and pulsing loaders.</div></div>
            <Switch checked={prefs.motion} onChange={(v) => setPrefs({ motion: v })} label="Motion effects" />
          </div>
        </section>

        <section className="card pad">
          <div className="notice info"><ShieldCheck size={17} /><span>{h?.consent_notice ?? 'Clone only your own voice, or a voice whose owner has given permission.'}</span></div>
        </section>
      </div>
    </div>
  )
}
