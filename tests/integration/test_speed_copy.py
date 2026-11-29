"""慢动作检测与复制的集成测试。

用时间轴完全已知的合成视频验证逻辑正确性。
注意：这不能证明真实参考视频里的慢动作能被可靠识别——真实效果无法验证，
已在 TEST_REPORT 中如实记录。
"""

from __future__ import annotations

import numpy as np
import pytest

from kingclip.config import load_pipeline_config
from kingclip.restyle import Slice, render_restyle
from kingclip.style import analyze_style
from kingclip.testing.synth import build_speed_reference
from kingclip.video.probe import probe
from kingclip.video.sampler import iter_frames


def _block_x(frame) -> float | None:
    """合成视频里红色方块的水平中心。"""
    b, g, r = (frame[:, :, i].astype(np.int16) for i in range(3))
    ys, xs = np.where((r > 180) & (g < 120) & (b < 120))
    return round(float(xs.mean()), 1) if len(xs) > 50 else None


@pytest.mark.slow
def test_slow_motion_detected_and_copied(tmp_path):
    ref = tmp_path / "ref.mp4"
    truth = build_speed_reference(ref, normal_sec=4.0, slow_sec=4.0, tail_sec=4.0)

    profile = analyze_style(ref)
    assert len(profile.slow_segments) == 1
    seg = profile.slow_segments[0]
    assert abs(seg.start - truth["slow_segments"][0]["start"]) < 0.5
    assert abs(seg.end - truth["slow_segments"][0]["end"]) < 0.5
    assert seg.factor == pytest.approx(2.0)

    # 素材没有任何慢动作；把参考检测到的倍率复制过来
    raw = tmp_path / "raw.mp4"
    build_speed_reference(raw, normal_sec=6.0, slow_sec=0.0, tail_sec=6.0)
    cfg = load_pipeline_config(None)
    result = render_restyle(
        [Slice(raw, 0.0, 12.0, speed=seg.factor)], cfg.clip, tmp_path / "out"
    )
    # 关键：成片时长不变，只是画面放慢
    assert abs(result.total_duration - 12.0) < 0.3

    meta = probe(result.output_path)
    at6 = next(iter_frames(meta, fps=1.0, start=6.0, max_frames=1))
    # 放慢 2x 后，成片 6s 应对应源素材约 3s 的位置
    source_meta = probe(raw)
    at3 = next(iter_frames(source_meta, fps=1.0, start=3.0, max_frames=1))
    assert _block_x(at6.image) is not None
    assert abs(_block_x(at6.image) - _block_x(at3.image)) < 30.0


@pytest.mark.slow
def test_speed_one_output_keeps_source_timing(tmp_path):
    """speed=1.0 必须和旧行为一致：方块位置逐点对齐源视频。"""
    raw = tmp_path / "raw.mp4"
    build_speed_reference(raw, normal_sec=6.0, slow_sec=0.0, tail_sec=6.0)
    cfg = load_pipeline_config(None)
    result = render_restyle([Slice(raw, 0.0, 6.0)], cfg.clip, tmp_path / "out")
    assert abs(result.total_duration - 6.0) < 0.3

    meta = probe(result.output_path)
    out = next(iter_frames(meta, fps=1.0, start=3.0, max_frames=1))
    source = next(iter_frames(probe(raw), fps=1.0, start=3.0, max_frames=1))
    assert abs(_block_x(out.image) - _block_x(source.image)) < 5.0
