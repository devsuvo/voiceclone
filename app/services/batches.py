"""Batch mode: finish a batch (aligned .srt track + zip) once its clips are generated."""
from __future__ import annotations

import json
import logging
import zipfile

from sqlmodel import Session, col, select

from app import db
from app.core import config
from app.core.export import tag_wav
from app.core.srt import build_aligned_track
from app.db import Batch, Generation
from app.services import storage

log = logging.getLogger("voiceclone.batches")


def batch_dir(batch_id: int):
    return config.BATCHES_DIR / str(batch_id)


def batch_items(session: Session, batch_id: int) -> list[Generation]:
    return list(session.exec(
        select(Generation).where(Generation.batch_id == batch_id).order_by(col(Generation.batch_index))
    ).all())


def finalize_batch(batch_id: int) -> None:
    with Session(db.engine) as s:
        batch = s.get(Batch, batch_id)
        if batch is None or batch.deleted_at is not None:
            return
        items = batch_items(s, batch_id)
        done = [g for g in items if g.status == "done" and g.deleted_at is None and db.to_abs(g.output_path).exists()]
        if not done:
            cancelled = any(g.status == "cancelled" for g in items)
            batch.status = "cancelled" if cancelled else "failed"
            batch.error = "Cancelled by you." if cancelled else "No clip could be generated."
            s.add(batch)
            s.commit()
            return
        folder = batch_dir(batch_id)
        folder.mkdir(parents=True, exist_ok=True)
        try:
            report: list[dict] = []
            track = None
            if batch.kind == "srt":
                import soundfile as sf

                sample_rate = int(sf.info(str(db.to_abs(done[0].output_path))).samplerate)
                track = folder / f"{storage.slugify(batch.name, 'batch')}_full_track.wav"
                plan = build_aligned_track(
                    [(g.start_ms or 0, g.end_ms or 0, db.to_abs(g.output_path)) for g in done],
                    track, sample_rate, config.TMP_DIR / f"batch_{batch_id}")
                tag_wav(track, title=batch.name)
                for g, step in zip(done, plan):
                    report.append({"index": g.batch_index, "text": g.text, **step})
                batch.track_path = db.to_rel(track)
            else:
                report = [{"index": g.batch_index, "text": g.text, "clip_sec": g.duration_sec, "flags": []} for g in done]
            for g in items:
                if g not in done:
                    report.append({"index": g.batch_index, "text": g.text, "flags": [g.status], "error": g.error})
            report.sort(key=lambda r: r["index"] or 0)

            zip_path = folder / f"{storage.slugify(batch.name, 'batch')}.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
                for g in done:
                    z.write(db.to_abs(g.output_path), f"clips/{g.batch_index:03d}.wav")
                if track:
                    z.write(track, track.name)
                z.writestr("report.json", json.dumps(report, ensure_ascii=False, indent=2))
                z.writestr("README.txt", "AI-generated speech made with the Voice Clone app.\n"
                                         "clips/ = one WAV per line or subtitle. report.json lists timing and flags "
                                         "(sped_up = played up to 1.15x faster to fit its slot, overflow = still longer than its slot).\n")
            batch.zip_path = db.to_rel(zip_path)
            batch.report = report
            cancelled = any(g.status == "cancelled" for g in items)
            batch.status, batch.error = ("cancelled", "Cancelled by you. Finished clips are in the zip.") if cancelled else ("done", None)
        except Exception as exc:
            log.exception("Batch %s could not be finished", batch_id)
            batch.status, batch.error = "failed", "The clips were generated, but building the zip / track failed. See the log."
            _ = exc
        s.add(batch)
        s.commit()
        log.info("Batch %s %s (%d of %d clips)", batch_id, batch.status, len(done), len(items))
