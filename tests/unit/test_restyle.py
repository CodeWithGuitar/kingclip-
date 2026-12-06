"""重组逻辑单元测试：不碰 ffmpeg。"""

from __future__ import annotations

from pathlib import Path

import pytest

from kingclip.detect.dedupe import Event
from kingclip.restyle import (
    RestyleError,
    Slice,
    SourceSpan,
    apply_slow_copy,
    beat_alignment,
    build_spans,
    extend_beats,
    reference_durations,
    slice_by_durations,
    slice_by_rhythm,
    snap_durations,
)
from kingclip.style import SlowSegment, StyleProfile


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


def test_build_spans_can_keep_one_window_per_kill_even_when_overlapping():
    spans = build_spans(
        V, 100.0, [ev(20.0), ev(23.0)],
        pre=3.0, post=3.0, merge_overlaps=False,
    )
    assert [(span.start, span.end) for span in spans] == [(17.0, 23.0), (20.0, 26.0)]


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




# ---------- 节拍网格外推 ----------


def _grid(period: float = 0.5, count: int = 20) -> list[float]:
    return [round(i * period, 3) for i in range(count)]


def test_extend_beats_covers_requested_length():
    extended = extend_beats(_grid(0.5, 20), 25.0)
    assert extended[-1] >= 25.0
    assert extended[:20] == _grid(0.5, 20)


def test_extend_beats_keeps_period():
    extended = extend_beats(_grid(0.5, 4), 5.0)
    steps = [round(b - a, 3) for a, b in zip(extended, extended[1:], strict=False)]
    assert all(abs(s - 0.5) < 1e-6 for s in steps)


def test_extend_beats_noop_when_long_enough():
    beats = _grid(0.5, 20)
    assert extend_beats(beats, 5.0) == beats


def test_extend_beats_single_beat_cannot_be_extended():
    assert extend_beats([1.0], 10.0) == [1.0]


def test_extend_beats_empty():
    assert extend_beats([], 10.0) == []


# ---------- 节奏形状迁移 ----------


PATTERN = [2.0, 1.0, 0.5, 1.5, 1.0, 0.75, 1.25]


def test_rhythm_total_follows_material_not_reference():
    """核心承诺：素材 3 段 × 3s，成片就该 3 段那么长，而不是被削成参考的 8s。"""
    spans = [SourceSpan(V, i * 10.0, i * 10.0 + 3.0) for i in range(3)]
    slices = slice_by_rhythm(spans, PATTERN)
    total = sum(s.duration for s in slices)
    assert total > sum(PATTERN) * 0.8, f"成片 {total:.2f}s 被削成了参考长度"
    assert total <= 9.0 + 1e-6


def test_rhythm_reference_length_does_not_cap_output():
    short_ref = [0.5, 0.5]  # 参考只有 1 秒
    spans = [SourceSpan(V, 0.0, 6.0)]
    slices = slice_by_rhythm(spans, short_ref)
    assert sum(s.duration for s in slices) > 1.5


def test_rhythm_slices_never_overlap():
    spans = [SourceSpan(V, 0.0, 9.0)]
    slices = slice_by_rhythm(spans, PATTERN)
    ordered = sorted(slices, key=lambda s: s.start)
    for prev, cur in zip(ordered, ordered[1:], strict=False):
        assert cur.start >= prev.end - 1e-6, f"切片重叠: {prev} / {cur}"


def test_rhythm_leaves_gap_between_shots_of_same_window():
    """同窗口内多刀必须留空隙，否则拼出来是连续画面，观众看不到切。"""
    spans = [SourceSpan(V, 0.0, 9.0)]
    slices = slice_by_rhythm(spans, PATTERN)
    assert len(slices) >= 2
    ordered = sorted(slices, key=lambda s: s.start)
    gaps = [round(b.start - a.end, 3) for a, b in zip(ordered, ordered[1:], strict=False)]
    assert max(gaps) >= 0.2, f"没有跳切间隙: {gaps}"


def test_rhythm_short_window_kept_whole():
    """切不动的短窗口整段保留，保住动作完整。"""
    spans = [SourceSpan(V, 5.0, 7.0)]
    slices = slice_by_rhythm(spans, PATTERN)
    assert len(slices) == 1
    assert slices[0].duration == pytest.approx(2.0)


def test_rhythm_respects_max_total():
    spans = [SourceSpan(V, 0.0, 20.0)]
    slices = slice_by_rhythm(spans, PATTERN, max_total=6.0)
    assert sum(s.duration for s in slices) <= 6.0 + 1e-6


def test_rhythm_min_shot_respected():
    spans = [SourceSpan(V, 0.0, 8.0)]
    for piece in slice_by_rhythm(spans, [0.3, 0.3, 2.0], min_shot=0.45):
        assert piece.duration >= 0.45 - 1e-6


def test_rhythm_empty_inputs():
    assert slice_by_rhythm([], PATTERN) == []
    assert slice_by_rhythm([SourceSpan(V, 0, 5)], []) == []


def test_rhythm_pattern_all_too_short():
    assert slice_by_rhythm([SourceSpan(V, 0, 5)], [0.1, 0.2]) == []


# ---------- 卡点 ----------


def test_rhythm_boundaries_land_on_beats():
    beats = _grid(0.5, 60)
    spans = [SourceSpan(V, 0.0, 3.0), SourceSpan(V, 10.0, 13.0), SourceSpan(V, 20.0, 23.0)]
    slices = slice_by_rhythm(spans, PATTERN, beats=beats)
    assert beat_alignment(slices, beats) >= 0.8


def test_rhythm_beats_extended_beyond_reference_length():
    """成片比参考长时也要能踩拍，否则后半段全在拍外。"""
    beats = _grid(0.5, 16)  # 只有 8 秒
    spans = [SourceSpan(V, 0.0, 20.0)]
    slices = slice_by_rhythm(spans, PATTERN, beats=beats)
    assert sum(s.duration for s in slices) > 8.0
    extended = extend_beats(beats, sum(s.duration for s in slices))
    assert beat_alignment(slices, extended) >= 0.8


def test_snap_shifts_start_when_nearest_beat_overshoots_window():
    """回归用例：窗口末尾够不到最近的拍时，前移起点而不是放弃吸附。

    诊断数据：收边前 19 刀里 3 次因 `snapped > remaining` 被拒，
    收边后涨到 6 次，踩拍 84%→79%。这正是缺陷 #14 的回归。
    """
    beats = _grid(0.5, 30)
    span = SourceSpan(V, 0.0, 4.0)
    slices = slice_by_rhythm([span], [1.875, 1.875], beats=beats)
    assert beat_alignment(slices, beats) == 1.0
    # 前移可以缩小跳切间隙，但绝不能压到上一刀的画面
    assert slices[1].start >= slices[0].end - 1e-6


def test_snap_allows_small_tail_overflow_on_first_slice():
    """第一刀无法前移起点时，允许尾部少量超出窗口，把切点踩到拍上。

    真实素材里 4 个漏踩切点离拍只有 0.08~0.15s，全卡在这个分支。
    """
    beats = [round(0.124 + i * 0.5, 3) for i in range(30)]
    slices = slice_by_rhythm([SourceSpan(V, 0.0, 2.5)], [4.0], beats=beats)
    assert len(slices) == 1
    assert slices[0].duration == 2.624
    assert beat_alignment(slices, beats) == 1.0


def test_snap_never_overlaps_previous_slice():
    """前移有硬边界：宁可放弃一次吸附，也不能让两刀在源素材上重叠。"""
    beats = _grid(0.37, 80)
    spans = [SourceSpan(V, 0.0, 9.17), SourceSpan(V, 20.0, 27.0)]
    slices = slice_by_rhythm(spans, PATTERN, beats=beats)
    assert len(slices) > 1
    for prev, nxt in zip(slices, slices[1:], strict=False):
        assert nxt.start >= prev.end - 1e-6


def test_rhythm_without_beats_still_slices():
    slices = slice_by_rhythm([SourceSpan(V, 0.0, 5.0)], PATTERN)
    assert slices


def test_beat_alignment_zero_without_beats():
    slices = slice_by_rhythm([SourceSpan(V, 0.0, 5.0)], PATTERN)
    assert beat_alignment(slices, []) == 0.0


# ---------- 慢动作复制 ----------


def test_apply_slow_copy_marks_matching_shot_only():
    profile = StyleProfile(
        source="ref.mp4",
        duration=9.0,
        fps=30.0,
        cut_points=[3.0, 6.0],
        shot_durations=[3.0, 3.0, 3.0],
        slow_segments=[SlowSegment(3.0, 6.0, 2.0)],
    )
    slices = [
        Slice(V, 0.0, 1.0, ref_shot_index=0),
        Slice(V, 2.0, 1.0, ref_shot_index=1),
        Slice(V, 4.0, 1.0, ref_shot_index=2),
    ]
    out = apply_slow_copy(slices, profile)
    assert [s.speed for s in out] == [1.0, 2.0, 1.0]
    assert [s.duration for s in out] == [1.0, 1.0, 1.0]  # 时长不变


def test_apply_slow_copy_noop_without_profile_segments():
    profile = StyleProfile(source="ref.mp4", duration=9.0, fps=30.0)
    slices = [Slice(V, 0.0, 1.0, ref_shot_index=0)]
    assert apply_slow_copy(slices, profile) == slices


def test_apply_slow_copy_handles_partial_overlap():
    profile = StyleProfile(
        source="ref.mp4",
        duration=9.0,
        fps=30.0,
        cut_points=[3.0, 6.0],
        shot_durations=[3.0, 3.0, 3.0],
        slow_segments=[SlowSegment(2.5, 3.5, 1.8)],  # 只压到两个镜头边界
    )
    out = apply_slow_copy(
        [Slice(V, 0.0, 1.0, ref_shot_index=0), Slice(V, 2.0, 1.0, ref_shot_index=1)],
        profile,
    )
    assert [s.speed for s in out] == [1.8, 1.8]
