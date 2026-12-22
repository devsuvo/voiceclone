"""Export saved voices as voice packs, to copy them to another computer (Windows -> Mac).

    python scripts/export_voice.py --name Eva            # writes Eva.voicepack.zip to the Desktop
    python scripts/export_voice.py --all --out D:\\packs
    python scripts/export_voice.py --list

On the other computer, put the .voicepack.zip in the app's voice_import/ folder
(on a Mac, ~/Downloads also works) and start the app: the voice is added by itself.
Voices are private: share packs only with yourself, never in a public place.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlmodel import Session, col, select  # noqa: E402

from app import db  # noqa: E402
from app.db import Voice  # noqa: E402
from app.services.voicepacks import export_voice  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", action="append", default=[], help="voice name (repeat for more)")
    ap.add_argument("--all", action="store_true", help="export every voice")
    ap.add_argument("--list", action="store_true", help="only list the saved voices")
    ap.add_argument("--out", type=Path, default=Path.home() / "Desktop", help="folder for the packs (default: Desktop)")
    args = ap.parse_args()

    db.init_db()
    with Session(db.engine) as session:
        voices = session.exec(select(Voice).where(col(Voice.deleted_at).is_(None)).order_by(col(Voice.id))).all()
        if args.list or not (args.all or args.name):
            for v in voices:
                print(f"{v.id:>3}  {v.name}  ({v.language}, {v.duration_sec:.0f} s)")
            if not args.list:
                print("\nUse --name <Name> or --all to export.")
            return
        wanted = {n.lower() for n in args.name}
        chosen = voices if args.all else [v for v in voices if v.name.lower() in wanted]
        missing = wanted - {v.name.lower() for v in chosen}
        if missing:
            raise SystemExit(f"Voice not found: {', '.join(sorted(missing))}. See --list.")
        for v in chosen:
            print("Written:", export_voice(session, v, args.out))


if __name__ == "__main__":
    main()
