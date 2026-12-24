import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "2")
    monkeypatch.setenv("MAX_WAITING", "2")
    with TestClient(create_app()) as client:
        yield client


def finish(client, job_id):
    for _ in range(300):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.1)
    pytest.fail("job never finished")


def test_upload_convert_download_and_expire(client, clips):
    reply = client.post("/api/jobs?look=color&chars=01", content=(clips / "wide.mp4").read_bytes())
    assert reply.status_code == 202
    job = finish(client, reply.json()["id"])
    assert job["status"] == "done", job
    url = f"/api/jobs/{job['id']}/video"
    assert "inline" in client.get(url).headers["content-disposition"]
    assert "attachment" in client.get(url + "?download=1").headers["content-disposition"]
    # Safari will not play a video without range support.
    assert client.get(url, headers={"Range": "bytes=0-9"}).status_code == 206

    jobs = client.app.state.jobs
    stored = jobs.get(job["id"])
    assert not stored.source.exists()
    jobs.keep_seconds = -1
    jobs.remove_expired()
    assert client.get(url).status_code == 404 and not stored.folder.exists()


def test_bad_file_gets_a_readable_error(client, clips):
    reply = client.post("/api/jobs", content=(clips / "fake.mp4").read_bytes())
    job = finish(client, reply.json()["id"])
    assert job["status"] == "error" and "couldn't read" in job["error"]


def test_size_limit_with_and_without_declared_length(client):
    big = b"x" * (3 * 1024 * 1024)
    assert client.post("/api/jobs", content=big).status_code == 413
    chunks = (big[i:i + 65536] for i in range(0, len(big), 65536))
    assert client.post("/api/jobs", content=chunks).status_code == 413
    assert client.app.state.jobs._jobs == {}


def test_bad_requests(client):
    assert client.post("/api/jobs", content=b"").status_code == 400
    assert client.post("/api/jobs?chars=😀", content=b"x").status_code == 422
    assert client.post("/api/jobs?look=nope", content=b"x").status_code == 422
    assert client.get("/api/jobs/nope").status_code == 404


def test_full_queue(client):
    jobs = client.app.state.jobs
    for _ in range(2):
        jobs.reserve("mono", "normal", " @")
    assert client.post("/api/jobs", content=b"x").status_code == 503


def test_queue_position_counts_only_videos_ahead(client):
    jobs = client.app.state.jobs
    first, second = (jobs.reserve("mono", "normal", " @") for _ in range(2))
    with jobs._changed:  # hold the worker still
        jobs._queue.append(first)
        assert jobs.describe(first)["ahead"] == 0
        first.status = "working"
        jobs._queue[:] = [second]
        assert jobs.describe(second)["ahead"] == 1
        jobs._queue.clear()
