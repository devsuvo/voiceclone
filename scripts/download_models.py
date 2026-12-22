"""Download the AI models into models/ (Windows and macOS).

    python scripts/download_models.py            # English/multilingual model only (about 3 GB)
    python scripts/download_models.py --bangla   # also the Bangla model (about 3.3 GB more)
    python scripts/download_models.py --bangla-only

Models are big, so they are not stored in git. The app also downloads the
Chatterbox model by itself on first start; this script just does it up front
with a visible progress bar. Running it again skips files that are already there.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import config  # noqa: E402  (sets HF_HOME to models/huggingface)

CHATTERBOX_REPO = "ResembleAI/chatterbox"
# the same files ChatterboxMultilingualTTS.from_pretrained() fetches
CHATTERBOX_FILES = ["ve.pt", "t3_mtl23ls_v2.safetensors", "s3gen.pt", "grapheme_mtl_merged_expanded_v1.json",
                    "conds.pt", "Cangjie5_TC.json"]
BANGLA_REPO = "Banglabox/chatterbox-bangla-tts"
BANGLA_DIR = config.MODELS_DIR / "banglabox"
BANGLA_PATTERNS = ["checkpoint/*", "inference/*", "pretrained_models/*", "voices/*", "README.md"]


def download_chatterbox() -> None:
    from huggingface_hub import snapshot_download

    print("Downloading the Chatterbox multilingual model (about 3 GB) ...")
    snapshot_download(repo_id=CHATTERBOX_REPO, repo_type="model", revision="main", allow_patterns=CHATTERBOX_FILES)
    print("Chatterbox model ready.")


def download_bangla() -> None:
    from huggingface_hub import snapshot_download

    from app.engines.banglabox_engine import BanglaBoxEngine

    if BanglaBoxEngine.is_installed():
        print(f"Bangla model already installed in {BANGLA_DIR}")
        return
    print("Downloading the Bangla model BanglaBox (about 3.3 GB) ...")
    # "*" also matches "/", so these patterns cover the nested folders; training/ is skipped
    snapshot_download(repo_id=BANGLA_REPO, repo_type="model", local_dir=str(BANGLA_DIR),
                      allow_patterns=BANGLA_PATTERNS)
    if not BanglaBoxEngine.is_installed():
        raise SystemExit(f"Download finished but the Bangla model looks incomplete in {BANGLA_DIR}.")
    print("Bangla model ready.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bangla", action="store_true", help="also download the Bangla model")
    ap.add_argument("--bangla-only", action="store_true", help="download only the Bangla model")
    args = ap.parse_args()
    try:
        if not args.bangla_only:
            download_chatterbox()
        if args.bangla or args.bangla_only:
            download_bangla()
    except KeyboardInterrupt:
        raise SystemExit("\nStopped. Run the same command again to continue the download.")


if __name__ == "__main__":
    main()
