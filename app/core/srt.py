"""Batch input parsing (.txt / .srt) and timestamp-aligned track building."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

MAX_SPEEDUP = 1.15
_TIME_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")
_TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]*\}")


@dataclass
class Cue:
    index: int
    text: str
    start_ms: int | None = None
    end_ms: int | None = None


def _ms(h: str, m: str, s: str, frac: str) -> int:
    return (int(h) * 3600 + int(m) * 60 + int(s)) * 1000 + int(frac.ljust(3, "0"))


def parse_srt(content: str) -> list[Cue]:
    """Parse SubRip text. Raises ValueError with a clear message when nothing usable is found."""
    content = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", content):
        lines = [ln.strip() for ln in block.strip().split("\n") if ln.strip()]
        for i, line in enumerate(lines):
            m = _TIME_RE.search(line)
            if not m:
                continue
            start, end = _ms(*m.groups()[:4]), _ms(*m.groups()[4:])
            text = _TAG_RE.sub("", " ".join(lines[i + 1:])).strip()
            if text and end > start:
                cues.append(Cue(len(cues) + 1, text, start, end))
            break
    if not cues:
        raise ValueError("No subtitles found. The file does not look like a valid .srt file.")
    cues.sort(key=lambda c: c.start_ms or 0)
    for n, cue in enumerate(cues, start=1):
        cue.index = n
    return cues


def parse_txt(content: str) -> list[Cue]:
    """One non-empty line = one clip."""
    lines = [ln.strip() for ln in content.lstrip("\ufeff").splitlines() if ln.strip()]
    if not lines:
        raise ValueError("The text file is empty. Put one sentence on each line.")
    return [Cue(i, line) for i, line in enumerate(lines, start=1)]


def plan_alignment(cues: list[tuple[int, int, float]]) -> list[dict]:
    """Decide how each clip fits its slot.

    ``cues``: (start_ms, end_ms, clip_seconds) in time order. The slot of a
    clip runs from its start to the start of the next subtitle (the last clip
    has no limit). A clip longer than its slot is sped up, at most 1.15x, and
    flagged; if it is still too long it is flagged ``overflow`` as well.
    """
    plan = []
    for i, (start_ms, _end_ms, seconds) in enumerate(cues):
        slot = (cues[i + 1][0] - start_ms) / 1000 if i + 1 < len(cues) else None
        tempo, flags = 1.0, []
        if slot is not None and slot > 0 and seconds > slot + 0.02:
            tempo = min(MAX_SPEEDUP, seconds / slot)
            flags.append("sped_up")
            if seconds / tempo > slot + 0.02:
                flags.append("overflow")
        plan.append({"start_ms": start_ms, "slot_sec": slot, "clip_sec": round(seconds, 3),
                     "tempo": round(tempo, 4), "final_sec": round(seconds / tempo, 3), "flags": flags})
    return plan


def build_aligned_track(items: list[tuple[int, int, Path]], out_path: Path, sample_rate: int,
                        work_dir: Path) -> list[dict]:
    """Place each clip at its subtitle start time on one full-length track.

    ``items``: (start_ms, end_ms, wav_path) in time order. Returns the plan
    (one dict per clip, with ``tempo`` and ``flags``).
    """
    from app.core.export import change_tempo

    durations = [float(sf.info(str(p)).duration) for _, _, p in items]
    plan = plan_alignment([(s, e, d) for (s, e, _), d in zip(items, durations)])
    work_dir.mkdir(parents=True, exist_ok=True)
    clips: list[np.ndarray] = []
    for n, ((_, _, path), step) in enumerate(zip(items, plan)):
        source = path
        if step["tempo"] > 1.0:
            source = work_dir / f"tempo_{n}.wav"
            change_tempo(path, source, step["tempo"])
        audio, sr = sf.read(str(source), dtype="float32", always_2d=False)
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if sr != sample_rate:
            import librosa

            audio = librosa.resample(audio, orig_sr=sr, target_sr=sample_rate)
        step["final_sec"] = round(len(audio) / sample_rate, 3)
        clips.append(audio)
        if source != path:
            source.unlink(missing_ok=True)

    total = max(int(step["start_ms"] * sample_rate / 1000) + len(clip) for step, clip in zip(plan, clips))
    track = np.zeros(total, dtype=np.float32)
    for step, clip in zip(plan, clips):
        at = int(step["start_ms"] * sample_rate / 1000)
        track[at:at + len(clip)] += clip           # an "overflow" clip overlaps the next one
    np.clip(track, -1.0, 1.0, out=track)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), track, sample_rate, subtype="PCM_16")
    return plan
