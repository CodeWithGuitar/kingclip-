from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from web.app import create_app
from web.jobs import ANCHORS, Job, JobSource


def _login(client):
    """登录后才能使用：每个需要提交/查询任务的测试都要先登录。"""
    resp = client.post(
        "/api/v1/auth/register",
        json={"username": "reliability", "password": "password123"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["user"]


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
            _login(client)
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
            job.user_id = _login(client)["id"]
            response = client.get(
                f"/api/jobs/{job_id}/video",
                headers={"Range": "bytes=0-9"},
            )
        assert response.status_code == 206
        assert response.content == bytes(range(10))
        assert response.headers["content-range"] == "bytes 0-9/1024"
    finally:
        manager.shutdown()


def test_original_source_video_is_seekable_and_scoped_to_job_uploads(tmp_path: Path):
    web_root = tmp_path / "web"
    source_path = web_root / "uploads" / "batch" / "match.mp4"
    source_path.parent.mkdir(parents=True)
    source_path.write_bytes(bytes(range(128)))
    app = create_app(web_root)
    manager = app.state.manager
    job = Job(
        id="f1f2f3f4f5f6",
        status="done",
        source_paths=[source_path],
        sources=[JobSource(source_id="0", filename="match.mp4", duration_sec=12.0)],
    )
    with manager._lock:
        manager._jobs[job.id] = job

    try:
        with TestClient(app) as client:
            job.user_id = _login(client)["id"]
            response = client.get(
                f"/api/jobs/{job.id}/sources/0/video",
                headers={"Range": "bytes=4-9"},
            )
            unknown_source = client.get(f"/api/jobs/{job.id}/sources/1/video")
            job.status = "failed"
            wrong_job_state = client.get(
                f"/api/jobs/{job.id}/sources/0/video",
            )
        assert response.status_code == 206
        assert response.content == bytes(range(4, 10))
        assert response.headers["content-range"] == "bytes 4-9/128"
        assert unknown_source.status_code == 404
        assert wrong_job_state.status_code == 404
    finally:
        manager.shutdown()


def test_original_source_endpoint_rejects_paths_outside_upload_root(tmp_path: Path):
    web_root = tmp_path / "web"
    outside_path = tmp_path / "private.mp4"
    outside_path.write_bytes(b"not an uploaded source")
    app = create_app(web_root)
    manager = app.state.manager
    job = Job(
        id="a1a2a3a4a5a6",
        status="done",
        source_paths=[outside_path],
        sources=[JobSource(source_id="0", filename="private.mp4", duration_sec=1.0)],
    )
    with manager._lock:
        manager._jobs[job.id] = job

    try:
        with TestClient(app) as client:
            _login(client)
            response = client.get(f"/api/jobs/{job.id}/sources/0/video")
        assert response.status_code == 404
    finally:
        manager.shutdown()
