from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from web.app import create_app
from web.jobs import ANCHORS, Job


def test_web_anchor_choices_exclude_team_score():
    assert set(ANCHORS) == {"kills", "broadcast"}


def test_api_rejects_team_score_anchor(tmp_path: Path):
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/jobs",
                files={"videos": ("match.mp4", b"video-data", "video/mp4")},
                data={"anchor": "score"},
            )
        assert response.status_code == 400
        assert "未知的识别方式" in response.json()["detail"]
    finally:
        app.state.manager.shutdown()


def test_idempotency_key_returns_the_existing_job(tmp_path: Path, monkeypatch):
    app = create_app(tmp_path / "web")
    manager = app.state.manager
    calls = []

    def submit(video_paths, bgm_path=None, bgm_source="", **kwargs):
        calls.append(tuple(video_paths))
        job = Job(
            id="c1c2c3c4c5c6",
            videos=[path.name for path in video_paths],
            work_dir=tmp_path / "web" / "jobs" / "c1c2c3c4c5c6",
            submission_key=kwargs["submission_key"],
        )
        with manager._lock:
            manager._jobs[job.id] = job
        return job

    monkeypatch.setattr(manager, "submit", submit)
    try:
        with TestClient(app) as client:
            headers = {"Idempotency-Key": "retry-me"}
            files = {"videos": ("match.mp4", b"video-data", "video/mp4")}
            first = client.post("/api/jobs", files=files, headers=headers)
            second = client.post("/api/jobs", files=files, headers=headers)

        assert first.status_code == second.status_code == 202
        assert first.json()["id"] == second.json()["id"] == "c1c2c3c4c5c6"
        assert len(calls) == 1
    finally:
        manager.shutdown()


def test_result_video_supports_byte_range_requests(tmp_path: Path):
    app = create_app(tmp_path / "web")
    manager = app.state.manager
    job_id = "d1d2d3d4d5d6"
    work_dir = tmp_path / "web" / "jobs" / job_id
    work_dir.mkdir(parents=True)
    output = work_dir / "result.mp4"
    output.write_bytes(bytes(range(256)) * 4)
    job = Job(id=job_id, status="done", output_path=output, work_dir=work_dir)
    with manager._lock:
        manager._jobs[job_id] = job

    try:
        with TestClient(app) as client:
            response = client.get(
                f"/api/jobs/{job_id}/video",
                headers={"Range": "bytes=0-9"},
            )
        assert response.status_code == 206
        assert response.content == bytes(range(10))
        assert response.headers["content-range"] == "bytes 0-9/1024"
    finally:
        manager.shutdown()
