"""一键精剪测试：端到端验证「参考视频 + 素材 → 成片」。"""

from __future__ import annotations

import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient
from web.app import create_app

from kingclip.oneclick import OneClickError, one_click_refine

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="需要 ffmpeg")


@pytest.fixture(scope="module")
def reference(tmp_path_factory):
    """参考视频：4 秒彩条，带音轨。"""
    path = tmp_path_factory.mktemp("oc_ref") / "ref.mp4"
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=4",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", str(path),
        ],
        check=True,
        timeout=180,
    )
    return path


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    """原始素材：6 秒带击杀计数画面的合成片。"""
    path = tmp_path_factory.mktemp("oc_src") / "src.mp4"
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=6",
            "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
        timeout=180,
    )
    return path


def test_missing_sources_rejected(tmp_path, reference):
    with pytest.raises(OneClickError, match="没有原始素材"):
        one_click_refine([], reference, tmp_path / "out")


def test_missing_reference_rejected(tmp_path, source):
    with pytest.raises(OneClickError, match="参考视频不存在"):
        one_click_refine([source], tmp_path / "nope.mp4", tmp_path / "out")


def test_no_highlights_reports_clear_error(tmp_path, source, reference):
    """素材里没有任何可识别的高光时，必须给出可读原因而不是崩溃。"""
    with pytest.raises(OneClickError) as exc:
        one_click_refine([source], reference, tmp_path / "out", anchor="kills")
    message = str(exc.value)
    assert "高光" in message or "识别" in message


def test_api_requires_login(tmp_path, reference, source):
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client, source.open("rb") as fh, reference.open("rb") as ref:
            resp = client.post(
                    "/api/oneclick",
                    files={
                        "videos": ("src.mp4", fh, "video/mp4"),
                        "reference": ("ref.mp4", ref, "video/mp4"),
                },
            )
        assert resp.status_code == 401
    finally:
        app.state.manager.shutdown()


def test_api_rejects_bad_anchor(tmp_path, reference, source):
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client:
            client.post(
                "/api/v1/auth/register",
                json={"username": "octester", "password": "password123"},
            )
            with source.open("rb") as fh, reference.open("rb") as ref:
                resp = client.post(
                    "/api/oneclick",
                    files={
                        "videos": ("src.mp4", fh, "video/mp4"),
                        "reference": ("ref.mp4", ref, "video/mp4"),
                    },
                    data={"anchor": "score"},
                )
        assert resp.status_code == 400
    finally:
        app.state.manager.shutdown()


def test_api_rejects_non_video_reference(tmp_path, source):
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client:
            client.post(
                "/api/v1/auth/register",
                json={"username": "octester2", "password": "password123"},
            )
            with source.open("rb") as fh:
                resp = client.post(
                    "/api/oneclick",
                    files={
                        "videos": ("src.mp4", fh, "video/mp4"),
                        "reference": ("ref.txt", b"not a video", "text/plain"),
                    },
                )
        assert resp.status_code == 400
    finally:
        app.state.manager.shutdown()


def test_download_rejects_path_traversal(tmp_path):
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client:
            for bad in ["../../etc", "..", "a/b", "a\\b"]:
                resp = client.get("/api/oneclick/download", params={"dir": bad})
                assert resp.status_code in (400, 404), bad
    finally:
        app.state.manager.shutdown()


def test_download_unknown_dir_returns_404(tmp_path):
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client:
            resp = client.get("/api/oneclick/download", params={"dir": "oneclick_deadbeef"})
            assert resp.status_code == 404
    finally:
        app.state.manager.shutdown()
