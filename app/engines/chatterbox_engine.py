"""Chatterbox TTS engine (Resemble AI, MIT licence).

Zero-shot voice cloning from a 5-20 s reference clip with the multilingual
model (23 languages). Chatterbox embeds Resemble's Perth watermark in every
generated clip inside ``generate()``; this engine never bypasses it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core import config  # noqa: F401  (must run before HF imports: sets the model cache)
from app.engines.base import VoiceEngine, relax_repetition_stop

# Listed here so languages can be shown without loading the model.
CHATTERBOX_LANGUAGES = {
    "ar": "Arabic", "da": "Danish", "de": "German", "el": "Greek", "en": "English",
    "es": "Spanish", "fi": "Finnish", "fr": "French", "he": "Hebrew", "hi": "Hindi",
    "it": "Italian", "ja": "Japanese", "ko": "Korean", "ms": "Malay", "nl": "Dutch",
    "no": "Norwegian", "pl": "Polish", "pt": "Portuguese", "ru": "Russian",
    "sv": "Swedish", "sw": "Swahili", "tr": "Turkish", "zh": "Chinese",
}


class ChatterboxEngine(VoiceEngine):
    name = "chatterbox"
    label = "Chatterbox Multilingual (Resemble AI)"
    sample_rate = 24000
    watermarked = True
    licence = "MIT"
    chunk_chars = 250

    def __init__(self, device: str | None = None) -> None:
        super().__init__(device)
        self._model = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self._model is not None:
            return
        from chatterbox.models.t3.inference.alignment_stream_analyzer import AlignmentStreamAnalyzer
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS

        relax_repetition_stop(AlignmentStreamAnalyzer)

        self._model = ChatterboxMultilingualTTS.from_pretrained(device=self.device)
        self.sample_rate = int(self._model.sr)
        if getattr(self._model, "watermarker", None) is None:
            raise RuntimeError("Chatterbox watermarker is missing; refusing to generate un-watermarked audio.")

    def unload(self) -> None:
        self._model = None
        self._ref_key = None
        super().unload()

    def supported_languages(self) -> dict[str, str]:
        return dict(CHATTERBOX_LANGUAGES)

    def setting_specs(self) -> list[dict[str, Any]]:
        return [
            {"key": "exaggeration", "label": "Exaggeration", "type": "float", "min": 0.25, "max": 2.0,
             "step": 0.05, "default": 0.5,
             "description": "Emotion intensity. 0.5 is neutral; higher is more dramatic."},
            {"key": "cfg_weight", "label": "CFG weight / pace", "type": "float", "min": 0.0, "max": 1.0,
             "step": 0.05, "default": 0.5,
             "description": "How closely to follow the reference. Lower gives slower, more relaxed pacing."},
            {"key": "temperature", "label": "Temperature", "type": "float", "min": 0.05, "max": 2.0,
             "step": 0.05, "default": 0.8,
             "description": "Randomness. Lower is more stable, higher is more varied."},
            {"key": "seed", "label": "Seed", "type": "int", "min": 0, "max": 4294967295,
             "step": 1, "default": None,
             "description": "Optional. The same seed with the same text and voice repeats the same result."},
        ]

    def clone(self, ref_audio_path: str | Path, text: str, language: str = "en",
              settings: dict[str, Any] | None = None) -> Path:
        import soundfile as sf

        text = (text or "").strip()
        if not text:
            raise ValueError("Text is empty.")
        ref_audio_path = Path(ref_audio_path)
        if not ref_audio_path.exists():
            raise FileNotFoundError(f"Reference audio not found: {ref_audio_path}")
        language = self.check_language(language)

        opts = {**self.default_settings(), **(settings or {})}
        out_path = self.make_output_path(language, opts.pop("out_path", None))
        gen_kwargs = {k: opts[k] for k in ("exaggeration", "cfg_weight", "temperature") if k in opts}

        self.ensure_loaded()
        if opts.get("seed") is not None:
            import torch

            torch.manual_seed(int(opts["seed"]))
        wav = self._model.generate(           # watermark is applied inside generate()
            text,
            language_id=language,
            audio_prompt_path=self.reference_once(self._model, ref_audio_path),
            **gen_kwargs,
        )
        self.reference_used()
        sf.write(str(out_path), wav.squeeze(0).cpu().numpy(), self.sample_rate, subtype="PCM_16")
        return out_path

    def watermark_score(self, wav_path: str | Path) -> float | None:
        """Return the Perth watermark confidence (about 1.0 = present) for a WAV."""
        import librosa

        self.ensure_loaded()
        audio, sr = librosa.load(str(wav_path), sr=None)
        try:
            return float(self._model.watermarker.get_watermark(audio, sample_rate=sr))
        except Exception:
            return None
