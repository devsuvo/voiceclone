"""Engine interface. Every voice-clone engine implements this class.

To add a new engine (XTTS-v2, F5-TTS, a Bangla model ...):
  1. create app/engines/<name>_engine.py with a subclass of VoiceEngine
  2. register it in app/engines/__init__.py
Nothing else in the app needs to change.
"""
from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from app.core import config


class Cancelled(Exception):
    """The job was cancelled by the user."""


#: set by the job worker while a clip is generated; lets Cancel stop in the middle of a part
cancel_check = None


def set_cancel_check(fn) -> None:
    global cancel_check
    cancel_check = fn


#: identical speech tokens in a row (25 per second) before a clip is ended as a stuck repetition
REPEAT_LIMIT = 20


def relax_repetition_stop(analyzer_cls) -> None:
    """Stop Chatterbox from ending a clip too early.

    Its alignment analyzer forces the end of speech as soon as the same speech token comes twice
    in a row. That happens in normal speech (a held vowel, a short pause), so sentences were cut
    off. With this guard a clip is ended only after REPEAT_LIMIT identical tokens. The analyzer's
    other end checks (long tail, repeated text) stay as they are.
    """
    if getattr(analyzer_cls, "_vc_relaxed", False):
        return
    original_step = analyzer_cls.step

    def step(self, logits, next_token=None):
        if cancel_check is not None and cancel_check():
            raise Cancelled()
        logits = original_step(self, logits, next_token=None)      # None: skips the 2-token rule
        if next_token is not None:
            token = int(next_token.reshape(-1)[0]) if hasattr(next_token, "reshape") else int(next_token)
            last, run = getattr(self, "_vc_run", (None, 0))
            run = run + 1 if token == last else 1
            self._vc_run = (token, run)
            if run >= REPEAT_LIMIT:
                import torch

                logits = -(2 ** 15) * torch.ones_like(logits)
                logits[..., self.eos_idx] = 2 ** 15
        return logits

    analyzer_cls.step = step
    analyzer_cls._vc_relaxed = True


class VoiceEngine(ABC):
    #: registry key, e.g. "chatterbox"
    name: str = "base"
    #: human-friendly label
    label: str = "Base engine"
    #: sample rate the engine expects for reference audio and produces as output
    sample_rate: int = 24000
    #: True if the engine embeds an audio watermark in its output
    watermarked: bool = False
    #: licence of the model weights (shown on the About page)
    licence: str = ""
    #: longest text (characters) the engine should get in one call; long text is split into chunks
    chunk_chars: int = 250

    def __init__(self, device: str | None = None) -> None:
        self._device = device            # resolved lazily (importing torch is slow)
        self.load_seconds: float | None = None
        self.state: str = "idle"         # idle | loading | ready | error
        self.error: str | None = None
        self._load_lock = threading.Lock()

    @property
    def device(self) -> str:
        if self._device is None:
            self._device = config.get_device()
        return self._device

    @property
    def device_if_known(self) -> str | None:
        """Device without triggering detection (None while still unknown)."""
        return self._device

    @property
    @abstractmethod
    def is_loaded(self) -> bool:
        """True once the model weights are in memory."""

    @abstractmethod
    def load(self) -> None:
        """Load model weights (called lazily; must be safe to call twice)."""

    @abstractmethod
    def clone(self, ref_audio_path: str | Path, text: str, language: str = "en",
              settings: dict[str, Any] | None = None) -> Path:
        """Speak ``text`` in the voice of ``ref_audio_path``; return the WAV path.

        ``settings`` may contain engine knobs (see ``setting_specs``) and
        ``out_path`` (file name or full path for the output WAV).
        """

    @abstractmethod
    def supported_languages(self) -> dict[str, str]:
        """Map of language code -> language name."""

    def unload(self) -> None:
        """Free the model from memory / VRAM. Subclasses drop their references, then call this."""
        import gc

        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            mps = getattr(torch, "mps", None)
            if mps is not None and getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
                mps.empty_cache()
        except Exception:
            pass
        self.state = "idle"

    def normalize_text(self, text: str, language: str = "en") -> str:
        """Hook for language-specific text clean-up (numbers, abbreviations). Must never raise."""
        return text

    def setting_specs(self) -> list[dict[str, Any]]:
        """Describe the tuning knobs so a UI can build sliders from them.

        Each item: key, label, type ('float' | 'int'), min, max, step,
        default (None = optional), description.
        """
        return []

    def default_settings(self) -> dict[str, Any]:
        return {s["key"]: s["default"] for s in self.setting_specs() if s.get("default") is not None}

    def validate_settings(self, settings: dict[str, Any] | None) -> dict[str, Any]:
        """Check ``settings`` against ``setting_specs``; raise ValueError with a clear message."""
        specs = {s["key"]: s for s in self.setting_specs()}
        clean: dict[str, Any] = {}
        for key, value in (settings or {}).items():
            if key not in specs:
                allowed = ", ".join(specs) or "none"
                raise ValueError(f"Unknown setting '{key}' for {self.label}. Allowed settings: {allowed}.")
            spec = specs[key]
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} must be a number (got {value!r}).")
            if spec["type"] == "int":
                if float(value) != int(value):
                    raise ValueError(f"{key} must be a whole number (got {value}).")
                value = int(value)
            else:
                value = float(value)
            if not (spec["min"] <= value <= spec["max"]):
                raise ValueError(f"{key} must be between {spec['min']} and {spec['max']} (got {value}).")
            clean[key] = value
        return clean

    # --- helpers shared by all engines -------------------------------------
    def reference_once(self, model, ref_audio_path: Path) -> str | None:
        """Chatterbox-style models analyse the reference clip on every call (slow on CPU).

        Returns the path the first time a clip is used and ``None`` afterwards, so the model
        reuses the voice it already analysed. Call ``reference_used`` after a successful run.
        """
        key = (str(ref_audio_path), ref_audio_path.stat().st_mtime_ns)
        self._ref_pending = key
        if getattr(self, "_ref_key", None) == key and getattr(model, "conds", None) is not None:
            return None
        self._ref_key = None
        return str(ref_audio_path)

    def reference_used(self) -> None:
        self._ref_key = getattr(self, "_ref_pending", None)

    def ensure_loaded(self) -> None:
        """Load the model once (thread-safe) and track its state."""
        if self.is_loaded and self.state == "ready":
            return
        with self._load_lock:
            if self.is_loaded:
                self.state = "ready"
                return
            self.state, self.error = "loading", None
            t0 = time.perf_counter()
            try:
                _ = self.device
                self.load()
            except Exception as exc:
                self.state, self.error = "error", f"{type(exc).__name__}: {exc}"
                raise
            self.load_seconds = time.perf_counter() - t0
            self.state = "ready"

    def check_language(self, language: str) -> str:
        language = (language or "en").lower()
        if language not in self.supported_languages():
            supported = ", ".join(sorted(self.supported_languages()))
            raise ValueError(f"{self.label} does not support language '{language}'. Supported: {supported}")
        return language

    def make_output_path(self, language: str, out_path: str | Path | None = None) -> Path:
        if out_path:
            p = Path(out_path)
            if not p.is_absolute() and p.parent == Path("."):
                p = config.OUTPUTS_DIR / p
            if p.suffix.lower() != ".wav":
                p = p.with_suffix(".wav")
            p.parent.mkdir(parents=True, exist_ok=True)
            return p
        stamp = time.strftime("%Y%m%d_%H%M%S")
        return config.OUTPUTS_DIR / f"{stamp}_{self.name}_{language}.wav"

    def describe(self) -> dict[str, Any]:
        """Everything a UI needs to know about this engine."""
        return {
            "name": self.name,
            "label": self.label,
            "sample_rate": self.sample_rate,
            "watermarked": self.watermarked,
            "licence": self.licence,
            "chunk_chars": self.chunk_chars,
            "available": True,
            "languages": [{"code": c, "name": n} for c, n in sorted(self.supported_languages().items(), key=lambda x: x[1])],
            "settings": self.setting_specs(),
            "state": self.state,
        }
