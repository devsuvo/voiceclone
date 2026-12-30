"""Pick the best part of a recording as the voice reference.

The Chatterbox models learn the voice colour from the FIRST 10 seconds of the reference clip and
the speaking style from the first 6 seconds. Whatever stands there decides the clone, so the
start must be steady, typical speech of the person, without long pauses.

``pick_reference`` splits the recording into phrases and scores every stretch of about 10 seconds
(how typical the voice and its pitch are, how much of it is speech, how clean it is). If the start
is clearly not typical, the best stretch goes first, followed by the next best ones.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

import numpy as np

log = logging.getLogger("voiceclone.reference")

LEAD_SECONDS = 10.0      # the part the model copies the voice colour from
MAX_PAUSE = 0.30         # longer pauses inside the reference are shortened to this
MIN_LIKENESS_GAIN = 0.03 # the start is replaced only for a clear gain in likeness ...
MIN_PITCH_GAIN = 1.0     # ... or when it is this many semitones further from the normal pitch
MAX_OPTIONS = 30
_TOP_DB = 32
_HOP = 256

Embedder = Callable[[np.ndarray, int], np.ndarray]


@dataclass
class Stretch:
    first: int           # index of the first phrase
    last: int            # index after the last phrase
    audio: np.ndarray
    speech: float        # share of the original time that is speech
    noise_gap: float     # dB between speech and the background
    pitch: float
    like: float = 0.0    # how close the voice is to the speaker's typical voice (1 = same)
    score: float = 0.0


def _phrases(audio: np.ndarray, sr: int) -> list[tuple[int, int]]:
    """Speech pieces (start, end) in samples; pauses up to MAX_PAUSE stay inside a phrase."""
    import librosa

    parts: list[list[int]] = []
    for a, b in librosa.effects.split(audio, top_db=_TOP_DB, frame_length=1024, hop_length=_HOP):
        if parts and a - parts[-1][1] <= MAX_PAUSE * sr:
            parts[-1][1] = int(b)
        else:
            parts.append([int(a), int(b)])
    limit = int(LEAD_SECONDS / 2 * sr)                  # very long phrases (no pauses) are cut into pieces
    out: list[tuple[int, int]] = []
    for a, b in parts:
        while b - a > limit * 1.5:
            out.append((a, a + limit))
            a += limit
        if b - a > 0.12 * sr:
            out.append((a, b))
    return out


def _join(audio: np.ndarray, sr: int, phrases: list[tuple[int, int]]) -> np.ndarray:
    """The phrases in order. A pause between neighbours is kept, but never longer than MAX_PAUSE."""
    pieces: list[np.ndarray] = []
    half = int(MAX_PAUSE * sr / 2)
    fade = int(0.008 * sr)
    for i, (a, b) in enumerate(phrases):
        before = min(half, (a - phrases[i - 1][1]) // 2) if i and a >= phrases[i - 1][1] else half
        after = min(half, (phrases[i + 1][0] - b) // 2) if i + 1 < len(phrases) and phrases[i + 1][0] >= b else half
        piece = audio[max(0, a - before):min(len(audio), b + after)].copy()
        glued_left = i > 0 and phrases[i - 1][1] == a
        glued_right = i + 1 < len(phrases) and phrases[i + 1][0] == b
        if len(piece) > 2 * fade:
            if not glued_left:
                piece[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)
            if not glued_right:
                piece[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
        pieces.append(piece)
    return np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)


def median_pitch(audio: np.ndarray, sr: int) -> float:
    """Median pitch (Hz) of the louder, voiced part of a clip."""
    import librosa

    y = librosa.resample(audio, orig_sr=sr, target_sr=8000)
    f0 = librosa.yin(y, fmin=65, fmax=400, sr=8000, frame_length=512, hop_length=160)
    rms = librosa.feature.rms(y=y, frame_length=512, hop_length=160)[0]
    n = min(len(f0), len(rms))
    loud = f0[:n][rms[:n] > np.percentile(rms[:n], 55)]
    return float(np.median(loud)) if len(loud) else 0.0


def _stretches(audio: np.ndarray, sr: int, phrases: list[tuple[int, int]]) -> list[Stretch]:
    import librosa

    spans: list[tuple[int, int, int]] = []
    for i in range(len(phrases)):
        j, length = i, 0
        while j < len(phrases) and length < LEAD_SECONDS * sr:
            length += phrases[j][1] - phrases[j][0]
            j += 1
        if length < LEAD_SECONDS * sr * 0.9:
            break
        spans.append((i, j, length))
    if len(spans) > MAX_OPTIONS:                               # keeps long recordings quick
        spans = [spans[int(k)] for k in np.linspace(0, len(spans) - 1, MAX_OPTIONS)]
    found: list[Stretch] = []
    for i, j, length in spans:
        a, b = phrases[i][0], phrases[j - 1][1]
        clip = _join(audio, sr, phrases[i:j])
        level = 20 * np.log10(librosa.feature.rms(y=audio[a:b], frame_length=1024, hop_length=_HOP)[0] + 1e-7)
        found.append(Stretch(i, j, clip, length / max(1, b - a),
                             float(np.percentile(level, 85) - np.percentile(level, 5)), median_pitch(clip, sr)))
    return found


def voice_embedder() -> Embedder | None:
    """The small voice-comparison network that ships with the Chatterbox models (None if not downloaded)."""
    from app.core import config

    files = [config.MODELS_DIR / "banglabox" / "pretrained_models" / "ve.safetensors",
             *sorted((config.MODELS_DIR / "huggingface").rglob("ve.safetensors"))]
    path = next((f for f in files if f.is_file()), None)
    if path is None:
        return None
    try:
        import librosa
        from chatterbox.models.voice_encoder import VoiceEncoder
        from safetensors.torch import load_file

        net = VoiceEncoder()
        net.load_state_dict(load_file(path))
        net.eval()
    except Exception:
        log.exception("Voice comparison is not available")
        return None

    def embed(audio: np.ndarray, sr: int) -> np.ndarray:
        clip = librosa.resample(audio, orig_sr=sr, target_sr=16000).astype(np.float32)
        vec = np.asarray(net.embeds_from_wavs([clip], sample_rate=16000)).mean(axis=0)
        return vec / (np.linalg.norm(vec) + 1e-9)

    return embed


def _semitones(a: float, b: float) -> float:
    return abs(12 * float(np.log2(a / b))) if a > 0 and b > 0 else 0.0


def pick_reference(audio: np.ndarray, sr: int, max_seconds: float, embed: Embedder) -> np.ndarray | None:
    """The most typical speech (at most ``max_seconds``), the best stretch first.

    Returns ``None`` when the start of the recording is already typical of the speaker: measured
    on real voices, swapping a good start for another part does not make the clone closer.
    """
    options = _stretches(audio, sr, _phrases(audio, sr))
    if len(options) < 4:
        return None

    typical = float(np.median([o.pitch for o in options if o.pitch > 0] or [0.0]))
    vecs = np.stack([embed(o.audio, sr) for o in options])
    centre = np.median(vecs, axis=0)
    centre /= np.linalg.norm(centre) + 1e-9
    for o, like in zip(options, vecs @ centre):
        o.like = float(like)
        o.score = 4.0 * o.like - 0.10 * min(_semitones(o.pitch, typical), 6.0) + 0.3 * o.speech + 0.01 * min(o.noise_gap, 40.0)

    ranked = sorted(options, key=lambda o: -o.score)
    start, best = options[0], ranked[0]
    pitch_gain = _semitones(start.pitch, typical) - _semitones(best.pitch, typical)
    log.info("Reference: start likeness %.3f pitch %.0f, best likeness %.3f pitch %.0f, typical pitch %.0f",
             start.like, start.pitch, best.like, best.pitch, typical)
    if best.like - start.like < MIN_LIKENESS_GAIN and pitch_gain < MIN_PITCH_GAIN:
        return None

    chosen: list[Stretch] = []
    for o in ranked:
        if all(o.last <= c.first or o.first >= c.last for c in chosen):
            chosen.append(o)
        if sum(len(c.audio) for c in chosen) >= max_seconds * sr:
            break
    return np.concatenate([c.audio for c in chosen])[: int(max_seconds * sr)]
