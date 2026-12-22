"""ONE background worker: generation jobs run strictly one at a time.

A job id is the id of its row in the ``generations`` table. Long texts are
generated chunk by chunk (progress is saved after every chunk) and a job can
be cancelled: at once while it waits, or after the current chunk while it runs.
"""
from __future__ import annotations

import logging
import queue
import threading
import time

from sqlmodel import Session, select

from app import db
from app.db import Batch, Generation, Voice
from app.services import storage
from app.services.engine_manager import manager
from app.services.synth import Cancelled, synthesize

log = logging.getLogger("voiceclone.jobs")
CANCEL_MESSAGE = "Cancelled by you."


class JobQueue:
    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[str, int] | None] = queue.Queue()
        self._pending: list[int] = []        # waiting generation ids, in order
        self._running: int | None = None
        self._cancel: set[int] = set()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # --- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._worker, name="generation-worker", daemon=True)
        self._thread.start()

    def stop(self, wait_seconds: float = 0) -> None:
        """Cancel everything and stop the worker (used on shutdown)."""
        with self._lock:
            self._cancel.update(self._pending)
            if self._running is not None:
                self._cancel.add(self._running)
        self._queue.put(None)
        if wait_seconds and self._thread:
            self._thread.join(wait_seconds)

    def fail_stale_jobs(self) -> None:
        """Jobs left queued/running by a previous run can never finish; mark them failed."""
        with Session(db.engine) as s:
            for gen in s.exec(select(Generation).where(Generation.status.in_(["queued", "running"]))).all():
                gen.status, gen.error = "failed", "The app was closed before this job finished."
                storage.release_reservation(db.to_abs(gen.output_path))
                s.add(gen)
            for batch in s.exec(select(Batch).where(Batch.status.in_(["queued", "running"]))).all():
                batch.status, batch.error = "failed", "The app was closed before this batch finished."
                s.add(batch)
            s.commit()

    # --- API ---------------------------------------------------------------
    def submit(self, generation_id: int) -> int:
        with self._lock:
            self._pending.append(generation_id)
            position = len(self._pending) + (1 if self._running is not None else 0)
        self._queue.put(("gen", generation_id))
        return position

    def submit_batch_finalize(self, batch_id: int) -> None:
        self._queue.put(("batch", batch_id))

    def position(self, generation_id: int) -> int | None:
        """0 = running now, 1 = next, ... None = not in the queue."""
        with self._lock:
            if self._running == generation_id:
                return 0
            if generation_id in self._pending:
                return self._pending.index(generation_id) + 1
        return None

    def size(self) -> int:
        with self._lock:
            return len(self._pending) + (1 if self._running is not None else 0)

    def is_cancelling(self, generation_id: int) -> bool:
        with self._lock:
            return generation_id in self._cancel and self._running == generation_id

    def cancel(self, generation_id: int) -> str:
        """Cancel a job. Returns 'cancelled' (was waiting), 'cancelling' (running) or 'not_active'."""
        with self._lock:
            if self._running == generation_id:
                self._cancel.add(generation_id)
                return "cancelling"
            if generation_id not in self._pending:
                return "not_active"
            self._pending.remove(generation_id)
        with Session(db.engine) as s:
            gen = s.get(Generation, generation_id)
            if gen and gen.status == "queued":
                gen.status, gen.error = "cancelled", CANCEL_MESSAGE
                storage.release_reservation(db.to_abs(gen.output_path))
                s.add(gen)
                s.commit()
        return "cancelled"

    # --- worker ------------------------------------------------------------
    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            kind, item_id = item
            if kind == "batch":
                try:
                    from app.services.batches import finalize_batch

                    finalize_batch(item_id)
                except Exception:
                    log.exception("Could not finish batch %s", item_id)
                continue
            with self._lock:
                if item_id not in self._pending:      # cancelled while waiting
                    continue
                self._pending.remove(item_id)
                self._running = item_id
            try:
                self._run(item_id)
            except Exception:                      # never let the worker die
                log.exception("Unexpected worker error on job %s", item_id)
            finally:
                with self._lock:
                    self._running = None
                    self._cancel.discard(item_id)

    def _should_cancel(self, gen_id: int) -> bool:
        with self._lock:
            return gen_id in self._cancel

    def _run(self, gen_id: int) -> None:
        with Session(db.engine) as s:
            gen = s.get(Generation, gen_id)
            if gen is None or gen.status != "queued" or gen.deleted_at is not None:
                return
            voice = s.get(Voice, gen.voice_id)
            out_path = db.to_abs(gen.output_path)
            gen.status = "running"
            s.add(gen)
            s.commit()
            log.info("Job %s started (voice=%s, %d chars, %s, engine=%s)", gen_id, gen.voice_id, len(gen.text), gen.language, gen.engine)

            def on_progress(done: int, total: int) -> None:
                gen.chunks_done, gen.chunks_total = done, total
                s.add(gen)
                s.commit()

            t0 = time.perf_counter()
            try:
                if voice is None or voice.deleted_at is not None:
                    raise RuntimeError("The voice for this job was deleted.")
                ref = db.to_abs(voice.ref_audio_path)
                engine = manager.use(gen.engine)       # loads / switches engine; not counted as generation time
                t0 = time.perf_counter()
                info = synthesize(engine, ref, gen.text, gen.language, gen.settings or {}, out_path,
                                  on_progress=on_progress, should_cancel=lambda: self._should_cancel(gen_id))

                import soundfile as sf

                gen.duration_sec = round(float(sf.info(str(out_path)).duration), 2)
                if info.get("seed") is not None:
                    gen.settings = {**(gen.settings or {}), "seed": info["seed"]}
                gen.status, gen.error = "done", None
            except Cancelled:
                log.info("Job %s cancelled", gen_id)
                out_path.unlink(missing_ok=True)
                gen.status, gen.error = "cancelled", CANCEL_MESSAGE
            except Exception as exc:
                log.exception("Job %s failed", gen_id)
                gen.status, gen.error = "failed", friendly_error(exc)
            finally:
                storage.release_reservation(out_path)
            gen.gen_time_sec = round(time.perf_counter() - t0, 2)
            s.add(gen)
            s.commit()
            log.info("Job %s %s in %.1f s", gen_id, gen.status, gen.gen_time_sec)


def friendly_error(exc: Exception) -> str:
    """A short message for the user; the full stack trace goes to the log."""
    text = str(exc)
    low = text.lower()
    if "out of memory" in low:
        return "The PC ran out of memory. Close other apps, or try a shorter text."
    if isinstance(exc, FileNotFoundError):
        return "A file needed for this job is missing (the reference clip or the model)."
    if "ffmpeg" in low:
        return "ffmpeg had a problem with this audio. Check that ffmpeg is installed."
    if isinstance(exc, (ValueError, RuntimeError)) and text and len(text) < 200 and "Traceback" not in text:
        return text
    return "Generation failed. Details are in the log (Settings > Logs)."


jobs = JobQueue()
