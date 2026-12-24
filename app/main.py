"""Web server: serves the page, accepts uploads and hands back finished videos."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .converter import ConversionError, Limits, clean_chars
from .jobs import JobQueue, QueueFull
from .openings import clean_message

STATIC = Path(__file__).parent / "static"


def setting(name: str, default: float) -> float:
    return float(os.environ.get(name) or default)


def create_app() -> FastAPI:
    limits = Limits(
        max_seconds=setting("MAX_SECONDS", 20),
        output_side=int(setting("OUTPUT_SIZE", 854)),
        max_fps=int(setting("MAX_FPS", 15)),
        timeout=setting("TIMEOUT_SECONDS", 900),
        photo_seconds=setting("PHOTO_SECONDS", 10),
    )
    max_mb = setting("MAX_UPLOAD_MB", 50)
    max_bytes = int(max_mb * 1024 * 1024)
    upload_timeout = setting("UPLOAD_TIMEOUT_SECONDS", 600)
    keep_minutes = setting("KEEP_MINUTES", 30)
    too_big = f"That file is over the {max_mb:g} MB limit. Try a shorter or smaller one."

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.jobs = JobQueue(limits, int(setting("MAX_WAITING", 5)), keep_minutes * 60)
        yield
        app.state.jobs.close()

    app = FastAPI(title="ASCII video", lifespan=lifespan, docs_url=None, redoc_url=None)

    def find(job_id: str):
        job = app.state.jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "This video is no longer available. Please upload it again.")
        return job

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/api/config")
    async def config():
        return {"max_seconds": limits.max_seconds, "max_mb": max_mb, "photo_seconds": limits.photo_seconds, "keep_minutes": keep_minutes}

    @app.post("/api/jobs", status_code=202)
    async def create_job(
        request: Request,
        look: Literal["mono", "color"] = "mono",
        detail: Literal["chunky", "normal", "fine"] = "normal",
        chars: str = "",
        motion: Literal["zoom", "wave", "type", "rain"] = "zoom",
        opening: Literal["none", "swirl", "bang", "birds", "name"] = "none",
        message: str = "",
    ):
        """The request body is the photo or video itself. motion only affects photos."""
        jobs: JobQueue = app.state.jobs
        try:
            chars = clean_chars(chars)
            message = clean_message(message) if opening == "name" else ""
        except ConversionError as error:
            raise HTTPException(422, str(error)) from None
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > max_bytes:
            raise HTTPException(413, too_big)
        try:
            job = jobs.reserve(look, detail, chars, motion, opening, message)
        except QueueFull:
            raise HTTPException(
                503, "Lots of people are converting right now. Please try again in a few minutes."
            ) from None

        submitted = False
        try:
            async with asyncio.timeout(upload_timeout):
                received = 0
                with job.source.open("wb") as file:
                    async for chunk in request.stream():
                        received += len(chunk)
                        if received > max_bytes:
                            raise HTTPException(413, too_big)
                        file.write(chunk)
            if not received:
                raise HTTPException(400, "That file is empty. Please choose a photo or video.")
            jobs.submit(job)
            submitted = True
        except TimeoutError:
            raise HTTPException(408, "The upload took too long. Please try again.") from None
        finally:
            if not submitted:
                jobs.discard(job)
        return jobs.describe(job)

    @app.get("/api/jobs/{job_id}")
    async def job_status(job_id: str):
        return app.state.jobs.describe(find(job_id))

    @app.get("/api/jobs/{job_id}/video")
    async def job_video(job_id: str, download: bool = False):
        job = find(job_id)
        if job.status != "done":
            raise HTTPException(409, "This video isn't ready yet.")
        return FileResponse(
            job.result,
            media_type="video/mp4",
            filename="ascii-video.mp4",
            content_disposition_type="attachment" if download else "inline",
            headers={"Cache-Control": "private, max-age=1800"},
        )

    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app


app = create_app()
