"""重组逻辑单元测试：不碰 ffmpeg。"""

from __future__ import annotations

from pathlib import Path

import pytest

from kingclip.detect.dedupe import Event
from kingclip.restyle import (
    RestyleError,
    SourceSpan,
    build_spans,
    reference_durations,
    slice_by_durations,
    snap_durations,
)
from kingclip.style import StyleProfile


def ev(t: float) -> Event:
    return Event(
        timestamp=t, event_type="double_kill", label="二连击破",
        tier=2, confidence=0.9, raw_text="", frame_index=int(t),
    )


V = Path("a.mp4")


# ---------- 素材带 ----------


def test_build_spans_expands_events():
    spans = build_spans(V, 100.0, [ev(20.0)], pre=4.0, post=3.0)
    assert len(spans) == 1
    assert (spans[0].start, spans[0].end) == (16.0, 23.0)


def test_build_spans_clamps_at_start_and_end():
    spans = build_spans(V, 50.0, [ev(1.0), ev(49.0)], pre=4.0, post=3.0)
    assert spans[0].start == 0.0
    assert spans[-1].end == 50.0


def test_build_spans_merges_overlapping_windows():
    # 两个事件窗口重叠 → 合并成一段，避免同一画面被切两次
    spans = build_spans(V, 100.0, [ev(20.0), ev(23.0)], pre=4.0, post=3.0)
    assert len(spans) == 1
    assert (spans[0].start, spans[0].end) == (16.0, 26.0)


def test_build_spans_keeps_separate_windows():
    spans = build_spans(V, 100.0, [ev(20.0), ev(60.0)], pre=4.0, post=3.0)
    assert len(spans) == 2


def test_build_spans_drops_too_short():
    spans = build_spans(V, 100.0, [ev(0.1)], pre=0.05, post=0.05, min_span=0.5)
    assert spans == []


def test_build_spans_empty_events():
    assert build_spans(V, 100.0, []) == []


# ---------- 切片 ----------


def test_one_slice_per_target_duration():
    spans = [SourceSpan(V, 0.0, 20.0)]
    durations = [2.0, 3.0, 1.5]
    slices = slice_by_durations(spans, durations)
    assert len(slices) == len(durations)
    assert [s.duration for s in slices] == durations


def test_slices_jump_between_different_regions():
    """相邻镜头必须来自不同位置，否则拼出来是一条无缝画面，观众感受不到节奏。"""
    spans = [SourceSpan(V, 0.0, 20.0)]
    slices = slice_by_durations(spans, [1.0] * 4)
    starts = [s.start for s in slices]
    for prev, cur in zip(starts, starts[1:], strict=False):
        assert abs(cur - (prev + 1.0)) > 0.5, f"切片首尾相连，成了连续画面: {starts}"


def test_slice_uses_multiple_source_spans_when_available():
    spans = [SourceSpan(V, 0.0, 3.0), SourceSpan(V, 10.0, 13.0)]
    slices = slice_by_durations(spans, [2.0, 2.0])
    assert {s.video for s in slices} == {V}
    starts = sorted(s.start for s in slices)
    assert starts[0] < 3.0 <= starts[1]  # 一段各取一个


def test_slice_truncates_when_nothing_long_enough():
    spans = [SourceSpan(V, 0.0, 1.0), SourceSpan(V, 5.0, 6.0)]
    slices = slice_by_durations(spans, [1.5])
    assert len(slices) == 1
    assert slices[0].duration == pytest.approx(1.0)


def test_slice_stops_when_material_exhausted():
    spans = [SourceSpan(V, 0.0, 2.0)]
    slices = slice_by_durations(spans, [1.0, 1.0, 1.0])
    assert sum(s.duration for s in slices) <= 2.01
    assert len(slices) <= 3


def test_slice_respects_max_slices():
    spans = [SourceSpan(V, 0.0, 20.0)]
    slices = slice_by_durations(spans, [1.0] * 5, max_slices=2)
    assert len(slices) == 2


def test_slice_empty_inputs():
    assert slice_by_durations([], [1.0]) == []
    assert slice_by_durations([SourceSpan(V, 0, 5)], []) == []


def test_slice_durations_are_positive():
    spans = [SourceSpan(V, 0.0, 10.0)]
    for piece in slice_by_durations(spans, [0.5, 1.2, 2.3]):
        assert piece.duration > 0


def test_adjacent_slices_are_far_apart_in_source():
    """闭环验证发现的问题：只把长段拆开还不够，拆出的两半首尾相连，按序取仍是连续画面。

    这里断言相邻切片在源素材里的距离足够远，否则成片看起来像一整段。
    """
    spans = [SourceSpan(V, 0.0, 20.0)]
    slices = slice_by_durations(spans, [1.0] * 5)
    starts = [s.start for s in slices]
    for prev, cur in zip(starts, starts[1:], strict=False):
        assert abs(cur - prev) > 1.5, f"相邻切片太近，会拼成连续画面: {starts}"


def test_no_jump_keeps_contiguous_behaviour():
    spans = [SourceSpan(V, 10.0, 20.0)]
    slices = slice_by_durations(spans, [2.0, 3.0], jump=False)
    assert [(s.start, s.duration) for s in slices] == [(10.0, 2.0), (12.0, 3.0)]


# ---------- 参考时长 ----------


def profile(durations: list[float]) -> StyleProfile:
    return StyleProfile(
        source="ref.mp4", duration=sum(durations), fps=30.0,
        cut_points=[], shot_durations=durations, bpm=120.0,
    )


def test_reference_durations_drops_last_shot():
    # 成片最后一个镜头常被截断，照搬会让成片以半截镜头收尾
    assert reference_durations(profile([1.0, 2.0, 3.0])) == [1.0, 2.0]


def test_reference_durations_keeps_tail_when_asked():
    assert reference_durations(profile([1.0, 2.0, 3.0]), skip_tail=False) == [1.0, 2.0, 3.0]


def test_reference_durations_short_profile_kept_intact():
    assert reference_durations(profile([2.0, 2.0])) == [2.0, 2.0]


def test_restyle_error_is_runtime_error():
    assert issubclass(RestyleError, RuntimeError)


# ---------- 卡点吸附 ----------


BEATS = [round(i * 0.5, 3) for i in range(40)]  # 120 BPM


def test_snap_moves_boundaries_onto_beats():
    durations, hits = snap_durations([1.45, 1.55], BEATS)
    assert sum(durations) == pytest.approx(3.0, abs=1e-6)
    assert hits > 0
    assert durations[0] == pytest.approx(1.5, abs=1e-6)  # 1.45 -> 1.5（最近节拍）


def test_snap_aligns_each_boundary_to_beat_grid():
    durations, hits = snap_durations([1.45, 1.05, 1.5], BEATS)
    boundaries = []
    acc = 0.0
    for d in durations:
        acc += d
        boundaries.append(round(acc, 3))
    for b in boundaries:
        assert abs(b * 2 - round(b * 2)) < 1e-6, f"切点 {b} 不在 0.5s 网格上"
    assert hits == 1.0


def test_snap_leaves_far_boundaries_untouched():
    durations, hits = snap_durations([0.23], BEATS)  # 距离最近节拍 230ms
    assert durations == [0.23]
    assert hits == 0.0


def test_snap_respects_min_shot():
    # 吸附后会让镜头短于 min_shot，应放弃这一刀
    durations, _hits = snap_durations([0.55, 0.5], BEATS, min_shot=0.6)
    assert durations[0] == 0.55


def test_snap_without_beats_is_noop():
    assert snap_durations([1.0, 2.0], []) == ([1.0, 2.0], 0.0)
    assert snap_durations([], BEATS) == ([], 0.0)


def test_snap_keeps_total_close_to_original():
    original = [1.45, 1.05, 1.5, 0.95]
    snapped, _ = snap_durations(original, BEATS)
    assert abs(sum(snapped) - sum(original)) <= 0.12 * len(original) + 1e-6


# ---------- 卡点吸附 ----------


BEATS = [round(i * 0.5, 3) for i in range(40)]  # 120 BPM


