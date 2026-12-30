"""Central configuration: config.json, paths, model cache and device selection.

Import this module BEFORE any Hugging Face / torch model code so that the
model cache is redirected into the project's ``models/`` folder.

Settings come from ``config.json`` in the project root. Environment variables
override it (used by the tests): VOICE_CLONE_DATA_DIR, VOICE_CLONE_ENGINE,
VOICE_CLONE_HOST, VOICE_CLONE_PORT, VOICE_CLONE_DEVICE.

Works on Windows and macOS. ``device`` in config.json: "auto" (NVIDIA GPU if present,
otherwise CPU), "cpu", "cuda", or "mps" (Apple Silicon GPU, optional speed-up on a Mac).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT_DIR / "config.json"

_DEFAULTS = {
    "host": "127.0.0.1",
    "port": 8070,
    "data_dir": "data",
    "default_engine": "chatterbox",
    "allow_lan": False,
    "max_text_chars": 500,
    "long_text_max_chars": 20000,
    "sentence_pause_ms": 250,
    "device": "auto",
}


def _load_settings() -> dict:
    settings = dict(_DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            settings.update({k: v for k, v in loaded.items() if k in _DEFAULTS})
        except (OSError, ValueError) as exc:
            print(f"WARNING: could not read config.json ({exc}); using defaults.")
    return settings


SETTINGS = _load_settings()

# --- Server ----------------------------------------------------------------
ALLOW_LAN: bool = bool(SETTINGS["allow_lan"])
HOST: str = os.environ.get("VOICE_CLONE_HOST") or ("0.0.0.0" if ALLOW_LAN else str(SETTINGS["host"]))
PORT: int = int(os.environ.get("VOICE_CLONE_PORT") or SETTINGS["port"])
MAX_TEXT_CHARS: int = int(SETTINGS["max_text_chars"])
LONG_TEXT_MAX_CHARS: int = int(SETTINGS["long_text_max_chars"])      # safety cap for long mode
SENTENCE_PAUSE_MS: int = int(SETTINGS["sentence_pause_ms"])          # pause between joined chunks
CROSSFADE_MS = 30
MAX_BATCH_ITEMS = 300
CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]

# --- Paths -----------------------------------------------------------------
_data_dir = Path(os.environ.get("VOICE_CLONE_DATA_DIR") or SETTINGS["data_dir"])
DATA_DIR = _data_dir if _data_dir.is_absolute() else ROOT_DIR / _data_dir
VOICES_DIR = DATA_DIR / "voices"
OUTPUTS_DIR = DATA_DIR / "outputs"
TRASH_DIR = DATA_DIR / "trash"
EXPORTS_DIR = DATA_DIR / "exports"
BATCHES_DIR = DATA_DIR / "batches"
TMP_DIR = DATA_DIR / "tmp"
DB_PATH = DATA_DIR / "voiceclone.db"
MODELS_DIR = ROOT_DIR / "models"
# tests point the data folder at a temp dir; keep their logs out of the real log file
LOGS_DIR = (DATA_DIR / "logs") if os.environ.get("VOICE_CLONE_DATA_DIR") else (ROOT_DIR / "logs")
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"

for _d in (VOICES_DIR, OUTPUTS_DIR, TRASH_DIR, EXPORTS_DIR, BATCHES_DIR, TMP_DIR, MODELS_DIR, LOGS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Keep every downloaded model inside the project (not in C:\Users\...\.cache).
os.environ.setdefault("HF_HOME", str(MODELS_DIR / "huggingface"))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TORCH_HOME", str(MODELS_DIR / "torch"))
# On a Mac GPU (mps), run any operation it does not support on the CPU instead of failing.
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

APP_VERSION = (ROOT_DIR / "VERSION").read_text(encoding="utf-8").strip() \
    if (ROOT_DIR / "VERSION").exists() else "0.0.0"

# --- Defaults --------------------------------------------------------------
DEFAULT_ENGINE: str = os.environ.get("VOICE_CLONE_ENGINE") or str(SETTINGS["default_engine"])
DEFAULT_LANGUAGE = "en"

# Reference clip guidance (seconds)
REF_MIN_SECONDS = 5.0
REF_MAX_SECONDS = 30.0
REF_SCAN_SECONDS = 300.0             # how much of a long recording is searched for the best part
REF_HARD_MIN_SECONDS = 1.0          # shorter than this is rejected
REF_QUIET_DBFS = -40.0              # quieter than this (before normalising) gets a warning
ALLOWED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".webm"}
MAX_UPLOAD_MB = 200             # long recordings are accepted; only the first 30 s is kept
# languages a voice can be tagged with even before an engine for them is installed
EXTRA_VOICE_LANGUAGES = {"bn": "Bangla"}

# Microphone recording (used by the smoke test when no --ref is given)
MIC_SECONDS = 10
MIC_SAMPLE_RATE = 44100

CONSENT_NOTICE = (
    "Clone ONLY your own voice, or a voice whose owner has given you clear "
    "permission. Never use a cloned voice to deceive, impersonate or defraud "
    "anyone. Every output keeps the engine's built-in audio watermark."
)


def get_device(prefer: str | None = None) -> str:
    """Return the torch device to use: 'cuda', 'mps' or 'cpu'.

    ``prefer`` (or env VOICE_CLONE_DEVICE, or ``device`` in config.json) can be
    'auto', 'cpu', 'cuda' or 'mps'. 'auto' picks an NVIDIA GPU when present and
    the CPU otherwise (the Mac GPU is used only when asked for, because CPU is
    the tested, reliable path). An unavailable choice falls back to the CPU.
    """
    import torch

    prefer = (prefer or os.environ.get("VOICE_CLONE_DEVICE") or str(SETTINGS.get("device") or "auto")).lower()
    if prefer == "cpu":
        return "cpu"
    if prefer == "mps":
        mps = getattr(torch.backends, "mps", None)
        if mps is not None and mps.is_available():
            return "mps"
        print("WARNING: device 'mps' was asked for but is not available; using the CPU.")
        return "cpu"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


def device_info(device: str | None) -> dict:
    """Describe the device for /api/health (GPU name + VRAM when on CUDA)."""
    info = {"type": device or "detecting", "gpu_name": None, "vram_gb": None}
    if device == "cuda":
        try:
            import torch

            info["gpu_name"] = torch.cuda.get_device_name(0)
            info["vram_gb"] = round(torch.cuda.get_device_properties(0).total_memory / 1024 ** 3, 1)
        except Exception:
            pass
    elif device == "mps":
        info["gpu_name"] = "Apple Silicon GPU (mps)"
    return info
