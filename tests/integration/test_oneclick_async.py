"""一键精剪异步任务测试：立即返回、幂等、真实阶段、失败恢复。

这些是 P0-2 的核心验收点：
- 提交后必须秒级返回任务 ID，不能同步等待渲染（手机会超时）
- 同一 Idempotency-Key 重复提交不建两个任务
- 阶段必须是真实状态，不能只有一个假百分比
- 任务必须关联账号，刷新后可查
"""

from __future__ import annotations

import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient
from web.app import create_app
from web.db import Database
from web.oneclick_jobs import STAGE_PROGRESS, STAGES, OneClickManager

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="需要 ffmpeg")


@pytest.fixture()
def tiny_video(tmp_path):
    path = tmp_path / "tiny.mp4"
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10:duration=2",
            "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
        timeout=120,
    )
    return path


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "web")
    with TestClient(app) as c:
        c.post(
            "/api/v1/auth/register",
            json={"username": "asyncuser", "password": "password123"},
        )
        yield c
    app.state.manager.shutdown()
    app.state.oneclick.shutdown()


def test_custom_music_upload_is_saved_on_oneclick_job(client, tiny_video, tmp_path):
    music = tmp_path / "custom.wav"
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:a", "pcm_s16le", str(music),
        ],
        check=True,
        timeout=120,
    )
    with tiny_video.open("rb") as video_fh, tiny_video.open("rb") as reference_fh, music.open("rb") as music_fh:
        response = client.post(
            "/api/oneclick",
            files={
                "videos": ("tiny.mp4", video_fh, "video/mp4"),
                "reference": ("reference.mp4", reference_fh, "video/mp4"),
                "music": ("custom.wav", music_fh, "audio/wav"),
            },
            data={"anchor": "kills", "music_mode": "custom"},
        )
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["music_mode"] == "custom"
    assert job["music_name"].endswith("custom.wav")


def test_oneclick_can_explicitly_disable_background_music(client, tiny_video):
    with tiny_video.open("rb") as video_fh, tiny_video.open("rb") as reference_fh:
        response = client.post(
            "/api/oneclick",
            files={
                "videos": ("tiny.mp4", video_fh, "video/mp4"),
                "reference": ("reference.mp4", reference_fh, "video/mp4"),
            },
            data={"anchor": "kills", "music_mode": "none"},
        )
    assert response.status_code == 202, response.text
    assert response.json()["music_mode"] == "none"


def test_oneclick_manager_migrates_existing_database_schema(tmp_path):
    db_path = tmp_path / "legacy.db"
    db = Database(db_path)
    db.execute(
        """
        CREATE TABLE oneclick_jobs (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            stage TEXT NOT NULL DEFAULT 'queued',
            progress REAL NOT NULL DEFAULT 0,
            message TEXT NOT NULL DEFAULT '',
            error TEXT NOT NULL DEFAULT '',
            anchor TEXT NOT NULL DEFAULT 'kills',
            kill_pre REAL NOT NULL DEFAULT 3.0,
            kill_post REAL NOT NULL DEFAULT 3.0,
            videos TEXT NOT NULL DEFAULT '[]',
            reference TEXT NOT NULL DEFAULT '',
            total_bytes INTEGER NOT NULL DEFAULT 0,
            result TEXT NOT NULL DEFAULT '{}',
            work_dir TEXT NOT NULL DEFAULT '',
            submission_key TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    manager = OneClickManager(db, tmp_path / "legacy-jobs")
    try:
        columns = {row["name"] for row in db.query("PRAGMA table_info(oneclick_jobs)")}
        assert {"music_mode", "music_name", "music_path"} <= columns
    finally:
        manager.shutdown()
        db.close()


def test_submit_returns_immediately_with_job_id(client, tiny_video):
    """关键：提交必须在秒级返回，不能同步等渲染完成。"""
    with tiny_video.open("rb") as fh:
        started = time.time()
        resp = client.post(
            "/api/oneclick",
            files={
                "videos": ("tiny.mp4", fh, "video/mp4"),
                "reference": ("tiny.mp4", tiny_video.open("rb"), "video/mp4"),
            },
            data={"anchor": "kills"},
        )
        elapsed = time.time() - started
    assert resp.status_code == 202, resp.text
    data = resp.json()
    assert data["id"]
    assert data["stage"] in STAGES
    # 同步版本要跑几分钟；异步版只收文件，必须远快于此
    assert elapsed < 30, f"提交耗时 {elapsed:.1f}s，说明仍在同步等待渲染"


def test_submit_requires_login(tmp_path, tiny_video):
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as c, tiny_video.open("rb") as fh:
            resp = c.post(
                "/api/oneclick",
                files={
                    "videos": ("tiny.mp4", fh, "video/mp4"),
                    "reference": ("tiny.mp4", tiny_video.open("rb"), "video/mp4"),
                },
            )
        assert resp.status_code == 401
    finally:
        app.state.manager.shutdown()
        app.state.oneclick.shutdown()


def test_idempotency_key_does_not_duplicate(client, tiny_video):
    """同一提交标识重复提交，必须返回同一个任务而不是建两个。"""
    headers = {"Idempotency-Key": "same-key-001"}
    ids = []
    for _ in range(2):
        with tiny_video.open("rb") as fh:
            resp = client.post(
                "/api/oneclick",
                files={
                    "videos": ("tiny.mp4", fh, "video/mp4"),
                    "reference": ("tiny.mp4", tiny_video.open("rb"), "video/mp4"),
                },
                data={"anchor": "kills"},
                headers=headers,
            )
        assert resp.status_code == 202, resp.text
        ids.append(resp.json()["id"])
    assert ids[0] == ids[1], "重复提交创建了两个任务"


def test_status_reports_real_stage(client, tiny_video):
    with tiny_video.open("rb") as fh:
        resp = client.post(
            "/api/oneclick",
            files={
                "videos": ("tiny.mp4", fh, "video/mp4"),
                "reference": ("tiny.mp4", tiny_video.open("rb"), "video/mp4"),
            },
            data={"anchor": "kills"},
        )
    job_id = resp.json()["id"]
    status = client.get(f"/api/oneclick/{job_id}").json()
    assert status["stage"] in STAGES
    assert status["stage_label"]
    assert 0.0 <= status["progress"] <= 100.0


def test_stage_progress_is_monotonic():
    """阶段进度必须单调递增，否则进度条会倒退。"""
    order = ["queued", "uploaded", "reference", "recognize", "select", "render", "mix", "verify", "done"]
    values = [STAGE_PROGRESS[s] for s in order]
    assert values == sorted(values), values


def test_all_stages_have_labels():
    for stage in STAGE_PROGRESS:
        assert stage in STAGES, f"{stage} 缺少可读标签"


def test_task_list_survives_restart(tmp_path, tiny_video):
    """任务记录必须持久化，重启后仍可查看。"""
    root = tmp_path / "web"
    app1 = create_app(root)
    try:
        with TestClient(app1) as c1, tiny_video.open("rb") as fh:
            c1.post(
                "/api/v1/auth/register",
                json={"username": "persist", "password": "password123"},
            )
            resp = c1.post(
                "/api/oneclick",
                files={
                    "videos": ("tiny.mp4", fh, "video/mp4"),
                    "reference": ("tiny.mp4", tiny_video.open("rb"), "video/mp4"),
                },
            )
            job_id = resp.json()["id"]
    finally:
        app1.state.manager.shutdown()
        app1.state.oneclick.shutdown()

    app2 = create_app(root)
    try:
        with TestClient(app2) as c2:
            c2.post(
                "/api/v1/auth/login",
                json={"username": "persist", "password": "password123"},
            )
            listing = c2.get("/api/oneclick").json()
            assert job_id in [j["id"] for j in listing["jobs"]]
    finally:
        app2.state.manager.shutdown()
        app2.state.oneclick.shutdown()


def test_interrupted_job_marked_failed_on_restart(tmp_path):
    """重启时未完成的任务必须标为失败，不能假装成功。"""
    root = tmp_path / "web"
    db = Database(root / "kingclip.db")
    manager = OneClickManager(db, root / "oneclick")
    manager.shutdown()

    # 手工插入一条 running 状态的任务
    db.execute(
        "INSERT INTO oneclick_jobs(id,user_id,status,stage,progress,message,error,"
        "anchor,kill_pre,kill_post,videos,reference,total_bytes,result,work_dir,"
        "submission_key,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("aaaabbbbcccc", "u1", "running", "render", 80.0, "", "", "kills", 3.0, 3.0,
         "[]", "ref.mp4", 0, "{}", "", "", time.time(), time.time()),
    )
    db.close()

    db2 = Database(root / "kingclip.db")
    manager2 = OneClickManager(db2, root / "oneclick")
    try:
        job = manager2.get("aaaabbbbcccc")
        assert job is not None
        assert job.status == "failed"
        assert "重启" in job.error
    finally:
        manager2.shutdown()


def test_expired_jobs_are_swept(tmp_path):
    """超过保留期的任务目录与记录都要清掉。"""
    root = tmp_path / "web"
    db = Database(root / "kingclip.db")
    manager = OneClickManager(db, root / "oneclick")
    try:
        work = root / "oneclick" / "oldjob"
        work.mkdir(parents=True)
        (work / "oneclick_final.mp4").write_bytes(b"x" * 64)
        old = time.time() - 40 * 24 * 3600
        db.execute(
            "INSERT INTO oneclick_jobs(id,user_id,status,stage,progress,message,error,"
            "anchor,kill_pre,kill_post,videos,reference,total_bytes,result,work_dir,"
            "submission_key,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("oldjob000001", "u1", "done", "done", 100.0, "", "", "kills", 3.0, 3.0,
             "[]", "ref.mp4", 0, "{}", str(work), "", old, old),
        )
        removed = manager.sweep_expired(days=15)
        assert removed == 1
        assert not work.exists()
    finally:
        manager.shutdown()


def test_upload_log_does_not_leak_secrets(tmp_path, caplog):
    """上传日志只记数量与状态，不得出现密码或会话。"""
    import logging

    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as c:
            c.post(
                "/api/v1/auth/register",
                json={"username": "loguser", "password": "supersecret123"},
            )
            with caplog.at_level(logging.INFO, logger="kingclip.upload"):
                tiny = tmp_path / "t.mp4"
                tiny.write_bytes(b"\x00" * 2048)
                with tiny.open("rb") as fh:
                    c.post(
                        "/api/oneclick",
                        files={
                            "videos": ("t.mp4", fh, "video/mp4"),
                            "reference": ("t.mp4", tiny.open("rb"), "video/mp4"),
                        },
                    )
        text = caplog.text
        assert "supersecret123" not in text
        assert "bytes_received" in text or "upload" in text
    finally:
        app.state.manager.shutdown()
        app.state.oneclick.shutdown()
