"""Command-line voice clone smoke test.

    python scripts/smoke_test.py --ref data/voices/me.m4a --text "Hello there" --lang en
    python scripts/smoke_test.py --text "Hello"          # no --ref: records 10 s from your mic

SAFETY: clone ONLY your own voice, or a voice whose owner has given you
permission. The engine's audio watermark stays ON for every output.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import config  # noqa: E402  (sets the model cache path first)
from app.core.audio_utils import clean_reference, record_microphone  # noqa: E402
from app.engines import get_engine, list_engines  # noqa: E402

DEFAULT_TEXT = ("Hello! This is my cloned voice, generated on my own computer. "
                "It is a quick test of the voice clone project.")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Voice Clone smoke test (CLI).")
    p.add_argument("--ref", help="Reference audio (mp3/m4a/wav/ogg). Omit to record 10 s from the microphone.")
    p.add_argument("--text", default=DEFAULT_TEXT, help="Text to speak in the cloned voice.")
    p.add_argument("--lang", default=config.DEFAULT_LANGUAGE, help="Language code (default: en).")
    p.add_argument("--out", help="Output file name or path (default: data/outputs/<timestamp>_<engine>_<lang>.wav).")
    p.add_argument("--engine", default=config.DEFAULT_ENGINE, choices=list_engines())
    p.add_argument("--device", choices=["cuda", "cpu"], help="Force a device (default: auto).")
    p.add_argument("--yes", action="store_true", help="Confirm you have the right to clone this voice (skips the prompt).")
    return p.parse_args()


def confirm_consent(auto_yes: bool) -> None:
    print("\n" + "=" * 72)
    print("CONSENT: " + config.CONSENT_NOTICE)
    print("=" * 72)
    if auto_yes:
        print("Consent confirmed with --yes.\n")
        return
    answer = input("Is this your own voice, or do you have the owner's permission? [y/N] ").strip().lower()
    if answer not in ("y", "yes"):
        sys.exit("Stopped: voice cloning needs the voice owner's permission.")


def main() -> int:
    args = parse_args()
    confirm_consent(args.yes)

    engine = get_engine(args.engine, device=args.device)
    print(f"Voice Clone v{config.APP_VERSION} | engine: {engine.label} | device: {engine.device}")

    ref = Path(args.ref) if args.ref else record_microphone()
    print(f"Reference: {ref}")
    cleaned = clean_reference(ref, engine.sample_rate)
    print(f"Cleaned reference: {cleaned.path.name} "
          f"({cleaned.original_duration:.1f} s -> {cleaned.duration:.1f} s, {cleaned.sample_rate} Hz mono)")
    for w in cleaned.warnings:
        print(f"WARNING: {w}")

    print("Loading model (first run downloads it into models/) ...")
    engine.ensure_loaded()
    print(f"Model load time: {engine.load_seconds:.1f} s")

    print(f"Generating ({args.lang}): {args.text!r}")
    t0 = time.perf_counter()
    out = engine.clone(cleaned.path, args.text, args.lang, {"out_path": args.out} if args.out else None)
    gen_s = time.perf_counter() - t0

    import soundfile as sf
    audio_s = sf.info(str(out)).duration
    print("\n--- RESULT -----------------------------------------------------------")
    print(f"Device:          {engine.device}")
    print(f"Model load time: {engine.load_seconds:.1f} s")
    print(f"Generation time: {gen_s:.1f} s for {audio_s:.1f} s of audio "
          f"(real-time factor {gen_s / max(audio_s, 0.01):.1f}x)")
    wm = "ON" if engine.watermarked else "not available"
    if hasattr(engine, "watermark_score"):
        score = engine.watermark_score(out)
        if score is not None:
            wm += f" (detected in output, confidence {score:.2f})"
    print(f"Watermark:       {wm}")
    print(f"Output:          {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
