"""Export with ffmpeg: format, sample rate, loudness, silence trim, AI-generated tag."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

from app.core import config

AI_TAG = "AI-generated (Voice Clone app)"
FORMATS = {
    "wav": {"ext": ".wav", "args": ["-c:a", "pcm_s16le"], "media_type": "audio/wav", "label": "WAV"},
    "mp3": {"ext": ".mp3", "args": ["-c:a", "libmp3lame", "-b:a", "192k"], "media_type": "audio/mpeg", "label": "MP3 (192 kbps)"},
    "ogg": {"ext": ".ogg", "args": ["-c:a", "libvorbis", "-q:a", "6"], "media_type": "audio/ogg", "label": "OGG"},
}
SAMPLE_RATES = [16000, 22050, 24000, 44100, 48000]
TARGET_LUFS = -16.0
_TRIM = "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05"


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg was not found. Install it with: Windows: winget install Gyan.FFmpeg  |  Mac: brew install ffmpeg")
    return exe


def _run(args: list[str]) -> None:
    proc = subprocess.run([_ffmpeg(), "-v", "error", "-nostdin", "-y", *args], capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + proc.stderr.decode(errors="ignore").strip()[-400:])


def _tags(title: str | None = None) -> list[str]:
    args = ["-metadata", f"comment={AI_TAG}", "-metadata", "software=Voice Clone", "-metadata", "genre=AI-generated speech"]
    if title:
        args += ["-metadata", f"title={title[:120]}"]
    return args


def tag_wav(path: Path, title: str | None = None) -> None:
    """Write the 'AI-generated' tags into a WAV in place (audio samples are copied untouched)."""
    path = Path(path)
    tmp = path.with_name(path.stem + ".tagging.wav")
    try:
        _run(["-i", str(path), "-c:a", "copy", *_tags(title), str(tmp)])
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def read_tags(path: Path) -> dict[str, str]:
    """Return the file's metadata tags (lower-case keys)."""
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    proc = subprocess.run([exe, "-v", "error", "-show_entries", "format_tags:stream_tags", "-of", "default=nw=1", str(path)],
                          capture_output=True, check=False)
    tags = {}
    for line in proc.stdout.decode(errors="ignore").splitlines():
        if line.startswith("TAG:") and "=" in line:
            key, value = line[4:].split("=", 1)
            tags[key.lower()] = value
    return tags


def export_audio(src: Path, fmt: str = "wav", sample_rate: int | None = None, normalize: bool = True,
                 trim: bool = True, title: str | None = None, out_dir: Path | None = None) -> Path:
    """Convert ``src`` and return the exported file (cached by its options)."""
    src = Path(src)
    fmt = fmt.lower()
    if fmt not in FORMATS:
        raise ValueError(f"Unknown format '{fmt}'. Choose one of: {', '.join(FORMATS)}.")
    if sample_rate is not None and sample_rate not in SAMPLE_RATES:
        raise ValueError(f"Sample rate must be one of: {', '.join(str(r) for r in SAMPLE_RATES)}.")
    if not src.exists():
        raise FileNotFoundError(f"Audio file not found: {src.name}")
    out_dir = out_dir or config.EXPORTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    key = f"{src.stat().st_mtime_ns}|{src.stat().st_size}|{fmt}|{sample_rate}|{normalize}|{trim}"
    digest = hashlib.sha1(key.encode()).hexdigest()[:8]
    out = out_dir / f"{src.stem}_{digest}{FORMATS[fmt]['ext']}"
    if out.exists() and out.stat().st_size > 0:
        return out

    filters = []
    if trim:                                   # trim the start, reverse, trim the (old) end, reverse back
        filters += [_TRIM, "areverse", _TRIM, "areverse"]
    if normalize:
        filters.append(f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11")
    args = ["-i", str(src)]
    if filters:
        args += ["-af", ",".join(filters)]
    # loudnorm upsamples internally, so always set the output rate explicitly
    rate = sample_rate or _source_rate(src)
    args += ["-ar", str(rate), "-ac", "1", *FORMATS[fmt]["args"], *_tags(title), str(out)]
    _run(args)
    return out


def _source_rate(path: Path) -> int:
    import soundfile as sf

    try:
        return int(sf.info(str(path)).samplerate)
    except Exception:
        return 24000


def change_tempo(src: Path, dst: Path, tempo: float) -> None:
    """Speed audio up/down without changing pitch (ffmpeg atempo)."""
    _run(["-i", str(src), "-af", f"atempo={tempo:.4f}", "-c:a", "pcm_s16le", str(dst)])
