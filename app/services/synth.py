"""Text -> one WAV: normalise, split into sentence-aware chunks, generate, join."""
from __future__ import annotations

import logging
import random
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable

import soundfile as sf

from app.core import config
from app.core.chunking import chunk_text, join_audio
from app.core.export import tag_wav
from app.engines.base import Cancelled, VoiceEngine, set_cancel_check

log = logging.getLogger("voiceclone.synth")




def plan_chunks(engine: VoiceEngine, text: str, language: str) -> list[str]:
    """The chunks a text will be generated in (after normalisation)."""
    try:
        text = engine.normalize_text(text, language)
    except Exception:
        log.exception("Text normalisation failed; using the text as typed")
    return chunk_text(text, language, engine.chunk_chars) or [text.strip()]


def synthesize(
    engine: VoiceEngine,
    ref_audio: Path,
    text: str,
    language: str,
    settings: dict[str, Any] | None,
    out_path: Path,
    pause_ms: int | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Generate ``text`` into ``out_path``. Returns {"chunks": n, "seed": seed}."""
    settings = dict(settings or {})
    chunks = plan_chunks(engine, text, language)
    total = len(chunks)
    # one seed for every chunk keeps the voice consistent across a long text
    has_seed = any(s["key"] == "seed" for s in engine.setting_specs())
    if has_seed and settings.get("seed") is None and total > 1:
        settings["seed"] = random.randint(0, 2**31 - 1)
    if on_progress:
        on_progress(0, total)

    work = config.TMP_DIR / f"job_{uuid.uuid4().hex[:10]}"
    work.mkdir(parents=True, exist_ok=True)
    set_cancel_check(should_cancel)          # lets Cancel stop in the middle of a part
    try:
        pieces = []
        for i, chunk in enumerate(chunks):
            if should_cancel and should_cancel():
                raise Cancelled()
            part = engine.clone(ref_audio, chunk, language, {**settings, "out_path": str(work / f"chunk_{i:04d}.wav")})
            audio, sr = sf.read(str(part), dtype="float32", always_2d=False)
            pieces.append(audio if audio.ndim == 1 else audio.mean(axis=1))
            if on_progress:
                on_progress(i + 1, total)
        if should_cancel and should_cancel():
            raise Cancelled()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        joined = join_audio(pieces, sr, config.SENTENCE_PAUSE_MS if pause_ms is None else pause_ms, config.CROSSFADE_MS)
        sf.write(str(out_path), joined, sr, subtype="PCM_16")
    finally:
        set_cancel_check(None)
        shutil.rmtree(work, ignore_errors=True)

    try:                                      # "AI-generated" tag on every output, watermarked or not
        tag_wav(out_path, title=text[:80])
    except Exception:
        log.exception("Could not write the AI-generated tag to %s", out_path.name)
    return {"chunks": total, "seed": settings.get("seed")}
