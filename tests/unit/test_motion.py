"""运动强度选段单元测试：纯逻辑，不读视频。"""

from __future__ import annotations

import pytest

from kingclip.motion import (
    HighlightWindow,
    MotionPoint,
    expand_around_anchors,
    merge_windows,
    pick_windows,
    trim_quiet_edges,
)


def curve(scores: list[float], fps: float = 6.0) -> list[MotionPoint]:
    step = 1.0 / fps
    return [MotionPoint(timestamp=round(i * step, 3), score=s) for i, s in enumerate(scores)]


# ---------- pick_windows ----------


def test_empty_input():
    assert pick_windows([]) == []


def test_flat_curve_yields_nothing_useful():
    # 全程一样强 → 没有"高光"可言，阈值切不出区间
    windows = pick_windows(curve([0.5] * 60))
    assert windows == [] or all(w.duration >= 1.5 for w in windows)


def test_picks_high_segment():
    scores = [0.1] * 30 + [0.9] * 20 + [0.1] * 30
    windows = pick_windows(curve(scores), min_duration=1.0)
    assert len(windows) == 1
    assert windows[0].score > 0.5


def test_merges_small_gap():
    # 中间只有 2 帧低谷 → 应合并成一段（一次团战中间会有短暂平静）
    scores = [0.1] * 10 + [0.9] * 12 + [0.2] * 2 + [0.9] * 12 + [0.1] * 10
    windows = pick_windows(curve(scores), max_gap=1.0, min_duration=1.0)
    assert len(windows) == 1


def test_drops_short_blips():
    scores = [0.1] * 30 + [0.95] + [0.1] * 30
    windows = pick_windows(curve(scores), min_duration=1.5)
    assert windows == []


def test_max_total_limits_length():
    scores = [0.9] * 120
    windows = pick_windows(curve(scores), max_total=4.0, min_duration=1.0)
    assert sum(w.duration for w in windows) == pytest.approx(4.0, abs=0.5)


# ---------- expand_around_anchors ----------


def test_expand_requires_points_and_anchors():
    assert expand_around_anchors([], [1.0]) == []
    assert expand_around_anchors(curve([0.5] * 20), []) == []


def test_window_contains_anchor():
    scores = [0.1] * 10 + [0.9] * 30 + [0.1] * 10
    anchor = 25 / 6.0  # 落在高运动段内
    windows = expand_around_anchors(curve(scores), [anchor])
    assert len(windows) == 1
    assert windows[0].start <= anchor <= windows[0].end


def test_window_grows_until_motion_drops():
    # 高段从 1.0s 到 3.0s，锚点在中间
    scores = [0.1] * 6 + [0.9] * 12 + [0.1] * 6
    windows = expand_around_anchors(curve(scores), [1.5], rise_ratio=0.5)
    assert windows[0].duration > 1.0
    assert windows[0].duration < 4.0


def test_respects_pre_and_post_limits():
    scores = [0.9] * 200
    windows = expand_around_anchors(curve(scores), [15.0], pre_max=2.0, post_max=1.0)
    win = windows[0]
    assert win.duration <= 3.0 + 0.4


def test_enforces_min_duration():
    scores = [0.1] * 10 + [0.9] * 2 + [0.1] * 10
    windows = expand_around_anchors(curve(scores), [11 / 6.0], rise_ratio=0.5, min_duration=2.5)
    assert windows[0].duration >= 2.4


def test_close_anchors_are_merged():
    scores = [0.1] * 6 + [0.9] * 24 + [0.1] * 6
    windows = expand_around_anchors(curve(scores), [1.2, 1.6])
    assert len(windows) == 1


def test_anchor_at_start_is_clamped():
    scores = [0.9] * 20
    windows = expand_around_anchors(curve(scores), [0.0])
    assert windows[0].start >= 0.0


# ---------- merge_windows ----------


def test_merge_overlapping():
    a = HighlightWindow(0.0, 3.0, 0.5, 0.8)
    b = HighlightWindow(2.0, 5.0, 0.6, 0.9)
    merged = merge_windows([a, b])
    assert len(merged) == 1
    assert (merged[0].start, merged[0].end) == (0.0, 5.0)


def test_merge_keeps_apart():
    a = HighlightWindow(0.0, 1.0, 0.5, 0.8)
    b = HighlightWindow(5.0, 6.0, 0.6, 0.9)
    assert len(merge_windows([a, b])) == 2


def test_merge_empty():
    assert merge_windows([]) == []


def test_window_duration_and_dict():
    w = HighlightWindow(1.0, 3.5, 0.42, 0.9)
    assert w.duration == 2.5
    assert w.as_dict()["duration"] == 2.5


# ---------- trim_quiet_edges ----------


def _full_window(points: list[MotionPoint]) -> HighlightWindow:
    last = points[-1].timestamp
    period = 1 / 6.0
    return HighlightWindow(0.0, round(last + period, 3), 0.4, 0.9)


def test_trim_cuts_quiet_head_and_tail():
    # 高动作在 2~4s，两端各 2s 是走路/清兵那种低动作
    points = curve([0.1] * 12 + [0.9] * 12 + [0.1] * 12)
    win = _full_window(points)
    trimmed = trim_quiet_edges(
        points, win, [3.0], trim_ratio=0.5, min_duration=1.0, guard=0.1
    )
    assert trimmed.start >= 1.8
    assert trimmed.end <= 4.5
    assert trimmed.start <= 3.0 <= trimmed.end
    assert trimmed.peak == 0.9


def test_trim_never_cuts_the_anchor():
    # 击杀落在后段平静区，guard 之后的低动作也不许把锚点切出去
    points = curve([0.1] * 12 + [0.9] * 6 + [0.1] * 18)
    win = _full_window(points)
    anchor = 5.5
    trimmed = trim_quiet_edges(
        points, win, [anchor], trim_ratio=0.5, min_duration=1.0, guard=0.6
    )
    assert trimmed.start <= anchor <= trimmed.end
    assert trimmed.end >= 5.8


def test_trim_gives_up_when_min_duration_cannot_be_kept():
    # 窗口本身 2.17s，收边只剩 0.17s；扩不回 1.5s 就放弃裁剪
    points = curve([0.1] * 2 + [0.9] * 3 + [0.1] * 8)
    win = _full_window(points)
    trimmed = trim_quiet_edges(
        points, win, [0.5], trim_ratio=0.5, min_duration=1.5, guard=0.1
    )
    assert (trimmed.start, trimmed.end) == (win.start, win.end)


def test_trim_can_be_disabled():
    points = curve([0.1] * 12 + [0.9] * 12 + [0.1] * 12)
    win = _full_window(points)
    assert trim_quiet_edges(points, win, [3.0], trim_ratio=0) is win
    assert trim_quiet_edges(points, win, [3.0], trim_ratio=1.0) is win


def test_trim_without_points_or_anchors_is_safe():
    win = HighlightWindow(0.0, 3.0, 0.5, 0.9)
    assert trim_quiet_edges([], win, [1.0]) is win
    points = curve([0.1, 0.9, 0.9, 0.1, 0.1])
    trimmed = trim_quiet_edges(points, win, [], trim_ratio=0.5, min_duration=1.0)
    assert trimmed.start <= trimmed.end


def test_expand_trims_quiet_edges_by_default():
    # 0.35 的扩展阈值放行 0.35 的「半活跃」帧，收边阈值 0.5 应该把它们裁掉
    points = curve([0.35] * 20 + [0.9] * 24 + [0.35] * 20)
    anchor = 7.0
    trimmed = expand_around_anchors(points, [anchor])[0]
    raw = expand_around_anchors(points, [anchor], trim_ratio=0)[0]
    assert trimmed.duration < raw.duration
    # 高动作段是索引 20~43，即 3.333~7.167s；收边应落在这一段内
    assert trimmed.start >= 3.3
    assert trimmed.end <= 8.0
    assert trimmed.start <= anchor <= trimmed.end
