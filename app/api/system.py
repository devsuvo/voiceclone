"""System endpoints: health and engine descriptions."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core import config
from app.engines import get_engine, list_engines
from app.services.engine_manager import manager
from app.services.jobs import jobs

router = APIRouter(prefix="/api", tags=["system"])
log = logging.getLogger("voiceclone.system")


class OpenFolderRequest(BaseModel):
    target: Literal["outputs", "data", "logs"] = "outputs"


def open_in_file_manager(path) -> None:
    """Show a folder in the PC's file manager (the server runs on the user's own PC)."""
    if sys.platform == "win32":
        os.startfile(str(path))  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


@router.post("/system/open-folder")
def open_folder(req: OpenFolderRequest):
    """Open one of the app's own folders. Only these fixed targets are allowed."""
    path = {"outputs": config.OUTPUTS_DIR, "data": config.DATA_DIR, "logs": config.LOGS_DIR}[req.target]
    path.mkdir(parents=True, exist_ok=True)
    try:
        open_in_file_manager(path)
    except Exception as exc:
        log.exception("Could not open folder %s", path)
        raise HTTPException(500, "Could not open the folder on this PC.") from exc
    return {"ok": True, "path": str(path)}


@router.get("/health")
def health():
    st = manager.status()
    engine = st["engine"]
    return {
        "status": "ok",
        "app": "Voice Clone",
        "version": config.APP_VERSION,
        "device": config.device_info(engine.device_if_known),
        "engine": {"name": engine.name, "label": engine.label, "watermarked": engine.watermarked},
        "model_state": st["model_state"],           # loading | ready | error
        "switching": st["switching"],               # true while one engine is swapped for another
        "switching_to": st["switching_to"],
        "model_error": engine.error,
        "model_load_seconds": round(engine.load_seconds, 1) if engine.load_seconds else None,
        "queue_size": jobs.size(),
        "max_text_chars": config.MAX_TEXT_CHARS,
        "long_text_max_chars": config.LONG_TEXT_MAX_CHARS,
        "data_dir": str(config.DATA_DIR),
        "consent_notice": config.CONSENT_NOTICE,
    }


@router.get("/engines")
def engines():
    items = []
    for name in list_engines():
        try:
            engine = get_engine(name)
            items.append(engine.describe() | {"loaded": engine.is_loaded})
        except Exception as exc:                    # an engine with a missing dependency
            log.warning("Engine '%s' is not available: %s", name, exc)
            items.append({"name": name, "label": name, "available": False, "languages": [], "settings": [],
                          "error": "This engine is not installed correctly."})
    voice_languages = {}
    for item in items:
        for lang in item.get("languages", []):
            voice_languages.setdefault(lang["code"], lang["name"])
    ready = set(voice_languages)
    for code, name in config.EXTRA_VOICE_LANGUAGES.items():
        voice_languages.setdefault(code, name)
    return {"voice_languages": [{"code": c, "name": n, "can_generate": c in ready}
                                for c, n in sorted(voice_languages.items(), key=lambda x: x[1])],
            "default": config.DEFAULT_ENGINE, "active": manager.active, "max_text_chars": config.MAX_TEXT_CHARS,
            "long_text_max_chars": config.LONG_TEXT_MAX_CHARS, "sentence_pause_ms": config.SENTENCE_PAUSE_MS, "items": items}
