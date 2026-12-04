"""留存清理测试：真实删除、越界保护、幂等、审计日志。"""

from __future__ import annotations

import json

import pytest
from web.db import Database
from web.retention import RetentionService

DAY = 24 * 3600


@pytest.fixture()
def env(tmp_path):
    root = tmp_path / "web_runs"
    (root / "jobs").mkdir(parents=True)
    (root / "uploads").mkdir(parents=True)
    db = Database(root / "kingclip.db")
    return root, db


def _make_service(root, db, now):
    return RetentionService(db, work_root=root, clock=lambda: now)


def test_expires_at_uses_retention_days(env):
    root, db = env
    service = _make_service(root, db, 1000.0)
    # 成片保留期为 15 天
    assert service.expires_at_for(0) == 15 * DAY
    assert service.expires_at_for(1000.0) == 1000.0 + 15 * DAY


def test_sweep_deletes_expired_media_file(env):
    root, db = env
    media_file = root / "uploads" / "clip.mp4"
    media_file.write_bytes(b"x" * 128)
    db.execute(
        "INSERT INTO media(id, user_id, filename, path, created_at, expires_at) "
        "VALUES('m1', NULL, 'clip.mp4', ?, 0, 1.0)",
        (str(media_file),),
    )
    stats = _make_service(root, db, 100.0).sweep()
    assert stats["media"] == 1
    assert stats["bytes_freed"] >= 128
    assert not media_file.exists()
    assert db.query_one("SELECT id FROM media WHERE id='m1'") is None


def test_sweep_keeps_unexpired_media(env):
    root, db = env
    media_file = root / "uploads" / "keep.mp4"
    media_file.write_bytes(b"keep")
    future = 100.0 + 10 * DAY
    db.execute(
        "INSERT INTO media(id, user_id, filename, path, created_at, expires_at) "
        "VALUES('m2', NULL, 'keep.mp4', ?, 0, ?)",
        (str(media_file), future),
    )
    stats = _make_service(root, db, 100.0).sweep()
    assert stats["media"] == 0
    assert media_file.exists()


def test_sweep_deletes_expired_job(env):
    root, db = env
    job_dir = root / "jobs" / "abc123456789"
    job_dir.mkdir()
    (job_dir / "final.mp4").write_bytes(b"v" * 64)
    upload_dir = root / "uploads" / "abc123456789dead"
    upload_dir.mkdir()
    (upload_dir / "source.mp4").write_bytes(b"s" * 32)
    db.execute(
        "INSERT INTO jobs(id, status, stage, created_at, updated_at, expires_at) "
        "VALUES('abc123456789','done','done',0,0,1.0)"
    )
    stats = _make_service(root, db, 100.0).sweep()
    assert stats["jobs"] == 1
    assert not job_dir.exists()
    assert not upload_dir.exists()
    assert db.query_one("SELECT id FROM jobs WHERE id='abc123456789'") is None


def test_sweep_is_idempotent(env):
    root, db = env
    db.execute(
        "INSERT INTO jobs(id, status, stage, created_at, updated_at, expires_at) "
        "VALUES('gone00000000','done','done',0,0,1.0)"
    )
    service = _make_service(root, db, 100.0)
    assert service.sweep()["jobs"] == 1
    assert service.sweep()["jobs"] == 0


def test_sweep_never_deletes_outside_work_root(env, tmp_path):
    """媒体记录指向工作区外的文件时，绝不能删。"""
    root, db = env
    outside = tmp_path / "precious.txt"
    outside.write_text("do not delete", encoding="utf-8")
    db.execute(
        "INSERT INTO media(id, user_id, filename, path, created_at, expires_at) "
        "VALUES('m3', NULL, 'precious.txt', ?, 0, 1.0)",
        (str(outside),),
    )
    _make_service(root, db, 100.0).sweep()
    assert outside.exists()
    # 数据库记录仍然要清，否则会一直重试
    assert db.query_one("SELECT id FROM media WHERE id='m3'") is None


def test_sweep_purges_expired_sessions(env):
    root, db = env
    db.execute("INSERT INTO users(id, username, created_at) VALUES('u1','a',0)")
    db.execute(
        "INSERT INTO sessions(id, user_id, created_at, expires_at) VALUES('s-old','u1',0,1.0)"
    )
    db.execute(
        "INSERT INTO sessions(id, user_id, created_at, expires_at) VALUES('s-new','u1',0,99999)"
    )
    stats = _make_service(root, db, 100.0).sweep()
    assert stats["sessions"] == 1
    assert db.query_one("SELECT id FROM sessions WHERE id='s-new'") is not None


def test_sweep_purges_expired_oauth_states(env):
    root, db = env
    db.execute(
        "INSERT INTO oauth_states(state, provider, created_at, expires_at) "
        "VALUES('st','wechat',0,1.0)"
    )
    stats = _make_service(root, db, 100.0).sweep()
    assert stats["oauth_states"] == 1


def test_sweep_writes_audit_log(env):
    root, db = env
    db.execute(
        "INSERT INTO jobs(id, status, stage, created_at, updated_at, expires_at) "
        "VALUES('audit0000000','done','done',0,0,1.0)"
    )
    _make_service(root, db, 100.0).sweep()
    log = root / "logs" / "retention.log"
    assert log.is_file()
    payload = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert payload["event"] == "sweep"
    assert payload["jobs"] == 1


def test_sweep_with_nothing_expired_writes_no_log(env):
    root, db = env
    _make_service(root, db, 100.0).sweep()
    assert not (root / "logs" / "retention.log").exists()


def test_background_thread_starts_and_stops(env):
    root, db = env
    service = RetentionService(db, work_root=root, interval_sec=0.05)
    service.start_background()
    assert service._thread is not None
    service.stop_background()
    assert service._thread is None
