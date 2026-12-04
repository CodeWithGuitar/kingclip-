"""V1 API 集成测试：认证、任务历史、用户隔离。"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from web.app import create_app
from web.jobs import Job


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "web_runs")
    with TestClient(app) as c:
        yield c


def _register(client, username="alice", password="password123"):
    resp = client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["user"]


def test_providers_endpoint_lists_both(client, monkeypatch):
    monkeypatch.delenv("WECHAT_APP_ID", raising=False)
    monkeypatch.delenv("QQ_APP_ID", raising=False)
    data = client.get("/api/v1/auth/providers").json()
    ids = {p["id"] for p in data["providers"]}
    assert ids == {"wechat", "qq"}
    assert all(p["available"] is False for p in data["providers"])


def test_me_requires_login(client):
    assert client.get("/api/v1/me").status_code == 401


def test_register_then_me(client):
    _register(client)
    resp = client.get("/api/v1/me")
    assert resp.status_code == 200
    assert resp.json()["user"]["username"] == "alice"


def test_duplicate_register_rejected(client):
    _register(client)
    resp = client.post(
        "/api/v1/auth/register", json={"username": "alice", "password": "password456"}
    )
    assert resp.status_code == 400


def test_login_with_wrong_password(client):
    _register(client)
    client.post("/api/v1/auth/logout")
    resp = client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": "wrongpass1"}
    )
    assert resp.status_code == 401


def test_logout_clears_session(client):
    _register(client)
    client.post("/api/v1/auth/logout")
    assert client.get("/api/v1/me").status_code == 401


def test_jobs_list_empty_for_new_user(client):
    _register(client)
    data = client.get("/api/v1/jobs").json()
    assert data["jobs"] == []
    assert data["signed_in"] is True


def test_jobs_list_includes_submitted_job(client):
    """这是修复'记录消失'的核心断言：提交后能列出历史任务。"""
    _register(client)
    manager = client.app.state.manager
    job = manager.submit(
        [__file__],  # 路径不参与此断言，只验证索引
        anchor="kills",
        user_id=client.get("/api/v1/me").json()["user"]["id"],
    )
    data = client.get("/api/v1/jobs").json()
    assert data["count"] == 1
    assert data["jobs"][0]["id"] == job.id


def test_jobs_list_survives_restart(tmp_path):
    """重启后历史任务仍能列出——这是用户抱怨的直接场景。

    注意：恢复流程只接受 uploads 目录内的原片路径（防路径穿越），
    所以这里必须把素材放在 uploads 下，不能用仓库里的测试文件。
    """
    root = tmp_path / "web_runs"
    uploads = root / "uploads"
    uploads.mkdir(parents=True)
    source = uploads / "sample.mp4"
    source.write_bytes(b"\x00" * 64)

    app1 = create_app(root)
    with TestClient(app1) as c1:
        _register(c1)
        user_id = c1.get("/api/v1/me").json()["user"]["id"]
        job = c1.app.state.manager.submit([source], anchor="kills", user_id=user_id)
        job_id = job.id
        assert c1.get("/api/v1/jobs").json()["count"] == 1

    app2 = create_app(root)
    with TestClient(app2) as c2:
        c2.post("/api/v1/auth/login", json={"username": "alice", "password": "password123"})
        data = c2.get("/api/v1/jobs").json()
        assert job_id in [j["id"] for j in data["jobs"]]


def test_jobs_are_user_isolated(client):
    _register(client, "alice")
    alice_id = client.get("/api/v1/me").json()["user"]["id"]
    manager = client.app.state.manager
    job = manager.submit([__file__], anchor="kills", user_id=alice_id)
    client.post("/api/v1/auth/logout")

    _register(client, "bob")
    data = client.get("/api/v1/jobs").json()
    assert job.id not in [j["id"] for j in data["jobs"]]
    # 直接按 ID 访问别人的任务也应 404，不能泄露存在性
    assert client.get(f"/api/v1/jobs/{job.id}").status_code == 404


def test_anonymous_jobs_not_visible_to_logged_in_user(client):
    """历史遗留的匿名任务不属于任何账号，登录后不应看到。"""
    manager = client.app.state.manager
    anon_job = manager.submit([__file__], anchor="kills", user_id="")
    _register(client)
    data = client.get("/api/v1/jobs").json()
    assert anon_job.id not in [j["id"] for j in data["jobs"]]


def test_jobs_list_requires_login(client):
    """登录后才能使用：未登录一律 401，不返回任何任务。"""
    resp = client.get("/api/v1/jobs")
    assert resp.status_code == 401


def test_project_create_and_list(client):
    _register(client)
    resp = client.post("/api/v1/projects", json={"name": "第一个项目"})
    assert resp.status_code == 201
    project_id = resp.json()["id"]
    listing = client.get("/api/v1/projects").json()["projects"]
    assert [p["id"] for p in listing] == [project_id]


def test_project_requires_login(client):
    assert client.get("/api/v1/projects").status_code == 401
    assert client.post("/api/v1/projects", json={"name": "x"}).status_code == 401


def test_project_delete(client):
    _register(client)
    project_id = client.post("/api/v1/projects", json={"name": "临时"}).json()["id"]
    assert client.delete(f"/api/v1/projects/{project_id}").json()["ok"] is True
    assert client.get(f"/api/v1/projects/{project_id}").status_code == 404


def test_project_isolated_between_users(client):
    _register(client, "alice")
    project_id = client.post("/api/v1/projects", json={"name": "alice 的"}).json()["id"]
    client.post("/api/v1/auth/logout")
    _register(client, "bob")
    assert client.get(f"/api/v1/projects/{project_id}").status_code == 404


def test_authorize_rejects_unconfigured_provider(client, monkeypatch):
    monkeypatch.delenv("WECHAT_APP_ID", raising=False)
    resp = client.get("/api/v1/auth/wechat/authorize")
    assert resp.status_code == 400
    assert "尚未配置" in resp.text


def test_callback_rejects_bad_state(client):
    resp = client.get("/api/v1/auth/wechat/callback?state=forged&code=x", follow_redirects=False)
    assert resp.status_code == 400


def test_status_endpoint(client):
    _register(client)
    data = client.get("/api/v1/status").json()
    assert data["ok"] is True
    assert data["signed_in"] is True


def test_legacy_health_still_works(client):
    """新增链路不能破坏旧接口。"""
    assert client.get("/api/health").json()["ok"] is True


def test_legacy_job_endpoint_still_works(client):
    """旧接口保持可用，但同样要求登录且只返回自己的任务。"""
    _register(client, "legacytester")
    user_id = client.get("/api/v1/me").json()["user"]["id"]
    manager = client.app.state.manager
    job = manager.submit([__file__], anchor="kills", user_id=user_id)
    resp = client.get(f"/api/jobs/{job.id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == job.id


def test_job_snapshot_carries_timestamps():
    job = Job(id="abc123456789")
    snap = job.snapshot()
    assert "created_at" in snap and "updated_at" in snap
    assert snap["user_id"] == ""
    assert isinstance(time.time(), float)
