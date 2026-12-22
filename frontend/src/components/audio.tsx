// Audio playback: a small play button for clips and a waveform player.
// Only one sound plays at a time across the whole app.
import { useEffect, useRef, useState } from 'react'
import { Loader2, Pause, Play } from 'lucide-react'
import WaveSurfer from 'wavesurfer.js'
import { fmtClock } from '../api'
import { usePrefs } from '../prefs'

let stopCurrent: (() => void) | null = null
function claim(stop: () => void) {
  if (stopCurrent && stopCurrent !== stop) stopCurrent()
  stopCurrent = stop
}

/** Small round play/pause button for a short clip (voice reference). */
export function PlayButton({ url, label, solid }: { url: string; label: string; solid?: boolean }) {
  const [playing, setPlaying] = useState(false)
  const audio = useRef<HTMLAudioElement | null>(null)
  const stop = useRef(() => {})

  useEffect(() => {
    stop.current = () => {
      audio.current?.pause()
      if (audio.current) audio.current.currentTime = 0
      setPlaying(false)
    }
    return () => {
      audio.current?.pause()
      audio.current = null
    }
  }, [url])

  const toggle = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (playing) return stop.current()
    if (!audio.current || audio.current.src.indexOf(url) === -1) {
      audio.current = new Audio(url)
      audio.current.onended = () => setPlaying(false)
      audio.current.onerror = () => setPlaying(false)
    }
    claim(stop.current)
    audio.current.play().then(() => setPlaying(true)).catch(() => setPlaying(false))
  }

  return (
    <span
      role="button"
      tabIndex={0}
      className={`icon-btn round ${solid ? 'solid' : ''}`}
      onClick={toggle}
      onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && toggle(e as unknown as React.MouseEvent)}
      aria-label={playing ? `Stop ${label}` : `Play ${label}`}
      title={playing ? 'Stop' : 'Play'}
    >
      {playing ? <Pause size={15} /> : <Play size={15} />}
    </span>
  )
}

/** Player with a waveform (or a plain bar when waveforms are switched off in Settings). */
export function WavePlayer({ url, autoPlay }: { url: string; autoPlay?: boolean }) {
  const prefs = usePrefs()
  return prefs.waveformPlayers ? <Wave url={url} autoPlay={autoPlay} /> : <PlainPlayer url={url} autoPlay={autoPlay} />
}

function Wave({ url, autoPlay }: { url: string; autoPlay?: boolean }) {
  const box = useRef<HTMLDivElement>(null)
  const ws = useRef<WaveSurfer | null>(null)
  const [ready, setReady] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [duration, setDuration] = useState(0)

  useEffect(() => {
    if (!box.current) return
    setReady(false)
    setPlaying(false)
    setTime(0)
    const w = WaveSurfer.create({
      container: box.current,
      url,
      height: 56,
      waveColor: '#cbd5e1',
      progressColor: '#0915aa',
      cursorWidth: 0,
      barWidth: 2,
      barGap: 2,
      barRadius: 2,
      normalize: true,
    })
    ws.current = w
    const stop = () => w.pause()
    w.on('ready', (d) => {
      setDuration(d)
      setReady(true)
      if (autoPlay) {
        claim(stop)
        w.play().catch(() => {})
      }
    })
    w.on('play', () => { claim(stop); setPlaying(true) })
    w.on('pause', () => setPlaying(false))
    w.on('finish', () => setPlaying(false))
    w.on('timeupdate', (t) => setTime(t))
    return () => {
      if (stopCurrent === stop) stopCurrent = null
      w.destroy()
      ws.current = null
    }
  }, [url, autoPlay])

  return (
    <div className="player">
      <button className="icon-btn round solid lg" onClick={() => ws.current?.playPause()} disabled={!ready}
              aria-label={playing ? 'Pause' : 'Play'}>
        {!ready ? <Loader2 size={18} className="spin" /> : playing ? <Pause size={18} /> : <Play size={18} />}
      </button>
      <div className="wave" ref={box} />
      <span className="time">{fmtClock(time)} / {fmtClock(duration)}</span>
    </div>
  )
}

function PlainPlayer({ url, autoPlay }: { url: string; autoPlay?: boolean }) {
  const audio = useRef<HTMLAudioElement>(null)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const stop = () => audio.current?.pause()

  const toggle = () => {
    const a = audio.current
    if (!a) return
    if (a.paused) { claim(stop); a.play().catch(() => {}) } else a.pause()
  }
  return (
    <div className="player">
      <audio
        ref={audio} src={url} preload="metadata" autoPlay={autoPlay}
        onPlay={() => { claim(stop); setPlaying(true) }} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)}
        onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
        onLoadedMetadata={(e) => setDuration(e.currentTarget.duration || 0)}
      />
      <button className="icon-btn round solid lg" onClick={toggle} aria-label={playing ? 'Pause' : 'Play'}>
        {playing ? <Pause size={18} /> : <Play size={18} />}
      </button>
      <div className="wave">
        <div className="plain-bar" onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          if (audio.current && duration) audio.current.currentTime = ((e.clientX - r.left) / r.width) * duration
        }}>
          <i style={{ width: duration ? `${(time / duration) * 100}%` : 0 }} />
        </div>
      </div>
      <span className="time">{fmtClock(time)} / {fmtClock(duration)}</span>
    </div>
  )
}
