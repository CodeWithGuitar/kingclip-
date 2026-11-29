"""片段规划单元测试：纯逻辑，不调用 ffmpeg。"""

from __future__ import annotations

import pytest

from kingclip.clip import ClipError, plan_clips
from kingclip.config import ClipConfig
from kingclip.detect.dedupe import Event


def ev(ts: float, etype: str = "double_kill") -> Event:
    return Event(
        timestamp=ts,
        event_type=etype,
        label=etype,
        tier=2,
        confidence=0.9,
        raw_text=etype,
        frame_index=int(ts * 2),
    )


CFG = ClipConfig(default_pre=12.0, default_post=8.0, merge_overlap=True, min_segment_sec=1.0)


def test_expands_event_into_window():
    plans = plan_clips([ev(30.0)], CFG, video_duration=100.0)
    assert len(plans) == 1
    assert plans[0].start == pytest.approx(18.0)
    assert plans[0].end == pytest.approx(38.0)
    assert plans[0].duration == pytest.approx(20.0)


def test_clamps_at_video_start():
    plans = plan_clips([ev(3.0)], CFG, video_duration=100.0)
    assert plans[0].start == 0.0
    assert plans[0].end == pytest.approx(11.0)


def test_clamps_at_video_end():
    plans = plan_clips([ev(98.0)], CFG, video_duration=100.0)
    assert plans[0].end == pytest.approx(100.0)
    assert plans[0].start == pytest.approx(86.0)


def test_per_event_override():
    cfg = ClipConfig(
        default_pre=12.0, default_post=8.0,
        per_event_pre={"first_blood": 3.0}, per_event_post={"first_blood": 2.0},
    )
    plans = plan_clips([ev(20.0, "first_blood")], cfg, 100.0)
    assert plans[0].start == pytest.approx(17.0)
    assert plans[0].end == pytest.approx(22.0)


def test_merges_overlapping_windows():
    # 20s 事件窗口 8-28，25s 事件窗口 13-33 → 合并为 8-33
    plans = plan_clips([ev(20.0), ev(25.0)], CFG, 100.0)
    assert len(plans) == 1
    assert plans[0].start == pytest.approx(8.0)
    assert plans[0].end == pytest.approx(33.0)


def test_merge_records_source_types():
    plans = plan_clips([ev(20.0, "double_kill"), ev(25.0, "team_wipe")], CFG, 100.0)
    assert set(plans[0].merged_types) == {"double_kill", "team_wipe"}
    assert "+" in plans[0].event_type


def test_merge_keeps_earliest_event_time():
    plans = plan_clips([ev(20.0), ev(25.0)], CFG, 100.0)
    assert plans[0].event_time == pytest.approx(20.0)


def test_separate_windows_stay_separate():
    # 相距 60s，窗口不重叠
    plans = plan_clips([ev(20.0), ev(80.0)], CFG, 200.0)
    assert len(plans) == 2


def test_merge_can_be_disabled():
    cfg = ClipConfig(merge_overlap=False)
    plans = plan_clips([ev(20.0), ev(25.0)], cfg, 100.0)
    assert len(plans) == 2


def test_short_segment_is_dropped():
    # 视频只有 1.2s，事件在 0.1s → 窗口 0~1.2，但 min_segment=1.0 应保留
    cfg = ClipConfig(default_pre=0.0, default_post=0.05, min_segment_sec=1.0)
    assert plan_clips([ev(0.1)], cfg, 100.0) == []


def test_max_total_limits_output():
    cfg = ClipConfig(default_pre=12.0, default_post=8.0, merge_overlap=False, max_total_sec=25.0)
    plans = plan_clips([ev(20.0), ev(60.0), ev(100.0)], cfg, 200.0)
    assert len(plans) == 1  # 第一段 20s，第二段会超 25s 上限


def test_empty_events_returns_empty():
    assert plan_clips([], CFG, 100.0) == []


def test_invalid_duration_rejected():
    with pytest.raises(ClipError, match="时长无效"):
        plan_clips([ev(1.0)], CFG, 0.0)


def test_plans_are_sorted_by_start():
    plans = plan_clips(
        [ev(80.0), ev(20.0)],
        ClipConfig(default_pre=2.0, default_post=2.0, merge_overlap=False),
        200.0,
    )
    assert [p.start for p in plans] == sorted(p.start for p in plans)
