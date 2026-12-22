"""Voice packs: move a saved voice to another computer (for example Windows -> Mac).

A voice pack is a small zip, ``<Name>.voicepack.zip``, holding ``voice.json`` (name,
languages, consent record) and ``reference.wav`` (the cleaned reference clip).
Voices are private, so they are never stored in git: copy the pack by hand
(AirDrop, USB, Google Drive) instead.

Import: put the pack in the ``voice_import/`` folder of the app (the Mac launcher
also picks packs up from ~/Downloads). The app imports it on start and moves the
zip to ``voice_import/imported/``. A pack whose voice already exists is skipped.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import zipfile
from pathlib import Path

import soundfile as sf
from sqlmodel import Session, col, select

from app import db
from app.core import config
from app.db import ConsentLog, Voice

log = logging.getLogger("voiceclone.voicepacks")

PACK_SUFFIX = ".voicepack.zip"
PACK_FORMAT = 1
IMPORT_DIR = (config.DATA_DIR / "voice_import") if os.environ.get("VOICE_CLONE_DATA_DIR") else (config.ROOT_DIR / "voice_import")
MAX_WAV_BYTES = 50 * 1024 * 1024


def pack_name(voice: Voice) -> str:
    safe = re.sub(r"[^A-Za-z0-9._ -]+", "", voice.name).strip() or f"voice-{voice.id}"
    return safe + PACK_SUFFIX


def export_voice(session: Session, voice: Voice, out_dir: Path) -> Path:
    """Write ``<name>.voicepack.zip`` for one voice into ``out_dir`` and return its path."""
    ref = config.DATA_DIR / voice.ref_audio_path
    if not voice.ref_audio_path or not ref.is_file():
        raise FileNotFoundError(f"The reference clip of '{voice.name}' is missing ({ref}).")
    logs = session.exec(select(ConsentLog).where(ConsentLog.voice_id == voice.id).order_by(col(ConsentLog.id))).all()
    meta = {
        "format": PACK_FORMAT,
        "app_version": config.APP_VERSION,
        "name": voice.name,
        "description": voice.description,
        "language": voice.language,
        "duration_sec": voice.duration_sec,
        "sample_rate": voice.sample_rate,
        "favorite": voice.favorite,
        "consent_confirmed": bool(voice.consent_confirmed),
        "consent_note": voice.consent_note,
        "consent_log": [{"action": e.action, "confirmed_by": e.confirmed_by, "note": e.note,
                         "at": db.iso(e.created_at)} for e in logs],
        "exported_at": db.iso(db.utcnow()),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / pack_name(voice)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("voice.json", json.dumps(meta, ensure_ascii=False, indent=2))
        z.write(ref, "reference.wav")
    return out


def import_pack(session: Session, path: Path) -> tuple[str, Voice | None]:
    """Import one pack. Returns (status, voice): status is 'imported' or 'exists'."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if not {"voice.json", "reference.wav"} <= names:
            raise ValueError("not a voice pack (voice.json / reference.wav missing)")
        meta = json.loads(z.read("voice.json").decode("utf-8"))
        if z.getinfo("reference.wav").file_size > MAX_WAV_BYTES:
            raise ValueError("reference.wav is too large")
        wav_bytes = z.read("reference.wav")
    if int(meta.get("format", 0)) != PACK_FORMAT:
        raise ValueError(f"unknown pack format {meta.get('format')}")
    if not meta.get("consent_confirmed"):
        raise ValueError("the pack has no consent confirmation; it was not imported")
    name = str(meta.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("the pack has no voice name")
    info = sf.info(io.BytesIO(wav_bytes))          # raises if the clip is not valid audio

    existing = session.exec(select(Voice).where(Voice.name == name, col(Voice.deleted_at).is_(None))).first()
    if existing is not None:
        return "exists", existing

    voice = Voice(name=name, description=str(meta.get("description") or ""),
                  language=str(meta.get("language") or "en"), consent_confirmed=True,
                  consent_note=str(meta.get("consent_note") or ""), favorite=bool(meta.get("favorite")))
    session.add(voice)
    session.commit()
    session.refresh(voice)
    voice_dir = config.VOICES_DIR / str(voice.id)
    voice_dir.mkdir(parents=True, exist_ok=True)
    ref = voice_dir / "reference.wav"
    ref.write_bytes(wav_bytes)
    voice.ref_audio_path = db.to_rel(ref)
    voice.duration_sec = round(float(meta.get("duration_sec") or info.duration), 2)
    voice.sample_rate = int(info.samplerate)
    session.add(voice)
    for entry in meta.get("consent_log") or []:
        session.add(ConsentLog(voice_id=voice.id, action=str(entry.get("action") or "created")[:40],
                               confirmed_by=str(entry.get("confirmed_by") or "")[:80],
                               note=f"{entry.get('note') or ''} (original record {entry.get('at') or ''})".strip()[:300]))
    session.add(ConsentLog(voice_id=voice.id, action="imported", note=f"Imported from {path.name}"[:300]))
    session.commit()
    session.refresh(voice)
    return "imported", voice


def import_folder(folder: Path = IMPORT_DIR) -> list[str]:
    """Import every pack in ``folder``; processed zips move to ``folder/imported``. Never raises."""
    messages: list[str] = []
    if not folder.is_dir():
        return messages
    for path in sorted(folder.glob("*" + PACK_SUFFIX)):
        try:
            with Session(db.engine) as session:
                status, voice = import_pack(session, path)
            msg = f"Voice '{voice.name}' {'imported' if status == 'imported' else 'already exists, skipped'} ({path.name})"
            done = folder / "imported"
            done.mkdir(exist_ok=True)
            shutil.move(str(path), str(done / path.name))
        except Exception as exc:  # a bad pack must not stop the app
            msg = f"Could not import {path.name}: {exc}"
            log.warning(msg)
        log.info(msg)
        messages.append(msg)
    return messages
