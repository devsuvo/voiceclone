"""File helpers: safe names, output paths and the trash folder."""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

from app.core import config


def slugify(name: str, fallback: str = "voice") -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", name or "").strip("-").lower()
    return slug[:40] or fallback


def new_output_path(voice_name: str) -> Path:
    """data/outputs/<voice-name>_<timestamp>.wav (never overwrites)."""
    base = f"{slugify(voice_name)}_{time.strftime('%Y%m%d_%H%M%S')}"
    path = config.OUTPUTS_DIR / f"{base}.wav"
    n = 2
    while path.exists() or path.with_suffix(".reserved").exists():
        path = config.OUTPUTS_DIR / f"{base}-{n}.wav"
        n += 1
    path.with_suffix(".reserved").touch()      # reserve the name until the WAV is written
    return path


def release_reservation(path: Path) -> None:
    path.with_suffix(".reserved").unlink(missing_ok=True)


def move_to_trash(path: Path, group: str) -> Path | None:
    """Move a file or folder into data/trash/<group>/. Nothing is hard-deleted."""
    path = Path(path)
    if not path.exists():
        return None
    dest_dir = config.TRASH_DIR / group
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{path.stem}_{time.strftime('%Y%m%d_%H%M%S')}{path.suffix}"
    n = 2
    while dest.exists():
        dest = dest_dir / f"{path.stem}_{time.strftime('%Y%m%d_%H%M%S')}-{n}{path.suffix}"
        n += 1
    shutil.move(str(path), str(dest))
    return dest
