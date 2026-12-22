"""A tiny engine for tests: no model, no GPU. Writes a short sine tone."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from app.engines.base import VoiceEngine


class FakeEngine(VoiceEngine):
    name = "fake"
    label = "Fake engine (tests)"
    sample_rate = 16000
    watermarked = False
    chunk_chars = 60
    delay = 0.0            # seconds each clone() takes (tests can raise it)

    def __init__(self, device: str | None = None) -> None:
        super().__init__(device or "cpu")
        self._loaded = False
        self.calls: list[dict[str, Any]] = []

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def load(self) -> None:
        self._loaded = True

    def supported_languages(self) -> dict[str, str]:
        return {"en": "English", "fr": "French"}

    def setting_specs(self) -> list[dict[str, Any]]:
        return [
            {"key": "exaggeration", "label": "Exaggeration", "type": "float", "min": 0.25, "max": 2.0,
             "step": 0.05, "default": 0.5, "description": ""},
            {"key": "cfg_weight", "label": "CFG weight", "type": "float", "min": 0.0, "max": 1.0,
             "step": 0.05, "default": 0.5, "description": ""},
            {"key": "temperature", "label": "Temperature", "type": "float", "min": 0.05, "max": 2.0,
             "step": 0.05, "default": 0.8, "description": ""},
            {"key": "seed", "label": "Seed", "type": "int", "min": 0, "max": 4294967295,
             "step": 1, "default": None, "description": ""},
        ]

    def clone(self, ref_audio_path, text, language="en", settings=None) -> Path:
        if not Path(ref_audio_path).exists():
            raise FileNotFoundError(ref_audio_path)
        if "FAIL" in text:
            raise RuntimeError("fake failure")
        self.ensure_loaded()
        opts = dict(settings or {})
        out = self.make_output_path(self.check_language(language), opts.pop("out_path", None))
        self.calls.append({"text": text, "language": language, "settings": opts})
        if self.delay:
            time.sleep(self.delay)
        seconds = max(0.3, len(text) * 0.02)
        t = np.arange(int(seconds * self.sample_rate)) / self.sample_rate
        sf.write(str(out), (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), self.sample_rate, subtype="PCM_16")
        return out
