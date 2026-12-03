"""比分锚点单元测试：纯逻辑 + 用假帧验证扫描分支，不读真实视频、不加载 OCR 模型。"""

from __future__ import annotations

import json

import numpy as np
import pytest

from kingclip import scoreboard as sb
from kingclip.detect.dedupe import Event
from kingclip.scoreboard import (
    ScoreboardError,
    ScoreRect,
    ScoreScan,
    diff_scores,
    load_marks,
    marks_to_events,
    merge_anchors,
    parse_score,
    scan_scoreboard,
    should_use_score_anchor,
)
from kingclip.video.probe import VideoMeta


def meta(duration: float = 700.0) -> VideoMeta:
    return VideoMeta(
        path="fake.mp4",
        width=1920,
        height=1080,
        duration_sec=duration,
        fps=30.0,
        codec="h264",
        pix_fmt="yuv420p",
    )


def event(t: float, label: str = "二连击破", tier: int = 2) -> Event:
    return Event(
        timestamp=t,
        event_type="double_kill",
        label=label,
        tier=tier,
        confidence=0.99,
        raw_text=label,
        frame_index=int(t * 30),
    )


def mark(t: float, score: tuple[int, int] = (4, 0)) -> sb.KillMark:
    return sb.KillMark(t, "left", score)


# ---------- parse_score ----------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("3vs0", (3, 0)),
        ("3 vs 0", (3, 0)),
        ("3VS 0", (3, 0)),
        ("3VS0", (3, 0)),
        ("12vs10", (12, 10)),
        ("比分 7 vs 3 结束", (7, 3)),
        ("5 vs O", (5, 0)),  # 真实素材 292.5s：OCR 把 0 读成大写 O
        ("1O vs 2", (10, 2)),
        ("3 vs S", (3, 5)),
        ("3vsl", (3, 1)),
        ("3vs0100", None),  # 比分后面粘了金币数字，整条拒绝而不是吃进去
        ("", None),
        (None, None),
        ("没有比分", None),
        ("100vs", None),
    ],
)
def test_parse_score(text, expected):
    assert parse_score(text) == expected


def test_parse_score_two_digits_not_three():
    # 第二个数字最多两位，三位连写不该被当成合法比分
    assert parse_score("3vs100") is None


# ---------- ScoreRect ----------


def test_score_rect_crop_normalized():
    img = np.zeros((100, 200, 3), dtype=np.uint8)
    img[30:40, 100:110] = 255
    rect = ScoreRect(0.5, 0.3, 0.05, 0.1)
    crop = rect.crop(img)
    assert crop.shape == (10, 10, 3)
    assert float(crop.mean()) == 255.0


def test_score_rect_crop_clamps_to_bounds():
    img = np.zeros((100, 200, 3), dtype=np.uint8)
    crop = ScoreRect(0.9, 0.9, 0.5, 0.5).crop(img)
    assert crop.shape == (10, 20, 3)


def test_score_rect_as_dict_rounded():
    d = ScoreRect(0.123456, 0.2, 0.3, 0.4).as_dict()
    assert d == {"x": 0.1235, "y": 0.2, "w": 0.3, "h": 0.4}


# ---------- diff_scores：核心状态机 ----------


def test_diff_empty():
    assert diff_scores([]) == []


def test_diff_first_read_only_sets_baseline():
    assert diff_scores([(0.0, (3, 0))]) == []


def test_diff_monotonic_growth():
    marks = diff_scores([(0.0, (3, 0)), (1.0, (4, 0)), (2.0, (5, 0))])
    assert len(marks) == 2
    assert [m.timestamp for m in marks] == [1.0, 2.0]
    assert [m.score for m in marks] == [(4, 0), (5, 0)]
    assert all(m.side == "left" for m in marks)


def test_diff_none_is_skipped_without_moving_baseline():
    marks = diff_scores([(0.0, (3, 0)), (0.5, None), (1.0, (4, 0))])
    assert len(marks) == 1
    assert marks[0].timestamp == 1.0


def test_diff_teamfight_delta_two_preserves_uncertainty_interval():
    marks = diff_scores([(0.0, (3, 0)), (1.0, (3, 2))])
    assert len(marks) == 1
    assert marks[0].timestamp == 0.5
    assert marks[0].change_count == 2
    assert marks[0].uncertain_start == 0.0
    assert marks[0].uncertain_end == 1.0
    assert marks[0].needs_review is True
    assert marks[0].side == "right"


def test_diff_both_sides_delta_two():
    marks = diff_scores([(0.0, (3, 0)), (1.0, (4, 1))])
    assert len(marks) == 1
    assert marks[0].side == "both"
    assert marks[0].change_count == 2
    assert marks[0].needs_review is True


def test_diff_single_score_increment_has_exact_observed_boundary():
    mark = diff_scores([(0.0, (3, 0)), (1.0, (4, 0))])[0]
    assert mark.timestamp == 1.0
    assert mark.change_count == 1
    assert mark.uncertain_start is None
    assert mark.uncertain_end is None
    assert mark.needs_review is False


def test_diff_no_change_records_nothing():
    readings = [(float(i), (3, 0)) for i in range(5)]
    assert diff_scores(readings) == []


def test_diff_rollback_does_not_double_count():
    """比分回退后再涨回来，同一颗人头只能记一次。"""
    readings = [
        (0.0, (3, 0)),
        (1.0, (4, 0)),  # 记一次
        (2.0, (3, 0)),  # 回放拖动/误读，回退
        (3.0, (4, 0)),  # 涨回历史峰值，不该再记
        (4.0, (5, 0)),  # 真正的新人头
    ]
    marks = diff_scores(readings)
    assert [m.timestamp for m in marks] == [1.0, 4.0]


def test_diff_huge_jump_is_ignored_without_poisoning_peak():
    readings = [
        (0.0, (3, 0)),
        (1.0, (9, 0)),  # 跳 6，判误读
        (2.0, (4, 0)),  # 正常读数，仍应记一次
    ]
    marks = diff_scores(readings)
    assert len(marks) == 1
    assert marks[0].timestamp == 2.0


def test_diff_accepts_generator_keeps_streaming():
    readings = ((float(i), (3, 0) if i == 0 else (4, 0)) for i in range(3))
    assert len(diff_scores(readings)) == 1


# ---------- scan_scoreboard：假帧验证统计与异常分支 ----------


class _FakeFrame:
    def __init__(self, timestamp: float) -> None:
        self.timestamp = timestamp
        self.image = np.zeros((8, 8, 3), dtype=np.uint8)


class _FakeEngine:
    def warmup(self) -> None:
        pass


def _patch_scan(monkeypatch, scores: list[tuple[int, int] | None], fps: float = 2.0):
    monkeypatch.setattr(sb, "RapidOcrEngine", lambda config=None: _FakeEngine())
    monkeypatch.setattr(
        sb, "locate_score_rect",
        lambda m, *, engine=None: ScoreRect(*sb.DEFAULT_SCORE_RECT),
    )

    def fake_iter(m, *, fps=fps, max_frames=0, **kwargs):
        n = len(scores) if not max_frames else min(len(scores), max_frames)
        return iter([_FakeFrame(i / fps) for i in range(n)])

    monkeypatch.setattr(sb, "iter_frames", fake_iter)
    queue = iter(scores)
    monkeypatch.setattr(sb, "read_score", lambda ocr, image, rect: next(queue, None))


def test_scan_counts_frames_reads_and_marks(monkeypatch):
    _patch_scan(monkeypatch, [(3, 0), (4, 0), None, (5, 0)])
    scan = scan_scoreboard(meta())
    assert scan.frames == 4
    assert scan.reads == 3
    assert scan.read_ratio == 0.75
    assert len(scan.marks) == 2


def test_scan_low_read_ratio_raises(monkeypatch):
    _patch_scan(monkeypatch, [(3, 0), None, None, (4, 0), None])
    with pytest.raises(ScoreboardError, match="比分读取率"):
        scan_scoreboard(meta())


def test_scan_no_score_change_raises(monkeypatch):
    _patch_scan(monkeypatch, [(3, 0), (3, 0), (3, 0), (3, 0)])
    with pytest.raises(ScoreboardError, match="没有变化"):
        scan_scoreboard(meta())


def test_scan_max_frames_limits_work(monkeypatch):
    _patch_scan(monkeypatch, [(3, 0), (4, 0), (5, 0)])
    scan = scan_scoreboard(meta(), max_frames=2)
    assert scan.frames == 2
    assert len(scan.marks) == 1


# ---------- ScoreScan ----------


def test_score_scan_ratio_and_dict():
    scan = ScoreScan(ScoreRect(0.1, 0.2, 0.3, 0.4), [mark(1.0)], frames=10, reads=8)
    assert scan.read_ratio == 0.8
    d = scan.as_dict()
    assert d["frames"] == 10 and d["reads"] == 8
    assert d["kill_count"] == 1
    assert d["kills"][0]["score"] == [4, 0]


def test_score_scan_dict_counts_score_increments_not_time_intervals():
    scan = ScoreScan(
        ScoreRect(0.1, 0.2, 0.3, 0.4),
        [sb.KillMark(2.0, "right", (4, 2), 2, 1.0, 3.0, True)],
        frames=10,
        reads=8,
    )
    data = scan.as_dict()
    assert data["kill_count"] == 2
    assert len(data["kills"]) == 1
    assert data["kills"][0]["needs_review"] is True


def test_score_scan_zero_frames_is_safe():
    assert ScoreScan(ScoreRect(0, 0, 1, 1), [], 0, 0).read_ratio == 0.0


# ---------- marks_to_events / merge_anchors ----------


def test_marks_to_events_keeps_tier_low():
    events = marks_to_events([mark(12.5, (5, 0)), mark(40.0, (5, 1))])
    assert len(events) == 2
    assert all(e.tier == 1 for e in events)
    assert all(e.event_type == "kill" and e.label == "击杀" for e in events)
    assert events[0].raw_text == "5vs0"
    assert events[0].frame_index == 375
    assert events[0].confidence == 0.9


def test_marks_to_events_tier_override():
    assert marks_to_events([mark(1.0)], tier=3)[0].tier == 3


def test_marks_to_events_preserves_uncertain_interval():
    event = marks_to_events(
        [sb.KillMark(2.0, "right", (4, 2), 2, 1.0, 2.5, True)]
    )[0]
    assert event.anchor_source == "score"
    assert event.change_count == 2
    assert event.uncertain_start == 1.0
    assert event.uncertain_end == 2.5
    assert event.needs_review is True


def test_merge_anchors_drops_duplicate_keeps_broadcast():
    merged = merge_anchors(
        [event(10.0)],
        [mark(10.5), mark(40.0, (4, 1))],
    )
    assert len(merged) == 2
    assert merged[0].label == "二连击破" and merged[0].tier == 2
    assert merged[1].label == "击杀" and merged[1].tier == 1


def test_merge_anchors_sorts_by_time():
    merged = merge_anchors([event(30.0)], [mark(5.0), mark(60.0)])
    assert [e.timestamp for e in merged] == [5.0, 30.0, 60.0]


def test_merge_anchors_tolerance_is_inclusive():
    merged = merge_anchors([event(10.0)], [mark(12.0)], tolerance=2.0)
    assert len(merged) == 1
    assert merged[0].label == "二连击破"


def test_merge_anchors_empty_broadcast():
    merged = merge_anchors([], [mark(1.0), mark(2.0)])
    assert len(merged) == 2
    assert all(e.label == "击杀" for e in merged)


# ---------- should_use_score_anchor ----------


def test_auto_needs_score_on_long_video_without_broadcast():
    assert should_use_score_anchor(meta(700.0), []) is True
    assert should_use_score_anchor(meta(700.0), [event(1.0), event(2.0)]) is True


def test_auto_keeps_broadcast_when_events_are_plentiful():
    events = [event(1.0), event(2.0), event(3.0)]
    assert should_use_score_anchor(meta(700.0), events) is False


def test_auto_does_not_scan_short_clips():
    assert should_use_score_anchor(meta(20.0), []) is False


def test_auto_threshold_is_configurable():
    assert should_use_score_anchor(meta(700.0), [], min_duration=1000.0) is False
    assert should_use_score_anchor(meta(700.0), [event(1.0)], min_events=2) is True
    assert should_use_score_anchor(
        meta(700.0), [event(1.0), event(2.0)], min_events=2
    ) is False


# ---------- load_marks 往返 ----------


def test_load_marks_roundtrip(tmp_path):
    scan = ScoreScan(ScoreRect(0.1, 0.2, 0.3, 0.4), [mark(1.0), mark(2.5, (4, 1))], 10, 9)
    path = tmp_path / "score.json"
    path.write_text(json.dumps(scan.as_dict(), ensure_ascii=False), encoding="utf-8")
    loaded = load_marks(path)
    assert [m.timestamp for m in loaded] == [1.0, 2.5]
    assert [m.score for m in loaded] == [(4, 0), (4, 1)]
    assert [m.side for m in loaded] == ["left", "left"]


def test_load_marks_missing_key_returns_empty(tmp_path):
    path = tmp_path / "empty.json"
    path.write_text("{}", encoding="utf-8")
    assert load_marks(path) == []
