"""风格分析单元测试：序列化、节拍对齐、降级行为。"""

from __future__ import annotations

import json

import pytest

from kingclip.style import (
    SlowSegment,
    StyleProfile,
    _beat_alignment,
    beat_grid,
    detect_slow_motion,
    summarize,
)


def make(**kwargs) -> StyleProfile:
    data = {
        "source": "ref.mp4",
        "duration": 10.0,
        "fps": 30.0,
        "cut_points": [2.0, 3.5, 5.0],
        "shot_durations": [2.0, 1.5, 1.5, 5.0],
        "bpm": 120.0,
        "beat_times": [round(i * 0.5, 3) for i in range(21)],
        "beat_aligned_ratio": 0.67,
    }
    data.update(kwargs)
    return StyleProfile(**data)


# ---------- 摘要与统计 ----------


def test_counts_and_average():
    p = make()
    assert p.shot_count == 4
    assert p.avg_shot == pytest.approx(2.5)


def test_summarize_mentions_key_numbers():
    text = summarize(make())
    assert "镜头数 4" in text
    assert "120" in text
    assert "快节奏" in text or "中慢节奏" in text


def test_summarize_handles_no_cuts():
    assert "没有检测到" in summarize(make(shot_durations=[], cut_points=[]))


# ---------- 序列化 ----------


def test_roundtrip_json(tmp_path):
    p = make()
    path = p.to_json(tmp_path / "s.json")
    loaded = StyleProfile.from_json(path)
    assert loaded.shot_durations == p.shot_durations
    assert loaded.bpm == p.bpm
    assert loaded.duration == p.duration


def test_beat_times_survive_roundtrip(tmp_path):
    """回归：曾只存 beat_count 而不存节拍点，导致卡点功能永远拿不到网格。"""
    p = make()
    loaded = StyleProfile.from_json(p.to_json(tmp_path / "rt.json"))
    assert len(loaded.beat_times) == len(p.beat_times) == 21
    assert loaded.beat_times[1] == pytest.approx(0.5)


def test_json_is_human_readable(tmp_path):
    path = make().to_json(tmp_path / "s.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["shot_count"] == 4
    assert raw["beat_count"] == 21
    assert isinstance(raw["cut_points"], list)


def test_missing_fields_default_safely(tmp_path):
    path = tmp_path / "min.json"
    path.write_text('{"source": "x.mp4"}', encoding="utf-8")
    p = StyleProfile.from_json(path)
    assert p.shot_durations == []
    assert p.bpm == 0.0


# ---------- 节拍对齐 ----------


def test_alignment_counts_hits():
    cuts = [0.5, 1.0, 2.02]
    beats = [0.0, 0.5, 1.0, 1.5, 2.0]
    assert _beat_alignment(cuts, beats) == 1.0


def test_alignment_penalises_offbeat_cuts():
    cuts = [0.25, 0.75]
    beats = [0.0, 0.5, 1.0]
    assert _beat_alignment(cuts, beats) == 0.0


def test_alignment_without_beats_is_zero():
    assert _beat_alignment([1.0], []) == 0.0
    assert _beat_alignment([], [1.0]) == 0.0


# ---------- 节拍网格降级 ----------


def test_beat_grid_uses_beats_when_available():
    p = make()
    assert len(beat_grid(p)) == 21


def test_beat_grid_falls_back_to_median_shot():
    p = make(beat_times=[], bpm=0.0, shot_durations=[1.0, 1.0, 1.0, 1.0])
    grid = beat_grid(p)
    assert len(grid) > 1
    assert grid[1] - grid[0] == pytest.approx(1.0)


def test_beat_grid_empty_profile():
    p = make(beat_times=[], shot_durations=[])
    assert beat_grid(p) == []


# ---------- 慢动作检测 ----------


def _diffs(normal: list[float], slow: list[float]) -> list[tuple[float, float]]:
    values = normal + slow + normal
    return [(round(i / 12.0, 3), v) for i, v in enumerate(values)]


def test_detect_slow_motion_finds_repeated_segment():
    # 2~5s 每两帧重复一次 → 重复率 50%，倍率应估成 2.0
    diffs = _diffs([12.0] * 24, [0.0, 12.0] * 18, )
    segs = detect_slow_motion(diffs)
    assert len(segs) == 1
    assert segs[0].start < 3.0
    assert segs[0].end > 4.0
    assert segs[0].factor == pytest.approx(2.0)


def test_detect_slow_motion_ignores_normal_motion():
    assert detect_slow_motion(_diffs([15.0] * 24, [12.0] * 36)) == []


def test_detect_slow_motion_drops_too_short_segment():
    diffs = _diffs([12.0] * 24, [0.0, 12.0] * 3)
    assert detect_slow_motion(diffs, min_duration=1.2) == []


def test_detect_slow_motion_empty_input():
    assert detect_slow_motion([]) == []


def test_style_profile_slow_segments_roundtrip(tmp_path):
    p = make(slow_segments=[SlowSegment(2.0, 5.0, 2.0)])
    path = tmp_path / "style.json"
    p.to_json(path)
    loaded = StyleProfile.from_json(path)
    assert len(loaded.slow_segments) == 1
    assert loaded.slow_segments[0].factor == pytest.approx(2.0)
    assert loaded.as_dict()["slow_segments"][0]["start"] == 2.0
