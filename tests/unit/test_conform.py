"""多规格归一单元测试：纯逻辑，不调用 ffmpeg。"""

from __future__ import annotations

import pytest

from kingclip.conform import ConformError, VideoSpec, fit_filter, needs_conform, pick_target


def spec(w: int, h: int, fps: float = 30.0) -> VideoSpec:
    return VideoSpec(width=w, height=h, fps=fps)


# ---------- 规格校验 ----------


@pytest.mark.parametrize(("w", "h"), [(0, 1080), (1920, 0), (-1, 720)])
def test_invalid_resolution_rejected(w, h):
    with pytest.raises(ConformError, match="分辨率无效"):
        VideoSpec(width=w, height=h, fps=30)


def test_invalid_fps_rejected():
    with pytest.raises(ConformError, match="帧率无效"):
        VideoSpec(width=1920, height=1080, fps=0)


def test_area_and_aspect():
    s = spec(1920, 1080)
    assert s.area == 1920 * 1080
    assert s.aspect == pytest.approx(16 / 9)
    assert s.key() == "1920x1080@30"


# ---------- 目标选择 ----------


def test_single_spec_is_target():
    target = pick_target([spec(1280, 720)])
    assert (target.width, target.height, target.fps) == (1280, 720, 30.0)


def test_most_common_resolution_wins():
    specs = [spec(1280, 720), spec(1280, 720), spec(1920, 1080)]
    target = pick_target(specs)
    assert (target.width, target.height) == (1280, 720)


def test_tie_breaks_to_larger_area():
    # 各出现一次，取面积大的，避免把大画面缩小
    target = pick_target([spec(1920, 1080), spec(1280, 720)])
    assert (target.width, target.height) == (1920, 1080)


def test_fps_uses_most_common():
    specs = [spec(1280, 720, 60), spec(1280, 720, 30), spec(1280, 720, 30)]
    assert pick_target(specs).fps == 30.0


def test_fps_tie_breaks_to_lower():
    # 30 与 60 各一，取 30：体积小一半，观感差异小
    assert pick_target([spec(1280, 720, 60), spec(1280, 720, 30)]).fps == 30.0


def test_target_dimensions_are_even():
    # 奇数分辨率会被 H.264 拒绝，选择阶段就要抹平
    target = pick_target([spec(1281, 721)])
    assert target.width % 2 == 0 and target.height % 2 == 0


def test_empty_specs_rejected():
    with pytest.raises(ConformError, match="没有可用的素材规格"):
        pick_target([])


# ---------- 是否需要归一 ----------


def test_identical_specs_need_no_conform():
    specs = [spec(1280, 720), spec(1280, 720)]
    assert needs_conform(specs) is False


def test_mixed_resolution_needs_conform():
    assert needs_conform([spec(1280, 720), spec(1920, 1080)]) is True


def test_mixed_fps_needs_conform():
    assert needs_conform([spec(1280, 720, 30), spec(1280, 720, 60)]) is True


def test_single_spec_needs_no_conform():
    assert needs_conform([spec(1280, 720)]) is False


# ---------- 滤镜 ----------


def test_fit_filter_contains_required_parts():
    text = fit_filter(spec(1280, 720, 30))
    assert "scale=1280:720:force_original_aspect_ratio=decrease" in text
    assert "pad=1280:720:(ow-iw)/2:(oh-ih)/2" in text
    assert "setsar=1" in text  # 缺了它，非方形像素的素材会让拼接失败
    assert text.endswith("fps=30")


def test_fit_filter_rounds_fractional_fps():
    assert fit_filter(spec(1280, 720, 29.97)).endswith("fps=30")


def test_fit_filter_uses_even_dimensions():
    text = fit_filter(VideoSpec(1281, 721, 30))
    assert "scale=1280:720:" in text
