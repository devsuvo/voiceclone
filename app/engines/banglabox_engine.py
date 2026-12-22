"""BanglaBox engine: Bangla zero-shot voice cloning (Banglabox/chatterbox-bangla-tts, MIT).

A Bangla LoRA adapter on top of the Chatterbox English model, with a tokenizer
extended for Bangla graphemes. No reference transcript is needed.

The model files live in ``models/banglabox`` (downloaded from Hugging Face).
The bundled Chatterbox code embeds Resemble's Perth watermark inside
``generate()``; this engine never bypasses it and refuses to run without it.
"""
from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Any

from app.core import config
from app.core.text_bn import normalize_bangla
from app.engines.base import VoiceEngine, relax_repetition_stop

log = logging.getLogger("voiceclone.banglabox")

MODEL_DIR = config.MODELS_DIR / "banglabox"
INFERENCE_DIR = MODEL_DIR / "inference"
PRETRAINED_DIR = MODEL_DIR / "pretrained_models"
ADAPTER_DIR = MODEL_DIR / "checkpoint" / "adapter"
VOCAB_FILE = MODEL_DIR / "checkpoint" / "NEW_VOCAB_SIZE.txt"

# Generation values the model authors validated for Bangla (their "locked" settings).
GEN_DEFAULTS = {"temperature": 0.5, "repetition_penalty": 1.5, "min_p": 0.05, "cfg_weight": 0.5, "exaggeration": 0.5}
# Rare graphemes the authors remap to a phonetic donor at load time.
REMAP_CHARS = {"ঢ": "ধ", "খ": "ক"}
# Complete Bangla speech measured at about 0.085 s per character; below this a clip is suspect.
MIN_SECONDS_PER_CHAR = 0.06
# Stage directions such as [confident] or [inhales deeply]: this model would read them aloud.
_STAGE_TAG = re.compile(r"\[[A-Za-z][A-Za-z ,'\-]{0,40}\]")


def strip_stage_tags(text: str) -> str:
    return re.sub(r"[ \t]{2,}", " ", _STAGE_TAG.sub(" ", text)).strip()


class BanglaBoxEngine(VoiceEngine):
    name = "banglabox"
    label = "BanglaBox (Bangla Chatterbox)"
    sample_rate = 24000
    watermarked = True
    licence = "MIT"
    chunk_chars = 70          # about one sentence per call: with more, the model tends to stop before the last sentence

    def __init__(self, device: str | None = None) -> None:
        super().__init__(device)
        self._model = None
        self._for_tts = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    @staticmethod
    def is_installed() -> bool:
        return PRETRAINED_DIR.is_dir() and ADAPTER_DIR.is_dir() and VOCAB_FILE.is_file() and INFERENCE_DIR.is_dir()

    def load(self) -> None:
        if self._model is not None:
            return
        if not self.is_installed():
            raise RuntimeError(f"The Bangla model is not installed. Expected its files in {MODEL_DIR}.")
        import torch
        from peft import PeftModel

        if str(INFERENCE_DIR) not in sys.path:
            sys.path.insert(0, str(INFERENCE_DIR))
        from src.chatterbox_.models.t3.inference.alignment_stream_analyzer import AlignmentStreamAnalyzer
        from src.chatterbox_.models.t3.t3 import T3
        from src.chatterbox_.tts import ChatterboxTTS
        from src.model import resize_and_load_t3_weights

        relax_repetition_stop(AlignmentStreamAnalyzer)
        vocab = int(VOCAB_FILE.read_text().strip())
        base = ChatterboxTTS.from_local(str(PRETRAINED_DIR), device="cpu")
        if getattr(base, "watermarker", None) is None:
            raise RuntimeError("BanglaBox watermarker is missing; refusing to generate un-watermarked audio.")
        old_weights = base.t3.state_dict()
        hp = base.t3.hp
        hp.text_tokens_dict_size = vocab
        if hasattr(hp, "use_cache"):
            hp.use_cache = False
        base.t3 = resize_and_load_t3_weights(T3(hp=hp), old_weights)
        base.t3 = PeftModel.from_pretrained(base.t3, str(ADAPTER_DIR), is_trainable=False)
        self._patch_graphemes(base.t3, PRETRAINED_DIR / "tokenizer.json")
        # The alignment check reads attention weights, which the fast "sdpa" attention cannot return
        # (same fix as the official chatterbox package).
        tfmr_cfg = getattr(base.t3.tfmr, "config", None)
        if tfmr_cfg is not None and getattr(tfmr_cfg, "_attn_implementation", None) == "sdpa":
            tfmr_cfg._attn_implementation = "eager"
        for part in (base.t3, base.s3gen, base.ve):
            part.to(self.device).eval()
        base.device = self.device
        self.sample_rate = int(base.sr)
        try:
            from bn_norm import for_tts

            self._for_tts = for_tts
        except Exception:
            self._for_tts = None
        self._torch = torch
        self._model = base

    @staticmethod
    def _patch_graphemes(t3, tokenizer_json: Path) -> None:
        import torch
        from tokenizers import Tokenizer

        vocab = Tokenizer.from_file(str(tokenizer_json)).get_vocab()
        remap = {vocab[b]: vocab[d] for b, d in REMAP_CHARS.items() if b in vocab and d in vocab}
        if not remap:
            return
        need = max(max(remap), max(remap.values())) + 1
        for pname, p in t3.named_parameters():
            if ("text_emb" in pname or "text_head" in pname) and p.dim() == 2 and p.shape[0] >= need \
                    and "modules_to_save" in pname:
                with torch.no_grad():
                    for bad, donor in remap.items():
                        p[bad] = p[donor]

    def unload(self) -> None:
        self._model = None
        self._ref_key = None
        super().unload()

    def supported_languages(self) -> dict[str, str]:
        return {"bn": "Bangla"}

    def normalize_text(self, text: str, language: str = "bn") -> str:
        try:
            return normalize_bangla(strip_stage_tags(text))
        except Exception:
            return text

    def setting_specs(self) -> list[dict[str, Any]]:
        return [
            {"key": "temperature", "label": "Temperature", "type": "float", "min": 0.2, "max": 1.0,
             "step": 0.05, "default": 0.5,
             "description": "Randomness. 0.5 is the value tested for Bangla; lower is more stable."},
            {"key": "exaggeration", "label": "Exaggeration", "type": "float", "min": 0.25, "max": 1.0,
             "step": 0.05, "default": 0.5,
             "description": "Emotion intensity. 0.5 is neutral."},
            {"key": "seed", "label": "Seed", "type": "int", "min": 0, "max": 4294967295,
             "step": 1, "default": None,
             "description": "Optional. The same seed with the same text and voice repeats the same result."},
        ]

    def _trim(self, w):
        """The authors' onset / tail trim with short fades."""
        import numpy as np

        sr = self.sample_rate
        n, start = int(sr * 0.010), 0
        for i in range(0, len(w) - 2 * n, n):
            if np.sqrt((w[i:i + 2 * n] ** 2).mean()) > 0.012:
                start = max(0, i - int(sr * 0.03))
                break
        sp = w[start:].copy()
        n2, end = int(sr * 0.025), len(sp)
        for j in range(len(sp) - n2, 3 * n2, -n2):
            if np.sqrt((sp[j:j + n2] ** 2).mean()) > 0.03:
                end = min(len(sp), j + n2 + int(sr * 0.06))
                break
        sp = sp[:end]
        fi, fo = int(sr * 0.015), int(sr * 0.01)
        if len(sp) > fi + fo:
            sp[:fi] *= np.linspace(0, 1, fi) ** 0.5
            sp[-fo:] *= np.linspace(1, 0, fo)
        pad = lambda sec: np.zeros(int(sr * sec), dtype=np.float32)  # noqa: E731
        return np.concatenate([pad(0.08), sp.astype(np.float32), pad(0.05)])

    def clone(self, ref_audio_path: str | Path, text: str, language: str = "bn",
              settings: dict[str, Any] | None = None) -> Path:
        import soundfile as sf

        text = strip_stage_tags(text or "")
        if not text:
            raise ValueError("Text is empty.")
        ref_audio_path = Path(ref_audio_path)
        if not ref_audio_path.exists():
            raise FileNotFoundError(f"Reference audio not found: {ref_audio_path}")
        language = self.check_language(language)

        opts = {**self.default_settings(), **(settings or {})}
        out_path = self.make_output_path(language, opts.pop("out_path", None))
        gen = dict(GEN_DEFAULTS)
        for key in ("temperature", "exaggeration"):
            if opts.get(key) is not None:
                gen[key] = float(opts[key])

        self.ensure_loaded()
        if self._for_tts is not None:
            try:
                text = self._for_tts(text)
            except Exception:
                pass
        if not text.startswith("[bn]"):
            text = "[bn]" + text
        if opts.get("seed") is not None:
            self._torch.manual_seed(int(opts["seed"]))
        # A clip much shorter than its text means words were dropped: try once more, keep the longer one.
        min_seconds = MIN_SECONDS_PER_CHAR * len(text.replace("[bn]", "").replace(" ", ""))
        audio = None
        for attempt in range(2):
            with self._torch.no_grad():
                wav = self._model.generate(text=text, audio_prompt_path=self.reference_once(self._model, ref_audio_path),
                                           **gen)                               # watermarked inside
            self.reference_used()
            if isinstance(wav, tuple):
                wav = wav[0]
            take = self._trim(wav.squeeze().cpu().numpy())
            if audio is None or len(take) > len(audio):
                audio = take
            if len(audio) / self.sample_rate >= min_seconds:
                break
            log.warning("Bangla clip is short for its text (%.1f s for %d characters); attempt %d",
                        len(take) / self.sample_rate, len(text), attempt + 1)
        sf.write(str(out_path), audio, self.sample_rate, subtype="PCM_16")
        return out_path

    def watermark_score(self, wav_path: str | Path) -> float | None:
        import librosa

        self.ensure_loaded()
        audio, sr = librosa.load(str(wav_path), sr=None)
        try:
            return float(self._model.watermarker.get_watermark(audio, sample_rate=sr))
        except Exception:
            return None
