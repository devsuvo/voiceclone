"""Presets (saved engine settings) and Batch mode (.txt / .srt -> many clips + zip)."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from app import db
from app.api.generations import default_language, generation_out, queue_generation, resolve_engine
from app.api.voices import get_voice_or_404
from app.core import config
from app.core.srt import parse_srt, parse_txt
from app.db import Batch, Generation, Preset, Voice, get_session, utcnow
from app.engines import get_engine, list_engines
from app.services import storage
from app.services.batches import batch_items
from app.services.jobs import jobs

log = logging.getLogger("voiceclone.library")
router = APIRouter(prefix="/api", tags=["presets and batch"])


# ---------- presets ----------
class PresetIn(BaseModel):
    name: str
    engine: str
    settings: dict[str, Any] = Field(default_factory=dict)


def preset_out(p: Preset) -> dict:
    return {"id": p.id, "name": p.name, "engine": p.engine, "settings": p.settings or {}, "created_at": db.iso(p.created_at)}


def _validated_preset(body: PresetIn) -> tuple[str, str, dict]:
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Give the preset a name.")
    if body.engine.lower() not in list_engines():
        raise HTTPException(400, f"Unknown engine '{body.engine}'.")
    try:
        settings = get_engine(body.engine).validate_settings(body.settings)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return name[:60], body.engine.lower(), settings


@router.get("/presets")
def list_presets(engine: Optional[str] = None, session: Session = Depends(get_session)):
    stmt = select(Preset).order_by(col(Preset.name))
    if engine:
        stmt = stmt.where(Preset.engine == engine.lower())
    return {"items": [preset_out(p) for p in session.exec(stmt).all()]}


@router.post("/presets", status_code=201)
def create_preset(body: PresetIn, session: Session = Depends(get_session)):
    name, engine, settings = _validated_preset(body)
    preset = Preset(name=name, engine=engine, settings=settings)
    session.add(preset)
    session.commit()
    session.refresh(preset)
    return preset_out(preset)


@router.put("/presets/{preset_id}")
def update_preset(preset_id: int, body: PresetIn, session: Session = Depends(get_session)):
    preset = session.get(Preset, preset_id)
    if preset is None:
        raise HTTPException(404, "Preset not found.")
    preset.name, preset.engine, preset.settings = _validated_preset(body)
    session.add(preset)
    session.commit()
    session.refresh(preset)
    return preset_out(preset)


@router.delete("/presets/{preset_id}")
def delete_preset(preset_id: int, session: Session = Depends(get_session)):
    preset = session.get(Preset, preset_id)
    if preset is None:
        raise HTTPException(404, "Preset not found.")
    for voice in session.exec(select(Voice).where(Voice.default_preset_id == preset_id)).all():
        voice.default_preset_id = None
        session.add(voice)
    session.delete(preset)
    session.commit()
    return {"ok": True, "message": "Preset deleted."}


# ---------- batch ----------
def batch_out(session: Session, b: Batch, with_items: bool = False) -> dict:
    items = batch_items(session, b.id)
    counts = {s: sum(1 for g in items if g.status == s) for s in ("queued", "running", "done", "failed", "cancelled")}
    voice = session.get(Voice, b.voice_id)
    out = {
        "id": b.id, "name": b.name, "kind": b.kind, "voice_id": b.voice_id, "voice_name": voice.name if voice else None,
        "engine": b.engine, "language": b.language, "settings": b.settings or {}, "total": b.total,
        "status": b.status, "counts": counts, "error": b.error, "report": b.report or [],
        "flagged": sum(1 for r in (b.report or []) if r.get("flags")),
        "created_at": db.iso(b.created_at),
        "zip_url": f"/api/batches/{b.id}/zip" if b.zip_path else None,
        "zip_size_bytes": db.to_abs(b.zip_path).stat().st_size if b.zip_path and db.to_abs(b.zip_path).exists() else None,
        "track_url": f"/api/batches/{b.id}/track" if b.track_path else None,
    }
    if with_items:
        out["items"] = [generation_out(g) | {"start_ms": g.start_ms, "end_ms": g.end_ms} for g in items]
    return out


def get_batch_or_404(batch_id: int, session: Session) -> Batch:
    batch = session.get(Batch, batch_id)
    if batch is None or batch.deleted_at is not None:
        raise HTTPException(404, f"Batch {batch_id} was not found.")
    return batch


def _refresh_status(session: Session, batch: Batch) -> None:
    if batch.status == "queued" and any(g.status != "queued" for g in batch_items(session, batch.id)):
        batch.status = "running"
        session.add(batch)
        session.commit()


@router.post("/batches", status_code=202)
def create_batch(
    file: UploadFile = File(..., description=".txt (one line = one clip) or .srt"),
    voice_id: int = Form(...),
    language: Optional[str] = Form(None),
    engine: Optional[str] = Form(None),
    settings: str = Form("{}", description="JSON object with engine settings"),
    session: Session = Depends(get_session),
):
    import json

    voice = get_voice_or_404(voice_id, session)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".txt", ".srt"):
        raise HTTPException(400, f"Unsupported file type '{ext or 'unknown'}'. Upload a .txt or .srt file.")
    raw = file.file.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(413, "The file is too large (limit 2 MB).")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("utf-16", errors="ignore") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("latin-1")
    try:
        cues = parse_srt(content) if ext == ".srt" else parse_txt(content)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if len(cues) > config.MAX_BATCH_ITEMS:
        raise HTTPException(400, f"Too many lines: {len(cues)}. The limit is {config.MAX_BATCH_ITEMS} per batch.")
    too_long = next((c for c in cues if len(c.text) > config.LONG_TEXT_MAX_CHARS), None)
    if too_long:
        raise HTTPException(400, f"Line {too_long.index} is too long ({len(too_long.text)} characters).")

    eng, lang = resolve_engine(engine, language or default_language(voice, engine))
    try:
        parsed = json.loads(settings or "{}")
        if not isinstance(parsed, dict):
            raise ValueError("settings must be a JSON object.")
        clean = eng.validate_settings(parsed)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid settings: {exc}") from exc
    # one seed for the whole batch keeps the voice consistent from clip to clip
    if clean.get("seed") is None and any(s["key"] == "seed" for s in eng.setting_specs()):
        import random

        clean["seed"] = random.randint(0, 2**31 - 1)

    batch = Batch(name=Path(file.filename or "batch").stem[:80] or "batch", kind=ext.lstrip("."), voice_id=voice.id,
                  engine=eng.name, language=lang, settings=clean, total=len(cues), status="queued")
    session.add(batch)
    session.commit()
    session.refresh(batch)
    for cue in cues:
        queue_generation(session, voice, eng, cue.text, lang, clean, long_mode=len(cue.text) > config.MAX_TEXT_CHARS,
                         batch_id=batch.id, batch_index=cue.index, start_ms=cue.start_ms, end_ms=cue.end_ms)
    jobs.submit_batch_finalize(batch.id)          # runs after the last clip
    log.info("Batch %s queued: %d clips (%s)", batch.id, len(cues), batch.kind)
    return batch_out(session, batch)


@router.get("/batches")
def list_batches(session: Session = Depends(get_session)):
    batches = session.exec(select(Batch).where(col(Batch.deleted_at).is_(None)).order_by(col(Batch.id).desc())).all()
    for b in batches:
        _refresh_status(session, b)
    return {"items": [batch_out(session, b) for b in batches]}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int, session: Session = Depends(get_session)):
    batch = get_batch_or_404(batch_id, session)
    _refresh_status(session, batch)
    return batch_out(session, batch, with_items=True)


@router.post("/batches/{batch_id}/cancel")
def cancel_batch(batch_id: int, session: Session = Depends(get_session)):
    batch = get_batch_or_404(batch_id, session)
    if batch.status not in ("queued", "running"):
        raise HTTPException(409, f"This batch is already {batch.status}.")
    for gen in batch_items(session, batch_id):
        if gen.status in ("queued", "running"):
            jobs.cancel(gen.id)
    return {"ok": True, "message": "Batch cancelled. Clips that were already finished are kept."}


def _batch_file(batch: Batch, rel: str, missing: str) -> Path:
    path = db.to_abs(rel) if rel else None
    if not path or not path.exists():
        raise HTTPException(404, missing)
    return path


@router.get("/batches/{batch_id}/zip")
def batch_zip(batch_id: int, session: Session = Depends(get_session)):
    batch = get_batch_or_404(batch_id, session)
    path = _batch_file(batch, batch.zip_path, "The zip is not ready yet.")
    return FileResponse(path, media_type="application/zip", filename=path.name)


@router.get("/batches/{batch_id}/track")
def batch_track(batch_id: int, download: bool = False, session: Session = Depends(get_session)):
    batch = get_batch_or_404(batch_id, session)
    path = _batch_file(batch, batch.track_path, "This batch has no full-length track.")
    return FileResponse(path, media_type="audio/wav", filename=path.name,
                        content_disposition_type="attachment" if download else "inline")


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: int, session: Session = Depends(get_session)):
    batch = get_batch_or_404(batch_id, session)
    if batch.status in ("queued", "running"):
        raise HTTPException(409, "This batch is still running. Cancel it first.")
    for gen in batch_items(session, batch_id):
        if gen.deleted_at is None:
            storage.move_to_trash(db.to_abs(gen.output_path), "outputs")
            gen.deleted_at = utcnow()
            session.add(gen)
    storage.move_to_trash(config.BATCHES_DIR / str(batch_id), "batches")
    batch.deleted_at = utcnow()
    session.add(batch)
    session.commit()
    return {"ok": True, "message": "Batch moved to trash."}
