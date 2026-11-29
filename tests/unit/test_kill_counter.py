"""个人击杀计数锚点单元测试：纯逻辑，不读视频。"""

from __future__ import annotations

import pytest

from kingclip.kill_counter import (
    KillCounterError,
    KillCounterScan,
    KillMoment,
    KillRect,
    diff_counts,
    load_moments,
    moments_to_events,
    parse_kill_count,
    scan_kill_counter,
)


def test_parse_kill_count():
    assert parse_kill_count("0") == 0
    assert parse_kill_count(" 7 ") == 7
    assert parse_kill_count("12") == 12
    assert parse_kill_count("") is None
    assert parse_kill_count(None) is None
    assert parse_kill_count("X") is None


def test_diff_counts_empty():
    assert diff_counts([]) == []


def test_diff_counts_first_value_only_sets_baseline():
    assert diff_counts([(0.0, 5)]) == []


def test_diff_counts_records_each_increment():
    moments = diff_counts([(0.0, 3), (1.0, 4), (2.0, 5)])
    assert [m.timestamp for m in moments] == [1.0, 2.0]
    assert [m.count for m in moments] == [4, 5]


def test_diff_counts_skips_unreadable_frames():
    moments = diff_counts([(0.0, 3), (0.5, None), (1.0, 4)])
    assert len(moments) == 1
    assert moments[0].timestamp == 1.0


def test_diff_counts_rollback_does_not_double_count():
    readings = [(0.0, 3), (1.0, 4), (2.0, 3), (3.0, 4), (4.0, 5)]
    assert [m.timestamp for m in diff_counts(readings)] == [1.0, 4.0]


def test_diff_counts_spreads_multi_kill():
    moments = diff_counts([(0.0, 2), (1.0, 4)])
    assert [m.timestamp for m in moments] == [0.5, 1.0]
    assert [m.count for m in moments] == [4, 4]


def test_diff_counts_ignores_huge_jump():
    moments = diff_counts([(0.0, 2), (1.0, 9), (2.0, 3)])
    assert [m.timestamp for m in moments] == [2.0]


def test_kill_rect_crop_bounds():
    import numpy as np

    img = np.zeros((100, 200, 3), dtype=np.uint8)
    cropped = KillRect(0.7, 0.1, 0.2, 0.1).crop(img)
    assert cropped.shape[0] == 10
    assert 38 <= cropped.shape[1] <= 40  # 浮点取整边界
    assert cropped.shape[2] == 3


def test_scan_ratio_and_dict():
    scan = KillCounterScan(KillRect(0.1, 0.2, 0.3, 0.4), [KillMoment(1.0, 4)], 10, 9)
    assert scan.read_ratio == 0.9
    data = scan.as_dict()
    assert data["kill_count"] == 1
    assert data["kills"][0]["count"] == 4


def test_moments_to_events():
    events = moments_to_events([KillMoment(12.5, 7)])
    assert len(events) == 1
    assert events[0].event_type == "kill"
    assert events[0].tier == 1
    assert events[0].raw_text == "K7"
    assert events[0].frame_index == 375


def test_load_moments_roundtrip(tmp_path):
    import json

    path = tmp_path / "kills.json"
    path.write_text(json.dumps(
        KillCounterScan(KillRect(0.1, 0.2, 0.3, 0.4),
                        [KillMoment(1.0, 4), KillMoment(2.5, 5)], 10, 9).as_dict()
    ), encoding="utf-8")
    loaded = load_moments(path)
    assert [(m.timestamp, m.count) for m in loaded] == [(1.0, 4), (2.5, 5)]


def test_scan_low_read_ratio_raises(monkeypatch):
    from kingclip import kill_counter as kc

    class _F:
        def __init__(self, ts):
            self.timestamp = ts
            self.image = __import__("numpy").zeros((10, 10, 3), dtype="uint8")

    class _E:
        def warmup(self):
            pass

    monkeypatch.setattr(kc, "RapidOcrEngine", lambda config=None: _E())
    monkeypatch.setattr(kc, "iter_frames", lambda meta, **kw: iter([_F(i / 2) for i in range(10)]))
    monkeypatch.setattr(kc, "read_kill_count", lambda ocr, image, rect: None)
    with pytest.raises(KillCounterError, match="读取率"):
        scan_kill_counter(__import__("kingclip.video.probe", fromlist=["VideoMeta"]).VideoMeta(
            path="x.mp4", width=1920, height=1080, duration_sec=5.0, fps=30.0,
            codec="h264", pix_fmt="yuv420p"))
