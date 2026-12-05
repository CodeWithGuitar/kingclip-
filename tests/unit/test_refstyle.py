"""参考风格分析测试：转场分类、调色匹配、端到端分析、API。"""

from __future__ import annotations

import shutil
import subprocess

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from web.app import create_app

from kingclip.looks import look_filters
from kingclip.refstyle import (
    RefStyleError,
    analyze_reference,
    build_look_prototypes,
    classify_transition,
    match_look,
)

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="需要 ffmpeg")


# ---------- 转场分类 ----------
def _make_frames(kind: str) -> list[tuple[float, np.ndarray]]:
    """合成一段过渡帧序列，用来验证分类器。"""
    rng = np.random.default_rng(0)
    a = rng.integers(20, 90, size=(90, 160, 3), dtype=np.uint8)
    b = rng.integers(120, 200, size=(90, 160, 3), dtype=np.uint8)
    frames: list[tuple[float, np.ndarray]] = []
    total = 14
    for i in range(total):
        ratio = i / (total - 1)
        if kind == "cut":
            frame = a if ratio < 0.5 else b
        elif kind == "dissolve":
            frame = cv2.addWeighted(a, 1 - ratio, b, ratio, 0)
        elif kind == "fadeblack":
            frame = a if ratio < 0.25 else (np.zeros_like(a) if ratio < 0.75 else b)
        elif kind == "fadewhite":
            frame = a if ratio < 0.25 else (np.full_like(a, 250) if ratio < 0.75 else b)
        else:
            frame = a
        frames.append((i / 20.0, frame.astype(np.uint8)))
    return frames


def test_hard_cut_detected():
    kind, confidence, _detail = classify_transition(_make_frames("cut"))
    assert kind == "cut"
    assert confidence >= 0.5


def test_dissolve_detected():
    kind, _confidence, _detail = classify_transition(_make_frames("dissolve"))
    assert kind in {"dissolve", "fade"}


def test_fade_to_black_detected():
    kind, _confidence, _detail = classify_transition(_make_frames("fadeblack"))
    assert kind == "fadeblack"


def test_fade_to_white_detected():
    kind, _confidence, _detail = classify_transition(_make_frames("fadewhite"))
    assert kind == "fadewhite"


def test_too_few_frames_falls_back_to_cut():
    kind, confidence, _ = classify_transition([(0.0, np.zeros((90, 160, 3), np.uint8))])
    assert kind == "cut"
    assert confidence < 0.6


# ---------- 调色匹配 ----------
@pytest.fixture(scope="module")
def prototypes():
    return build_look_prototypes()


def test_prototypes_exclude_geometry_looks(prototypes):
    """镜像、色散、故障这类不改色彩统计的预设不能参与匹配。"""
    assert "mirror" not in prototypes
    assert "chroma" not in prototypes


def test_prototypes_cover_most_looks(prototypes):
    assert len(prototypes) >= 35


def test_black_and_white_is_reliably_recognized(prototypes):
    """黑白是唯一可靠的类别：偏移极大（实测 0.82），方向明确。

    这是用 13 场景测试集校准后的结论：
    - 黑白：偏移 0.82，识别方向正确
    - 高饱和：偏移 0.49，方向易混
    - 暖/冷/胶片：偏移 0.11~0.28，与素材自然差异（0.12）重叠，不可靠
    """
    import tempfile
    from pathlib import Path

    from kingclip.refstyle import _apply_look_to_image, _typical_frames

    frames = _typical_frames()
    assert frames, "需要典型画面"
    with tempfile.TemporaryDirectory() as tmp:
        out = _apply_look_to_image(frames[0], look_filters("noir"), Path(tmp))
    assert out is not None
    guess = match_look(out)
    assert guess.look_id in {"noir", "mono", "silver", "noir_film", "infrared", "oldfilm"}, (
        f"黑白画面被识别成 {guess.look_id}，说明黑白判定失效"
    )


def test_subtle_look_is_not_forced(prototypes):
    """轻微滤镜不该被强套：置信度必须低于套用阈值。

    实测证明素材本身的色调差异（0.12）与轻微滤镜（0.11~0.14）完全重叠，
    统计特征无法区分二者。此时必须压低置信度，让调用方退回原片。
    """
    import tempfile
    from pathlib import Path

    from kingclip.refstyle import LOW_CONFIDENCE_THRESHOLD, _apply_look_to_image, _typical_frames

    frames = _typical_frames()
    with tempfile.TemporaryDirectory() as tmp:
        out = _apply_look_to_image(frames[0], look_filters("warm"), Path(tmp))
    assert out is not None
    guess = match_look(out)
    assert guess.confidence < LOW_CONFIDENCE_THRESHOLD, (
        f"轻微滤镜置信度 {guess.confidence} 过高，会导致错套滤镜"
    )


def test_original_video_is_not_forced_into_a_look(prototypes):
    """原片绝不能被高置信度套上滤镜。

    实测发现：同一局游戏不同片段的色调差异可达 0.47，
    比很多滤镜造成的差异还大。所以「原片一定判成 original」这个假设不成立，
    真正该保证的是：不确定时置信度必须低，调用方会退回原片。
    """
    from kingclip.refstyle import LOW_CONFIDENCE_THRESHOLD, _typical_frames

    for frame in _typical_frames()[:4]:
        guess = match_look(frame)
        if guess.look_id != "original":
            assert guess.confidence < LOW_CONFIDENCE_THRESHOLD, (
                f"原片被高置信度判成 {guess.look_id}（{guess.confidence}），"
                "会导致错套滤镜"
            )


def test_confidence_within_range(prototypes):
    from kingclip.refstyle import _typical_frames

    guess = match_look(_typical_frames()[0])
    assert 0.0 <= guess.confidence <= 0.95
    assert guess.distance >= 0.0


def test_alternatives_are_provided(prototypes):
    """必须给出备选，让用户能自己换。"""
    import tempfile
    from pathlib import Path

    from kingclip.refstyle import _apply_look_to_image, _typical_frames

    frames = _typical_frames()
    with tempfile.TemporaryDirectory() as tmp:
        out = _apply_look_to_image(frames[0], look_filters("noir"), Path(tmp))
    guess = match_look(out)
    assert len(guess.alternatives) >= 1
    assert guess.look_id not in guess.alternatives


# ---------- 端到端 ----------
@pytest.fixture(scope="module")
def reference_video(tmp_path_factory):
    """一段带硬切和渐变的合成参考视频。"""
    path = tmp_path_factory.mktemp("refstyle") / "ref.mp4"
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=4",
            "-f", "lavfi", "-i", "smptebars=size=320x180:rate=25:duration=4",
            "-filter_complex",
            "[0][1]xfade=transition=fade:duration=0.5:offset=3.5[v]",
            "-map", "[v]", "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
        timeout=180,
    )
    return path


def test_analyze_reference_returns_recipe(reference_video):
    style = analyze_reference(reference_video)
    assert style.duration > 3.0
    assert style.shot_count >= 1
    assert style.recommended_look in {
        look.id for look in __import__("kingclip.looks", fromlist=["LOOKS"]).LOOKS
    }
    assert style.recommended_transition
    assert style.notes


def test_analyze_reference_rejects_missing_file(tmp_path):
    with pytest.raises(RefStyleError):
        analyze_reference(tmp_path / "not-there.mp4")


def test_transitions_have_valid_xfade(reference_video):
    from kingclip.looks import TRANSITIONS_BY_ID

    style = analyze_reference(reference_video)
    for item in style.transitions:
        assert item.xfade == "" or item.xfade in {
            t.xfade for t in TRANSITIONS_BY_ID.values()
        }


# ---------- API ----------
@pytest.fixture()
def client(tmp_path):
    """参考分析是重资源操作，必须登录后才能调用。"""
    app = create_app(tmp_path / "web_runs")
    with TestClient(app) as c:
        c.post(
            "/api/v1/auth/register",
            json={"username": "reftester", "password": "password123"},
        )
        yield c


def test_reference_analyze_endpoint(client, reference_video):
    with reference_video.open("rb") as fh:
        resp = client.post(
            "/api/v1/reference/analyze",
            files={"video": ("ref.mp4", fh, "video/mp4")},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["duration"] > 0
    assert "recommended_look" in data
    assert "recommended_transition" in data
    assert isinstance(data["notes"], list)


def test_reference_analyze_requires_login(tmp_path):
    """未登录调用重资源端点必须被拒，否则可被匿名打满 CPU。"""
    app = create_app(tmp_path / "web_runs")
    with TestClient(app) as c:
        resp = c.post(
            "/api/v1/reference/analyze",
            files={"video": ("ref.mp4", b"fake", "video/mp4")},
        )
    assert resp.status_code == 401


def test_reference_analyze_rejects_bad_type(client):
    resp = client.post(
        "/api/v1/reference/analyze",
        files={"video": ("evil.txt", b"not a video", "text/plain")},
    )
    assert resp.status_code == 400


def test_reference_analyze_rejects_empty_file(client):
    resp = client.post(
        "/api/v1/reference/analyze",
        files={"video": ("empty.mp4", b"", "video/mp4")},
    )
    assert resp.status_code == 400
