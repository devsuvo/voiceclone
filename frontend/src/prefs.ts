// UI preferences saved in localStorage. Every decorative extra has a toggle here.
import { useSyncExternalStore } from 'react'

export interface Prefs {
  /** Animated bars while recording (decorative). The level meter is always shown. */
  recordingAnimation: boolean
  /** Waveform drawing in players. Off = a plain progress bar. */
  waveformPlayers: boolean
  /** Small motion on progress bars and skeleton loaders. */
  motion: boolean
}

const KEY = 'voiceclone.prefs'
const DEFAULTS: Prefs = { recordingAnimation: true, waveformPlayers: true, motion: true }

function read(): Prefs {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) || '{}') }
  } catch {
    return DEFAULTS
  }
}

let current = read()
const listeners = new Set<() => void>()

export function setPrefs(patch: Partial<Prefs>) {
  current = { ...current, ...patch }
  try {
    localStorage.setItem(KEY, JSON.stringify(current))
  } catch {
    /* storage blocked */
  }
  document.documentElement.classList.toggle('no-motion', !current.motion)
  listeners.forEach((l) => l())
}

export function usePrefs(): Prefs {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb)
      return () => listeners.delete(cb)
    },
    () => current,
  )
}

document.documentElement.classList.toggle('no-motion', !current.motion)
