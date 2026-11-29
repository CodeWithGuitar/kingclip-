"""Web Demo 集成测试：真实走一遍「上传 → 识别 → 裁剪 → 混音 → 出片」。

用 FastAPI TestClient 在同一进程里跑，任务在后台线程执行，测试侧轮询状态。
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from web.app import create_app

pytestmark = pytest.mark.slow

TIMEOUT_SEC = 180


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    app = create_app(tmp_path_factory.mktemp("web_root"))
    with TestClient(app) as c:
        yield c
    app.state.manager.shutdown()


def wait_done(client: TestClient, job_id: str) -> dict:
    deadline = time.time() + TIMEOUT_SEC
    last = {}
    while time.time() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        last = resp.json()
        if last["status"] in ("done", "failed"):
            return last
        time.sleep(0.5)
    raise AssertionError(f"任务超时未完成，最后状态：{last}")


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


def test_index_page_served(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "KingClip" in resp.text


def test_unknown_job_returns_404(client):
    assert client.get("/api/jobs/deadbeef").status_code == 404


def test_rejects_unsupported_upload(client):
    resp = client.post(
        "/api/jobs",
        files={"videos": ("note.txt", b"hello", "text/plain")},
    )
    assert resp.status_code == 400
    assert "不支持的文件类型" in resp.json()["detail"]


def test_full_job_without_bgm(client, synth_video):
    video, _truth = synth_video
    with video.open("rb") as fh:
        resp = client.post(
            "/api/jobs",
            files={"videos": (video.name, fh, "video/mp4")},
        )
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["id"]

    final = wait_done(client, job_id)
    assert final["status"] == "done", final.get("error")
    assert final["clip_count"] >= 1
    assert final["duration_sec"] > 0
    assert final["has_output"] is True
    assert final["bgm_source"] == ""

    # 事件应带中文标签，前端直接展示
    labels = [c["label"] for c in final["clips"]]
    assert any(label and label != clip["event_type"]
               for label, clip in zip(labels, final["clips"], strict=True))

    # 成片可访问
    media = client.get(f"/api/jobs/{job_id}/video")
    assert media.status_code == 200
    assert media.headers["content-type"].startswith("video/mp4")
    assert len(media.content) > 10_000

    dl = client.get(f"/api/jobs/{job_id}/download")
    assert dl.status_code == 200
    assert "attachment" in dl.headers.get("content-disposition", "")


def test_mixed_resolution_job_succeeds(client, synth_video, tmp_path):
    """两台手机录的素材（16:9 + 4:3）应能合成一个成片，而不是报错拒绝。"""
    import subprocess

    from kingclip.video.probe import probe

    video, _truth = synth_video
    variant = tmp_path / "four3.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(video),
         "-vf", "scale=960:720", "-c:a", "copy", str(variant)],
        check=True, capture_output=True, timeout=180,
    )
    assert probe(video).display_size != probe(variant).display_size

    with video.open("rb") as a, variant.open("rb") as b:
        resp = client.post(
            "/api/jobs",
            files=[
                ("videos", (video.name, a, "video/mp4")),
                ("videos", (variant.name, b, "video/mp4")),
            ],
        )
    assert resp.status_code == 202, resp.text

    final = wait_done(client, resp.json()["id"])
    assert final["status"] == "done", final.get("error")
    assert final["has_output"] is True
    assert final["clip_count"] >= 2  # 两段素材都要有片段


def test_job_with_bgm_extracted_from_reference(client, synth_video):
    """用同一段合成视频当参考素材：它自带静音 AAC 音轨，正好验证抽轨+混音链路。"""
    video, _truth = synth_video
    with video.open("rb") as vf, video.open("rb") as ref:
        resp = client.post(
            "/api/jobs",
            files={
                "videos": (video.name, vf, "video/mp4"),
                "bgm_video": ("ref.mp4", ref, "video/mp4"),
            },
        )
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["id"]
    assert resp.json()["bgm_source"] == "从参考视频提取"

    final = wait_done(client, job_id)
    assert final["status"] == "done", final.get("error")
    assert final["has_output"] is True
    media = client.get(f"/api/jobs/{job_id}/video")
    assert media.status_code == 200
    assert len(media.content) > 10_000
