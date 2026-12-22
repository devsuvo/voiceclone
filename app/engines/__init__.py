"""Engine registry.

    from app.engines import get_engine
    engine = get_engine("chatterbox")      # created once, reused afterwards
    wav = engine.clone("data/voices/me.wav", "Hello!", "en")

Register a new engine with ``register_engine("xtts", XttsEngine)`` or by
adding it to ``_REGISTRY`` below. Engines are imported lazily so a missing
optional dependency of one engine never breaks the others.
"""
from __future__ import annotations

import importlib
from typing import Callable

from app.engines.base import VoiceEngine

# name -> "module:ClassName" (lazy) or a VoiceEngine subclass
_REGISTRY: dict[str, str | type[VoiceEngine]] = {
    "chatterbox": "app.engines.chatterbox_engine:ChatterboxEngine",
    # "xtts":   "app.engines.xtts_engine:XttsEngine",       (future)
    # "f5":     "app.engines.f5_engine:F5Engine",           (future)
    "banglabox": "app.engines.banglabox_engine:BanglaBoxEngine",   # Bangla (models/banglabox)
}

_INSTANCES: dict[str, VoiceEngine] = {}


def register_engine(name: str, engine_cls: str | type[VoiceEngine]) -> None:
    _REGISTRY[name.lower()] = engine_cls


def list_engines() -> list[str]:
    return sorted(_REGISTRY)


def loaded_engines() -> list[VoiceEngine]:
    """Engine instances created so far (loaded or not)."""
    return list(_INSTANCES.values())


def _resolve(name: str) -> type[VoiceEngine]:
    target = _REGISTRY[name]
    if isinstance(target, str):
        module_name, cls_name = target.split(":")
        target = getattr(importlib.import_module(module_name), cls_name)
        _REGISTRY[name] = target
    return target


def get_engine(name: str = "chatterbox", **kwargs) -> VoiceEngine:
    """Return the (single, cached) engine instance for ``name``.

    The model itself is loaded lazily on the first ``clone()`` call
    (or explicitly with ``engine.ensure_loaded()``).
    """
    key = name.lower()
    if key not in _REGISTRY:
        raise KeyError(f"Unknown engine '{name}'. Available: {', '.join(list_engines())}")
    if key not in _INSTANCES:
        _INSTANCES[key] = _resolve(key)(**kwargs)
    return _INSTANCES[key]


__all__ = ["VoiceEngine", "get_engine", "list_engines", "loaded_engines", "register_engine"]
