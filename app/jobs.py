"""In-memory job queue. One video is converted at a time; nothing outlives the process."""

from __future__ import annotations

import logging
import secrets
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .converter import ConversionError, Limits, convert
from .photo import animate, is_photo

log = logging.getLogger("uvicorn.error")


class QueueFull(Exception):
    pass


@dataclass
class Job:
    folder: Path
    look: str
    detail: str
    chars: str
    motion: str = "zoom"
    start: str = "none"
    message: str = ""
    id: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    status: str = "uploading"  # uploading -> queued -> working -> done | error
    progress: float = 0.0
    error: str | None = None
    finished_at: float | None = None

    @property
    def source(self) -> Path:
        return self.folder / "source"

    @property
    def result(self) -> Path:
        return self.folder / "result.mp4"


class JobQueue:
    def __init__(self, limits: Limits, max_waiting: int, keep_seconds: float):
        self.limits = limits
        self.max_waiting = max_waiting
        self.keep_seconds = keep_seconds
        self.root = Path(tempfile.mkdtemp(prefix="ascii-video-"))
        self._jobs: dict[str, Job] = {}
        self._queue: list[Job] = []
        self._changed = threading.Condition()  # re-entrant
        self._closed = False
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def reserve(
        self, look: str, detail: str, chars: str, motion: str = "zoom",
        start: str = "none", message: str = "",
    ) -> Job:
        """Claim a place before the upload starts, so disk use stays bounded."""
        with self._changed:
            active = sum(job.finished_at is None for job in self._jobs.values())
            if active >= self.max_waiting:
                raise QueueFull
            job = Job(Path(tempfile.mkdtemp(dir=self.root)), look, detail, chars, motion, start, message)
            self._jobs[job.id] = job
            return job

    def submit(self, job: Job) -> None:
        with self._changed:
            job.status = "queued"
            self._queue.append(job)
            self._changed.notify()

    def discard(self, job: Job) -> None:
        with self._changed:
            self._jobs.pop(job.id, None)
        shutil.rmtree(job.folder, ignore_errors=True)

    def get(self, job_id: str) -> Job | None:
        with self._changed:
            return self._jobs.get(job_id)

    def describe(self, job: Job) -> dict:
        with self._changed:
            ahead = 0
            if job in self._queue:
                converting = any(j.status == "working" for j in self._jobs.values())
                ahead = self._queue.index(job) + converting
            return {
                "id": job.id,
                "status": job.status,
                "progress": round(job.progress, 3),
                "ahead": ahead,
                "error": job.error,
            }

    def close(self) -> None:
        with self._changed:
            self._closed = True
            self._changed.notify()
        shutil.rmtree(self.root, ignore_errors=True)

    def remove_expired(self) -> None:
        cutoff = time.monotonic() - self.keep_seconds
        with self._changed:
            expired = [j for j in self._jobs.values() if j.finished_at and j.finished_at < cutoff]
        for job in expired:
            self.discard(job)

    def _run(self) -> None:
        while True:
            with self._changed:
                if not self._queue and not self._closed:
                    self._changed.wait(timeout=30)
                if self._closed:
                    return
                job = self._queue.pop(0) if self._queue else None
                if job:
                    job.status = "working"
            if job:
                self._convert(job)
            self.remove_expired()

    def _convert(self, job: Job) -> None:
        def progress(fraction: float) -> None:
            job.progress = fraction

        status = "error"
        started = time.monotonic()
        try:
            options = (job.look, job.detail, job.chars, self.limits, progress, job.start, job.message)
            if is_photo(job.source):
                animate(job.source, job.result, job.motion, *options)
            else:
                convert(job.source, job.result, *options)
            status = "done"
            log.info("Finished a video in %.1f s", time.monotonic() - started)
        except ConversionError as error:
            job.error = str(error)
        except Exception:
            log.exception("Conversion failed")
            job.error = "Something went wrong while making this video. Try a different file."
        finally:
            job.source.unlink(missing_ok=True)
            if status == "error":
                job.result.unlink(missing_ok=True)
            with self._changed:
                job.finished_at = time.monotonic()
                job.status = status
