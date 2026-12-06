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
    """登录后才能使用，所以 fixture 里先注册并登录一个测试账号。"""
    app = create_app(tmp_path_factory.mktemp("web_root"))
    with TestClient(app) as c:
        resp = c.post(
            "/api/v1/auth/register",
            json={"username": "webtester", "password": "password123"},
        )
        assert resp.status_code == 200, resp.text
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
    assert 'value="kills"' in resp.text
    assert 'value="broadcast"' not in resp.text
    assert "个人击杀计数" in resp.text
    assert "粗剪和一键精剪统一使用这组时间" in resp.text
    assert 'value="score"' not in resp.text
    assert "观战用这个" not in resp.text
    assert "自己打的录屏用这个" not in resp.text
    assert "error-hint" in resp.text
    # 资源版本号会随前端发布递增，这里只断言"带版本参数"，不锁死具体值
    assert 'src="/app.js?v=' in resp.text
    assert 'href="/style.css?v=' in resp.text
    # 历史任务区：刷新后能找回之前成片的入口
    assert 'id="step-history"' in resp.text
    assert 'id="history-list"' in resp.text
    # 「项目 · 素材」已下线：最近任务已覆盖成片查看
    assert "library-view" not in resp.text
    assert "项目 · 素材" not in resp.text
    assert "editor-view" in resp.text
    assert 'data-view="editor-view"' not in resp.text
    assert "手机编辑器" not in resp.text
    assert 'class="result-fine-edit hidden" id="result-fine-edit"' in resp.text
    assert "data-open-editor" not in resp.text
    assert 'id="editor-source"' in resp.text
    assert "Prototype sample · 非本次结果" in resp.text
    assert 'id="trim-in-handle"' in resp.text
    assert 'id="trim-out-handle"' in resp.text
    assert "原片范围 · 拖动把手裁切" in resp.text
    assert "分割后原片段一分为二" in resp.text
    assert 'id="split-summary"' in resp.text
    assert 'id="bgm-video-card"' in resp.text
    assert 'id="bgm-video-preview"' in resp.text
    assert 'id="editor-source-select"' in resp.text
    assert 'id="add-source-clip"' in resp.text
    assert 'id="editor-tab-original"' in resp.text
    assert 'id="editor-tab-roughcut"' in resp.text
    assert 'id="original-editor-view"' in resp.text
    assert 'id="roughcut-output-view"' in resp.text
    assert 'id="roughcut-video"' in resp.text
    assert 'id="roughcut-clip-list"' in resp.text
    assert "保留 15 天" in resp.text
    # 登录弹窗已接真实后端：有表单字段与状态位，不再是纯演示文案
    assert 'id="auth-form"' in resp.text
    assert 'id="auth-username"' in resp.text
    assert 'id="auth-password"' in resp.text
    assert 'id="auth-tab-register"' in resp.text
    assert 'id="account-dialog"' in resp.text
    assert "导出成片" in resp.text
    assert 'href="/style.css?v=' in resp.text


def test_result_launched_editor_script_is_served(client):
    response = client.get("/app.js")
    assert response.status_code == 200
    assert "enterFineEditor" in response.text
    assert "function hasEditableClips(job)" in response.text
    assert 'job.status === "done" && job.has_output' in response.text
    assert "clip.start" in response.text
    assert "source.duration_sec" in response.text
    assert "showEditorWorkspace" in response.text
    assert "renderRoughcutOutput" in response.text
    assert "source.videoUrl" in response.text
    assert "add-source-clip" in response.text
    assert "URL.createObjectURL(state.videoFile)" in response.text
    assert '$("roughcut-clip-list")' in response.text
    assert '$("editor-tab-original")' in response.text
    assert '$("editor-tab-roughcut")' in response.text
    assert "clip.output_end" in response.text
    assert "split-current" in response.text
    assert "setTrimBoundary" in response.text
    assert "setPlayheadAtTrimPosition" in response.text
    assert "activeTrimHandle" in response.text
    assert 'trimControl.classList.add("hidden")' in response.text
    assert "updateSplitSummary" in response.text
    assert "在 ${local.toFixed(1)} 秒处分割" in response.text
    assert "Number($(\"editor-playhead\").value || 0)" in response.text
    assert "state.editorClips" in response.text
    assert "showDemoToast" in response.text
    assert "尚未保存或重新渲染" in response.text


def test_roughcut_editor_styles_include_mobile_timeline_controls(client):
    response = client.get("/style.css")
    assert response.status_code == 200
    assert "appearance: none" in response.text
    assert "min-height: 44px" in response.text
    assert ".fine-segment.selected" in response.text
    assert ".fine-toolbar" in response.text
    assert ".editing-mode .workspace-nav" in response.text
    assert ".fine-trim-handle" in response.text
    assert "touch-action: none" in response.text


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
            data={"anchor": "broadcast"},
        )
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["id"]

    final = wait_done(client, job_id)
    assert final["status"] == "done", final.get("error")
    assert final["clip_count"] >= 1
    assert final["duration_sec"] > 0
    assert final["has_output"] is True
    assert final["bgm_source"] == ""
    assert final["sources"][0]["filename"] == final["clips"][0]["video"]
    assert final["sources"][0]["duration_sec"] > 0

    # 事件应带中文标签，前端直接展示
    labels = [c["label"] for c in final["clips"]]
    assert any(label and label != clip["event_type"]
               for label, clip in zip(labels, final["clips"], strict=True))

    # 成片可访问
    media = client.get(f"/api/jobs/{job_id}/video")
    assert media.status_code == 200
    assert media.headers["content-type"].startswith("video/mp4")
    assert len(media.content) > 10_000
    source = client.get(
        f"/api/jobs/{job_id}/sources/{final['sources'][0]['id']}/video",
        headers={"Range": "bytes=0-9"},
    )
    assert source.status_code == 206
    assert len(source.content) == 10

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
            data={"anchor": "broadcast"},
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
            data={"anchor": "broadcast"},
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


# ---------- 锚点选择 ----------

def test_rejects_unknown_anchor(client, synth_video):
    video, _truth = synth_video
    with video.open("rb") as fh:
        resp = client.post(
            "/api/jobs",
            files={"videos": (video.name, fh, "video/mp4")},
            data={"anchor": "nonsense"},
        )
    assert resp.status_code == 400
    assert "未知的识别方式" in resp.json()["detail"]


def test_rejects_negative_span(client, synth_video):
    video, _truth = synth_video
    with video.open("rb") as fh:
        resp = client.post(
            "/api/jobs",
            files={"videos": (video.name, fh, "video/mp4")},
            data={"anchor": "kills", "kill_pre": "-1", "kill_post": "2"},
        )
    assert resp.status_code == 400
    assert "不能为负" in resp.json()["detail"]


def test_default_anchor_is_kills(client, synth_video):
    video, _truth = synth_video
    with video.open("rb") as fh:
        resp = client.post(
            "/api/jobs",
            files={"videos": (video.name, fh, "video/mp4")},
        )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["anchor"] == "kills"
    wait_done(client, body["id"])


def test_kills_anchor_uses_fixed_span_around_each_kill(client, synth_video, monkeypatch):
    """kills 模式：以每次 +1 为锚点，左右定长截取，直接拼接。"""
    from kingclip.kill_counter import KillCounterScan, KillMoment, KillRect

    scan = KillCounterScan(
        rect=KillRect(0.7, 0.1, 0.02, 0.04),
        moments=[KillMoment(6.0, 1), KillMoment(12.0, 2)],
        frames=20, reads=20,
    )
    monkeypatch.setattr(
        "kingclip.kill_counter.scan_kill_counter", lambda meta, **kw: scan
    )

    video, _truth = synth_video
    with video.open("rb") as fh:
        resp = client.post(
            "/api/jobs",
            files={"videos": (video.name, fh, "video/mp4")},
            data={"anchor": "kills", "kill_pre": "2", "kill_post": "3"},
        )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["anchor"] == "kills"
    assert body["kill_pre"] == 2.0 and body["kill_post"] == 3.0

    final = wait_done(client, body["id"])
    assert final["status"] == "done", final.get("error")
    assert final["anchor"] == "kills"
    assert final["clip_count"] == 1
    clip = final["clips"][0]
    assert [event["label"] for event in clip["source_events"]] == [
        "个人击杀计数 K1",
        "个人击杀计数 K2",
    ]
    assert clip["output_start"] == 0.0
    assert clip["output_end"] == pytest.approx(clip["end"] - clip["start"], abs=0.05)
    assert final["duration_sec"] == pytest.approx(clip["output_end"], abs=0.6)


def test_kills_ocr_failure_is_reported_as_task_diagnostic(client, synth_video, monkeypatch):
    from kingclip.kill_counter import KillCounterError

    message = (
        "个人击杀计数 OCR 读取率只有 0%（0/40 帧）。"
        "扫描框是右上角小剑旁的个人计数区域。"
    )

    def fail_scan(meta, **kwargs):
        raise KillCounterError(message)

    monkeypatch.setattr("kingclip.kill_counter.scan_kill_counter", fail_scan)
    video, _truth = synth_video
    with video.open("rb") as fh:
        resp = client.post(
            "/api/jobs",
            files={"videos": (video.name, fh, "video/mp4")},
            data={"anchor": "kills"},
        )
    assert resp.status_code == 202
    failed = wait_done(client, resp.json()["id"])
    assert failed["status"] == "failed"
    assert failed["error"] == message
    assert "不支持的文件类型" not in failed["error"]


def test_reference_upload_in_unicode_work_root_is_accepted(synth_video, tmp_path, monkeypatch):
    from kingclip.kill_counter import KillCounterError

    app = create_app(tmp_path / "KingClip测试")

    def fail_scan(meta, **kwargs):
        raise KillCounterError("识别路径已到达个人击杀 OCR")

    monkeypatch.setattr("kingclip.kill_counter.scan_kill_counter", fail_scan)
    try:
        with TestClient(app) as localized_client:
            localized_client.post(
                "/api/v1/auth/register",
                json={"username": "localtester", "password": "password123"},
            )
            video, _truth = synth_video
            with video.open("rb") as source, video.open("rb") as reference:
                response = localized_client.post(
                    "/api/jobs",
                    files={
                        "videos": (video.name, source, "video/mp4"),
                        "bgm_video": (video.name, reference, "video/mp4"),
                    },
                    data={"anchor": "kills"},
                )
            assert response.status_code == 202, response.text
            failed = wait_done(localized_client, response.json()["id"])
            assert failed["status"] == "failed"
            assert failed["error"] == "识别路径已到达个人击杀 OCR"
    finally:
        app.state.manager.shutdown()
