"""Keeps ONE engine in memory at a time. Switching unloads the old engine first."""
from __future__ import annotations

import logging
import threading

from app.core import config
from app.engines import VoiceEngine, get_engine, list_engines, loaded_engines

log = logging.getLogger("voiceclone.engines")


LAST_ENGINE_FILE = config.DATA_DIR / "last_engine.txt"


def _remember(name: str) -> None:
    """Remember the engine in use, so the next start loads it first (saves a slow switch on CPU)."""
    try:
        LAST_ENGINE_FILE.write_text(name, encoding="utf-8")
    except OSError:
        pass


def startup_engine() -> str:
    """The engine to load when the app starts: the one used last, else the default."""
    import os

    if not os.environ.get("VOICE_CLONE_ENGINE"):
        try:
            name = LAST_ENGINE_FILE.read_text(encoding="utf-8").strip().lower()
            if name in list_engines():
                return name
        except OSError:
            pass
    return config.DEFAULT_ENGINE


class EngineManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.active: str | None = None
        self.switching_to: str | None = None

    def use(self, name: str) -> VoiceEngine:
        """Return the loaded engine ``name``, unloading any other engine first."""
        engine = get_engine(name)
        with self._lock:
            others = [e for e in loaded_engines() if e.name != engine.name and e.is_loaded]
            if engine.is_loaded and not others:
                self.active = engine.name
                return engine
            self.switching_to = engine.name
            try:
                for other in others:
                    log.info("Unloading engine '%s' to make room for '%s'", other.name, engine.name)
                    other.unload()
                engine.ensure_loaded()
                self.active = engine.name
                _remember(engine.name)
            finally:
                self.switching_to = None
            return engine

    def unload_all(self) -> None:
        with self._lock:
            for engine in loaded_engines():
                if engine.is_loaded:
                    engine.unload()
            self.active = None

    def current_name(self) -> str:
        return self.switching_to or self.active or startup_engine()

    def status(self) -> dict:
        name = self.current_name()
        engine = get_engine(name)
        state = "loading" if engine.state == "idle" and (self.switching_to or self.active is None) else engine.state
        if state == "idle":
            state = "loading"
        return {
            "engine": engine,
            "model_state": state,                       # loading | ready | error
            "switching": self.switching_to is not None and self.active not in (None, self.switching_to),
            "switching_to": self.switching_to,
            "active": self.active,
        }


def engine_for_language(language: str, preferred: str | None = None) -> str:
    """Pick the engine for a language: the preferred / default one if it supports it, else the first that does."""
    language = (language or "").lower()
    order = [n for n in (preferred, config.DEFAULT_ENGINE) if n] + list_engines()
    for name in dict.fromkeys(order):
        try:
            if language in get_engine(name).supported_languages():
                return name
        except Exception:
            continue
    raise ValueError(f"No installed engine supports the language '{language}'.")


manager = EngineManager()
