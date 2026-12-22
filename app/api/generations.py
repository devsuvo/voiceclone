"""Generation: queue a job, poll it, cancel it, browse history, stream, export and delete."""
from __future__ import annotations

import logging
import math
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, col, func, select

from app import db
from app.api.voices import get_voice_or_404, voice_languages
from app.core import config
from app.core import export as exporter
from app.db import Generation, Voice, get_session, utcnow
from app.engines import get_engine, list_engines
from app.services import storage
from app.services.engine_manager import engine_for_language
from app.services.jobs import jobs
from app.services.synth import plan_chunks

log = logging.getLogger("voiceclone.generations")
router = APIRouter(prefix="/api", tags=["generation"])
ACTIVE = ("queued", "running")


class GenerateRequest(BaseModel):
    voice_id: int
    text: str
    language: Optional[str] = Field(None, description="Language code; defaults to the voice's language.")
    engine: Optional[str] = Field(None, description="Engine name; default: picked from the language.")
    long_mode: bool = Field(False, description="Allow long text (up to long_text_max_chars), generated in chunks.")
    settings: dict[str, Any] = Field(default_factory=dict,
                                     description="Engine settings, e.g. exaggeration, cfg_weight, temperature, seed.")


class ExportRequest(BaseModel):
    format: str = "wav"
    sample_rate: Optional[int] = None
    normalize: bool = True
    trim: bool = True


def generation_out(g: Generation, voice_name: str | None = None) -> dict:
    position = jobs.position(g.id) if g.status in ACTIVE else None
    return {
        "id": g.id, "job_id": g.id, "voice_id": g.voice_id, "voice_name": voice_name,
        "text": g.text, "language": g.language, "engine": g.engine, "settings": g.settings or {},
        "output_path": g.output_path, "duration_sec": g.duration_sec, "gen_time_sec": g.gen_time_sec,
        "status": g.status, "position": position, "error": g.error,
        "long_mode": g.long_mode, "chunks_total": g.chunks_total, "chunks_done": g.chunks_done,
        "cancelling": jobs.is_cancelling(g.id) if g.status == "running" else False,
        "batch_id": g.batch_id, "batch_index": g.batch_index,
        "created_at": db.iso(g.created_at),
        "audio_url": f"/api/generations/{g.id}/audio" if g.status == "done" else None,
    }


def get_generation_or_404(gen_id: int, session: Session) -> Generation:
    gen = session.get(Generation, gen_id)
    if gen is None or gen.deleted_at is not None:
        raise HTTPException(404, f"Generation {gen_id} was not found.")
    return gen


def resolve_engine(engine_name: str | None, language: str):
    """Return (engine, language) or raise a 400 with a clear message."""
    try:
        if engine_name:
            if engine_name.lower() not in list_engines():
                raise ValueError(f"Unknown engine '{engine_name}'. Available: {', '.join(list_engines())}.")
            engine = get_engine(engine_name)
        else:
            engine = get_engine(engine_for_language(language))
        return engine, engine.check_language(language)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def default_language(voice: Voice, engine_name: str | None = None) -> str:
    """The voice's first language that an installed engine (or the named engine) can speak."""
    codes = voice_languages(voice)
    names = [engine_name.lower()] if engine_name and engine_name.lower() in list_engines() else list_engines()
    for code in codes:
        for name in names:
            try:
                if code in get_engine(name).supported_languages():
                    return code
            except Exception:
                continue
    return codes[0]


def queue_generation(session: Session, voice: Voice, engine, text: str, language: str, settings: dict,
                     long_mode: bool = False, **extra) -> tuple[Generation, int]:
    out_path = storage.new_output_path(voice.name)
    gen = Generation(voice_id=voice.id, text=text, language=language, engine=engine.name, settings=settings,
                     output_path=db.to_rel(out_path), status="queued", long_mode=long_mode,
                     chunks_total=len(plan_chunks(engine, text, language)), **extra)
    session.add(gen)
    session.commit()
    session.refresh(gen)
    return gen, jobs.submit(gen.id)


@router.post("/generate", status_code=202)
def generate(req: GenerateRequest, session: Session = Depends(get_session)):
    voice = get_voice_or_404(req.voice_id, session)
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "Text is empty. Type something to speak.")
    limit = config.LONG_TEXT_MAX_CHARS if req.long_mode else config.MAX_TEXT_CHARS
    if len(text) > limit:
        hint = "" if req.long_mode else " Turn on Long text mode for longer text."
        raise HTTPException(400, f"Text is too long: {len(text)} characters. The limit is {limit}.{hint}")
    engine, language = resolve_engine(req.engine, req.language or default_language(voice, req.engine))
    try:
        settings = engine.validate_settings(req.settings)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    gen, position = queue_generation(session, voice, engine, text, language, settings, req.long_mode)
    log.info("Job %s queued at position %s (%d chunk(s))", gen.id, position, gen.chunks_total)
    return {"job_id": gen.id, "status": "queued", "position": position, "engine": engine.name,
            "chunks_total": gen.chunks_total, "status_url": f"/api/jobs/{gen.id}"}


@router.get("/jobs/{job_id}")
def job_status(job_id: int, session: Session = Depends(get_session)):
    gen = get_generation_or_404(job_id, session)
    out = generation_out(gen)
    keys = ("job_id", "status", "position", "gen_time_sec", "duration_sec", "error", "audio_url", "voice_id",
            "created_at", "engine", "long_mode", "chunks_total", "chunks_done", "cancelling")
    return {k: out[k] for k in keys} | {"generation_id": gen.id}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: int, session: Session = Depends(get_session)):
    gen = get_generation_or_404(job_id, session)
    if gen.status not in ACTIVE:
        raise HTTPException(409, f"This job is already {gen.status}.")
    result = jobs.cancel(job_id)
    message = {"cancelled": "Job cancelled.",
               "cancelling": "Stopping. The job ends as soon as the current chunk is finished.",
               "not_active": "This job is no longer running."}[result]
    return {"ok": True, "result": result, "message": message}


@router.get("/generations")
def list_generations(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    voice_id: Optional[int] = None,
    q: Optional[str] = Query(None, description="Search in the text"),
    include_batch: bool = Query(False, description="Also list clips that belong to a batch"),
    session: Session = Depends(get_session),
):
    where = [col(Generation.deleted_at).is_(None)]
    if not include_batch:
        where.append(col(Generation.batch_id).is_(None))
    if voice_id is not None:
        where.append(Generation.voice_id == voice_id)
    if q and q.strip():
        where.append(col(Generation.text).ilike(f"%{q.strip()}%"))
    total = session.exec(select(func.count()).select_from(Generation).where(*where)).one()
    rows = session.exec(
        select(Generation, Voice.name).join(Voice, Voice.id == Generation.voice_id, isouter=True)
        .where(*where).order_by(col(Generation.created_at).desc(), col(Generation.id).desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {"items": [generation_out(g, name) for g, name in rows], "total": total, "page": page,
            "page_size": page_size, "pages": max(1, math.ceil(total / page_size))}


@router.get("/generations/{gen_id}")
def get_generation(gen_id: int, session: Session = Depends(get_session)):
    gen = get_generation_or_404(gen_id, session)
    voice = session.get(Voice, gen.voice_id)
    return generation_out(gen, voice.name if voice else None)


def _done_file(gen_id: int, session: Session):
    gen = get_generation_or_404(gen_id, session)
    if gen.status != "done":
        raise HTTPException(409, f"This generation is not ready yet (status: {gen.status}).")
    path = db.to_abs(gen.output_path)
    if not path.exists():
        raise HTTPException(404, "The audio file is missing.")
    return gen, path


@router.get("/generations/{gen_id}/audio")
def generation_audio(gen_id: int, download: bool = False, session: Session = Depends(get_session)):
    _, path = _done_file(gen_id, session)
    return FileResponse(path, media_type="audio/wav", filename=path.name,
                        content_disposition_type="attachment" if download else "inline")


@router.get("/export/options")
def export_options():
    return {"formats": [{"value": k, "label": v["label"]} for k, v in exporter.FORMATS.items()],
            "sample_rates": exporter.SAMPLE_RATES, "target_lufs": exporter.TARGET_LUFS,
            "defaults": {"format": "wav", "sample_rate": None, "normalize": True, "trim": True}}


@router.post("/generations/{gen_id}/export")
def export_generation(gen_id: int, req: ExportRequest, session: Session = Depends(get_session)):
    """Prepare an export and return its size, so the UI can show it before the download."""
    gen, path = _done_file(gen_id, session)
    try:
        out = exporter.export_audio(path, req.format, req.sample_rate, req.normalize, req.trim, title=gen.text[:80])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        log.exception("Export failed for generation %s", gen_id)
        raise HTTPException(500, "The export failed. Check that ffmpeg is installed; details are in the log.") from exc
    import soundfile as sf

    info = sf.info(str(out)) if out.suffix != ".mp3" else None
    return {"file": out.name, "format": req.format.lower(), "size_bytes": out.stat().st_size,
            "sample_rate": info.samplerate if info else (req.sample_rate or None),
            "download_url": f"/api/exports/{out.name}"}


@router.get("/exports/{name}")
def download_export(name: str):
    path = (config.EXPORTS_DIR / name).resolve()
    if path.parent != config.EXPORTS_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "This export no longer exists. Prepare it again.")
    media = next((f["media_type"] for f in exporter.FORMATS.values() if f["ext"] == path.suffix), "application/octet-stream")
    return FileResponse(path, media_type=media, filename=path.name)


@router.delete("/generations/{gen_id}")
def delete_generation(gen_id: int, session: Session = Depends(get_session)):
    gen = get_generation_or_404(gen_id, session)
    if gen.status == "running":
        raise HTTPException(409, "This job is running right now. Cancel it or wait for it to finish, then delete it.")
    if gen.status == "queued":
        jobs.cancel(gen_id)
        session.refresh(gen)
    path = db.to_abs(gen.output_path)
    storage.release_reservation(path)
    trashed = storage.move_to_trash(path, "outputs") if gen.output_path else None
    gen.deleted_at = utcnow()
    session.add(gen)
    session.commit()
    return {"ok": True, "id": gen_id, "trashed_to": db.to_rel(trashed) if trashed else None,
            "message": "Generation moved to trash."}
