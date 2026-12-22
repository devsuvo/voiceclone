"""Voice library: upload, list, edit, trash and stream reference clips."""
from __future__ import annotations

import logging
import shutil
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlmodel import Session, col, func, or_, select

from app import db
from app.core import config
from app.core.audio_utils import clean_reference
from app.db import ConsentLog, Preset, Voice, get_session, utcnow
from app.engines import get_engine
from app.services import storage

log = logging.getLogger("voiceclone.voices")
router = APIRouter(prefix="/api/voices", tags=["voices"])

CONSENT_ERROR = ("Consent is required: confirm that this is your own voice, or that you have the "
                 "owner's permission to clone it (consent_confirmed must be true).")


def log_consent(session: Session, voice: Voice, action: str, confirmed_by: str = "", note: str = "") -> None:
    session.add(ConsentLog(voice_id=voice.id, action=action, confirmed_by=confirmed_by.strip()[:80], note=note.strip()[:300]))


def consent_log_out(entries) -> list[dict]:
    return [{"id": e.id, "action": e.action, "confirmed_by": e.confirmed_by, "note": e.note, "at": db.iso(e.created_at)}
            for e in entries]


def consent_logs(session: Session, voice_ids: list[int]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {i: [] for i in voice_ids}
    if voice_ids:
        rows = session.exec(select(ConsentLog).where(col(ConsentLog.voice_id).in_(voice_ids))
                            .order_by(col(ConsentLog.id).desc())).all()
        for e in rows:
            out[e.voice_id].extend(consent_log_out([e]))
    return out


def voice_out(v: Voice, warnings: list[str] | None = None, log: list[dict] | None = None) -> dict:
    data = {
        "id": v.id, "name": v.name, "description": v.description, "language": v.language,
        "languages": voice_languages(v),
        "ref_audio_path": v.ref_audio_path, "duration_sec": v.duration_sec, "sample_rate": v.sample_rate,
        "consent_confirmed": v.consent_confirmed, "consent_note": v.consent_note,
        "favorite": bool(v.favorite), "default_preset_id": v.default_preset_id,
        "created_at": db.iso(v.created_at), "updated_at": db.iso(v.updated_at),
        "audio_url": f"/api/voices/{v.id}/audio?v={int(v.updated_at.timestamp())}",
    }
    if warnings is not None:
        data["warnings"] = warnings
    if log is not None:
        data["consent_log"] = log
    return data


def clean_languages(value: str | None) -> str:
    """'English, bn' style input -> 'en,bn' (lower-case codes, no duplicates). A voice may speak several languages."""
    import re

    codes = [c for c in re.split(r"[,+\s]+", (value or "").lower()) if re.fullmatch(r"[a-z]{2,3}", c)]
    return ",".join(dict.fromkeys(codes)) or "en"


def voice_languages(voice: Voice) -> list[str]:
    return [c for c in (voice.language or "en").split(",") if c]


def get_voice_or_404(voice_id: int, session: Session) -> Voice:
    voice = session.get(Voice, voice_id)
    if voice is None or voice.deleted_at is not None:
        raise HTTPException(404, f"Voice {voice_id} was not found.")
    return voice


def _check_extension(file: UploadFile) -> str:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in config.ALLOWED_AUDIO_EXTENSIONS:
        allowed = ", ".join(sorted(e.lstrip(".") for e in config.ALLOWED_AUDIO_EXTENSIONS))
        raise HTTPException(400, f"Unsupported file type '{ext or 'unknown'}'. Upload one of: {allowed}.")
    return ext


def _save_upload(file: UploadFile, ext: str) -> Path:
    tmp_dir = config.VOICES_DIR / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f"{uuid.uuid4().hex}{ext}"
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    size = 0
    with tmp.open("wb") as out:
        while chunk := file.file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                out.close()
                tmp.unlink(missing_ok=True)
                raise HTTPException(413, f"File is too large (limit {config.MAX_UPLOAD_MB} MB).")
            out.write(chunk)
    if size == 0:
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, "The uploaded file is empty.")
    return tmp


def _clean_into(tmp: Path, ext: str, voice_dir: Path):
    """Clean the upload into <voice_dir>/reference.wav and keep the original beside it."""
    sample_rate = get_engine(config.DEFAULT_ENGINE).sample_rate
    staging = voice_dir.parent / "_tmp" / f"{uuid.uuid4().hex}.wav"
    try:
        result = clean_reference(tmp, sample_rate, out_path=staging)
    except Exception as exc:
        log.warning("Could not read uploaded audio: %s", exc)
        staging.unlink(missing_ok=True)
        raise HTTPException(400, "Could not read this audio file. It may be damaged or not a real audio file.") from exc
    if result.duration < config.REF_HARD_MIN_SECONDS:
        staging.unlink(missing_ok=True)
        raise HTTPException(400, f"The clip has only {result.duration:.1f} s of sound after trimming silence. "
                                 f"Record at least {config.REF_MIN_SECONDS:.0f} s of clear speech.")
    voice_dir.mkdir(parents=True, exist_ok=True)
    for old in voice_dir.glob("original.*"):
        old.unlink(missing_ok=True)
    shutil.move(str(staging), str(voice_dir / "reference.wav"))
    shutil.copyfile(str(tmp), str(voice_dir / f"original{ext}"))
    result.path = voice_dir / "reference.wav"
    return result


@router.post("", status_code=201)
def create_voice(
    file: UploadFile = File(..., description="Reference clip: mp3 / wav / m4a / ogg / webm"),
    name: str = Form(...),
    language: str = Form("en"),
    description: str = Form(""),
    consent_confirmed: bool = Form(False),
    consent_note: str = Form(""),
    confirmed_by: str = Form("", description="Name of the person who confirms consent"),
    session: Session = Depends(get_session),
):
    if not consent_confirmed:
        raise HTTPException(400, CONSENT_ERROR)
    name = name.strip()
    if not name:
        raise HTTPException(400, "Name is required.")
    ext = _check_extension(file)
    tmp = _save_upload(file, ext)
    voice = Voice(name=name[:80], description=description.strip(), language=clean_languages(language),
                  consent_confirmed=True, consent_note=consent_note.strip())
    session.add(voice)
    session.commit()
    session.refresh(voice)
    try:
        result = _clean_into(tmp, ext, config.VOICES_DIR / str(voice.id))
    except HTTPException:
        session.delete(voice)
        session.commit()
        raise
    finally:
        tmp.unlink(missing_ok=True)
    voice.ref_audio_path = db.to_rel(result.path)
    voice.duration_sec = round(result.duration, 2)
    voice.sample_rate = result.sample_rate
    session.add(voice)
    log_consent(session, voice, "created", confirmed_by, voice.consent_note)
    session.commit()
    session.refresh(voice)
    log.info("Voice %s created (%s, %.1f s)", voice.id, voice.name, voice.duration_sec)
    return voice_out(voice, result.warnings, consent_logs(session, [voice.id])[voice.id])


@router.get("")
def list_voices(q: Optional[str] = Query(None, description="Search name / description"),
                session: Session = Depends(get_session)):
    stmt = select(Voice).where(col(Voice.deleted_at).is_(None))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(col(Voice.name).ilike(like), col(Voice.description).ilike(like)))
    voices = session.exec(stmt.order_by(col(Voice.favorite).desc(), col(Voice.created_at).desc())).all()
    logs = consent_logs(session, [v.id for v in voices])
    return {"items": [voice_out(v, log=logs[v.id]) for v in voices], "total": len(voices)}


@router.get("/{voice_id}")
def get_voice(voice_id: int, session: Session = Depends(get_session)):
    voice = get_voice_or_404(voice_id, session)
    return voice_out(voice, log=consent_logs(session, [voice.id])[voice.id])


@router.get("/{voice_id}/consent-log")
def voice_consent_log(voice_id: int, session: Session = Depends(get_session)):
    voice = get_voice_or_404(voice_id, session)
    return {"items": consent_logs(session, [voice.id])[voice.id]}


@router.patch("/{voice_id}")
def update_voice(
    voice_id: int,
    name: Optional[str] = Form(None),
    language: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    consent_note: Optional[str] = Form(None),
    consent_confirmed: bool = Form(False),
    confirmed_by: str = Form(""),
    favorite: Optional[bool] = Form(None),
    default_preset_id: Optional[str] = Form(None, description="Preset id, or an empty string to clear it"),
    file: Optional[UploadFile] = File(None, description="New reference clip (optional)"),
    session: Session = Depends(get_session),
):
    voice = get_voice_or_404(voice_id, session)
    warnings: list[str] | None = None
    if favorite is not None:
        voice.favorite = favorite
    if default_preset_id is not None:
        if default_preset_id.strip() in ("", "none", "null"):
            voice.default_preset_id = None
        else:
            if not default_preset_id.strip().isdigit() or session.get(Preset, int(default_preset_id)) is None:
                raise HTTPException(400, "That preset does not exist.")
            voice.default_preset_id = int(default_preset_id)
    if name is not None:
        if not name.strip():
            raise HTTPException(400, "Name cannot be empty.")
        voice.name = name.strip()[:80]
    if language is not None and language.strip():
        voice.language = clean_languages(language)
    if description is not None:
        voice.description = description.strip()
    if consent_note is not None and consent_note.strip() != voice.consent_note:
        voice.consent_note = consent_note.strip()
        if not (file is not None and file.filename):
            log_consent(session, voice, "note_updated", confirmed_by, voice.consent_note)
    if file is not None and file.filename:
        if not consent_confirmed:
            raise HTTPException(400, CONSENT_ERROR)
        ext = _check_extension(file)
        tmp = _save_upload(file, ext)
        try:
            result = _clean_into(tmp, ext, config.VOICES_DIR / str(voice.id))
        finally:
            tmp.unlink(missing_ok=True)
        voice.ref_audio_path = db.to_rel(result.path)
        voice.duration_sec = round(result.duration, 2)
        voice.sample_rate = result.sample_rate
        warnings = result.warnings
        log_consent(session, voice, "clip_replaced", confirmed_by, voice.consent_note)
    voice.updated_at = utcnow()
    session.add(voice)
    session.commit()
    session.refresh(voice)
    return voice_out(voice, warnings, consent_logs(session, [voice.id])[voice.id])


@router.delete("/{voice_id}")
def delete_voice(voice_id: int, session: Session = Depends(get_session)):
    voice = get_voice_or_404(voice_id, session)
    trashed = storage.move_to_trash(config.VOICES_DIR / str(voice.id), "voices")
    voice.deleted_at = utcnow()
    session.add(voice)
    session.commit()
    log.info("Voice %s moved to trash", voice_id)
    return {"ok": True, "id": voice_id, "trashed_to": db.to_rel(trashed) if trashed else None,
            "message": "Voice moved to trash."}


@router.get("/{voice_id}/audio")
def voice_audio(voice_id: int, session: Session = Depends(get_session)):
    voice = get_voice_or_404(voice_id, session)
    path = db.to_abs(voice.ref_audio_path)
    if not voice.ref_audio_path or not path.exists():
        raise HTTPException(404, "The reference clip file is missing.")
    return FileResponse(path, media_type="audio/wav", filename=f"{storage.slugify(voice.name)}_reference.wav",
                        content_disposition_type="inline")
