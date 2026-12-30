"""Reference-audio cleaning: any format -> clean mono WAV at the engine's rate.

Steps: decode with ffmpeg (mp3 / m4a / wav / ogg / flac / webm ...), downmix to
mono, resample, trim leading/trailing silence, normalise loudness, and warn
when the clip is too short or too long for good cloning.
"""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from app.core import config

TARGET_RMS_DBFS = -20.0   # average loudness target
PEAK_LIMIT_DBFS = -1.0    # never let peaks go above this
SILENCE_TOP_DB = 35       # how far below peak counts as "silence"


@dataclass
class CleanResult:
    path: Path
    sample_rate: int
    duration: float
    original_duration: float
    warnings: list[str] = field(default_factory=list)


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg not found on PATH. Install it: Windows: winget install Gyan.FFmpeg  |  Mac: brew install ffmpeg")
    return exe


def probe_duration(path: str | Path) -> float | None:
    """Length of an audio file in seconds (None if ffprobe cannot tell)."""
    exe = shutil.which("ffprobe")
    if not exe:
        return None
    proc = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                          capture_output=True, check=False)
    try:
        return float(proc.stdout.decode().strip())
    except ValueError:
        return None


def load_audio(path: str | Path, sample_rate: int, max_seconds: float | None = None) -> np.ndarray:
    """Decode any audio file to a mono float32 numpy array at ``sample_rate``.

    ``max_seconds`` decodes only the start of the file (fast for very long recordings).
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Audio file not found: {path}")
    cmd = [_ffmpeg(), "-v", "error", "-nostdin", "-i", str(path)]
    if max_seconds:
        cmd += ["-t", str(max_seconds)]
    cmd += ["-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "-"]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg could not decode {path.name}: {proc.stderr.decode(errors='ignore').strip()}")
    audio = np.frombuffer(proc.stdout, dtype=np.float32).copy()
    if audio.size == 0:
        raise RuntimeError(f"{path.name} contains no audio.")
    return audio


def trim_silence(audio: np.ndarray, sample_rate: int, top_db: int = SILENCE_TOP_DB,
                 pad_ms: int = 100) -> np.ndarray:
    """Remove leading/trailing silence, keeping a short natural pad."""
    import librosa

    _, (start, end) = librosa.effects.trim(audio, top_db=top_db, frame_length=2048, hop_length=512)
    pad = int(sample_rate * pad_ms / 1000)
    start = max(0, start - pad)
    end = min(len(audio), end + pad)
    return audio[start:end]


def normalize_loudness(audio: np.ndarray, target_rms_dbfs: float = TARGET_RMS_DBFS,
                       peak_limit_dbfs: float = PEAK_LIMIT_DBFS) -> np.ndarray:
    """Bring average (RMS) loudness to the target without clipping peaks."""
    audio = audio - float(np.mean(audio))            # remove DC offset
    rms = float(np.sqrt(np.mean(audio ** 2)))
    if rms < 1e-6:
        return audio
    gain = 10 ** (target_rms_dbfs / 20) / rms
    peak = float(np.max(np.abs(audio))) * gain
    peak_limit = 10 ** (peak_limit_dbfs / 20)
    if peak > peak_limit:
        gain *= peak_limit / peak
    return (audio * gain).astype(np.float32)


def _nice_duration(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} s"
    return f"{seconds / 60:.0f} min"


def _best_part(audio: np.ndarray, sample_rate: int) -> np.ndarray | None:
    """The most typical part of a long recording, or None to keep its start."""
    try:
        from app.core.reference_pick import pick_reference, voice_embedder

        embed = voice_embedder()
        return pick_reference(audio, sample_rate, config.REF_MAX_SECONDS, embed) if embed else None
    except Exception:
        import logging

        logging.getLogger("voiceclone.reference").exception("Could not search for the best part; using the start")
        return None


def clean_reference(src: str | Path, sample_rate: int, out_dir: Path | None = None,
                    out_path: Path | None = None) -> CleanResult:
    """Full cleaning pipeline. Returns the path of the cleaned WAV + warnings.

    The result is written to ``out_path`` if given, otherwise to
    ``<out_dir or data/voices>/<name>_clean.wav``.
    """
    src = Path(src)
    if out_path is None:
        out_path = (out_dir or config.VOICES_DIR) / f"{src.stem}_clean.wav"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # a reference only needs 10-20 s; never decode more than the first minutes of a long recording
    raw = load_audio(src, sample_rate, max_seconds=config.REF_SCAN_SECONDS)
    original_duration = probe_duration(src) or len(raw) / sample_rate
    audio = trim_silence(raw, sample_rate)
    cut_note = None
    keep = int(config.REF_MAX_SECONDS * sample_rate)
    best = _best_part(audio, sample_rate) if len(audio) > keep else None
    if best is not None:
        audio = best
        cut_note = (
            f"The recording is {_nice_duration(original_duration)} long. The start did not sound like the rest, so "
            f"the {len(audio) / sample_rate:.0f} s that are most typical of this voice were kept as the reference. "
            "Play the clip on the voice card to check that it is the right person."
        )
    elif len(audio) > keep:
        audio = trim_silence(raw[: int(config.REF_MAX_SECONDS * 3 * sample_rate)], sample_rate)[:keep].copy()
        fade = int(sample_rate * 0.05)
        audio[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        cut_note = (
            f"The recording is {_nice_duration(original_duration)} long. Only the first "
            f"{config.REF_MAX_SECONDS:.0f} s were kept as the reference (the model needs just 10-20 s). "
            "If that part is not clear speech from one person, upload a short clean clip instead."
        )
    raw_rms = float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
    raw_dbfs = 20 * np.log10(raw_rms) if raw_rms > 1e-9 else -120.0
    audio = normalize_loudness(audio)
    duration = len(audio) / sample_rate

    warnings: list[str] = []
    if duration < config.REF_MIN_SECONDS:
        warnings.append(
            f"Reference is only {duration:.1f} s after trimming; use at least "
            f"{config.REF_MIN_SECONDS:.0f} s (10-20 s is best) for a good clone."
        )
    if cut_note:
        warnings.append(cut_note)
    if raw_dbfs < config.REF_QUIET_DBFS:
        warnings.append(
            f"Recording is very quiet ({raw_dbfs:.0f} dBFS). It was boosted, but background "
            "noise is boosted too; record closer to the microphone for a cleaner clone."
        )

    sf.write(str(out_path), audio, sample_rate, subtype="PCM_16")
    return CleanResult(out_path, sample_rate, duration, original_duration, warnings)


def record_microphone(seconds: int = config.MIC_SECONDS,
                      sample_rate: int = config.MIC_SAMPLE_RATE,
                      out_path: Path | None = None) -> Path:
    """Record from the default microphone and save a WAV in data/voices/."""
    import time
    import sounddevice as sd

    if out_path is None:
        out_path = config.VOICES_DIR / f"mic_{time.strftime('%Y%m%d_%H%M%S')}.wav"
    print(f"Recording {seconds} s from the default microphone... speak naturally now.")
    rec = sd.rec(int(seconds * sample_rate), samplerate=sample_rate, channels=1, dtype="float32")
    sd.wait()
    sf.write(str(out_path), rec[:, 0], sample_rate, subtype="PCM_16")
    print(f"Saved recording: {out_path}")
    return out_path
