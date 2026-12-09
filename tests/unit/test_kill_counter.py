"""个人击杀计数锚点单元测试：纯逻辑，不读视频。"""

from __future__ import annotations

import pytest

from kingclip.kill_counter import (
    DEFAULT_KILL_RECT,
    KillCounterError,
    KillCounterScan,
    KillMoment,
    KillRect,
    default_kill_rect,
    diff_counts,
    load_moments,
    moments_to_events,
    parse_kill_count,
    scan_kill_counter,
)


def test_parse_kill_count():
    assert parse_kill_count("0") == 0
    assert parse_kill_count("O") == 0
    assert parse_kill_count("o") == 0
    assert parse_kill_count("1O") == 10
    assert parse_kill_count(" 7 ") == 7
    assert parse_kill_count("12") == 12
    assert parse_kill_count("") is None
    assert parse_kill_count(None) is None
    assert parse_kill_count("X") is None
    assert parse_kill_count("K4") is None
    assert parse_kill_count("4K") is None


def test_default_kill_rect_targets_the_personal_counter_digit():
    rect = KillRect(*DEFAULT_KILL_RECT)
    assert (
        int(1920 * rect.x),
        int(1080 * rect.y),
        int(1920 * (rect.x + rect.w)),
        int(1080 * (rect.y + rect.h)),
    ) == (1448, 128, 1486, 170)


def test_default_kill_rect_preserves_16x9_720p_coordinates():
    rect = default_kill_rect(1280, 720)
    assert rect.pixel_bounds(1280, 720) == (965, 85, 25, 28)


def test_default_kill_rect_uses_centered_16x9_safe_area_on_2436x1080():
    rect = default_kill_rect(2436, 1080)
    assert rect.pixel_bounds(2436, 1080) == (1706, 128, 38, 42)


def test_default_kill_rect_adapts_to_common_20x9_and_21x9_captures():
    rect_20x9 = default_kill_rect(2400, 1080)
    rect_21x9 = default_kill_rect(2520, 1080)
    assert rect_20x9.pixel_bounds(2400, 1080) == (1688, 128, 38, 42)
    assert rect_21x9.pixel_bounds(2520, 1080) == (1748, 128, 38, 42)


def test_default_kill_rect_scales_with_height_on_1440p_capture():
    rect = default_kill_rect(2560, 1440)
    assert rect.pixel_bounds(2560, 1440) == (1931, 171, 51, 56)


def test_default_kill_rect_rejects_portrait_video_instead_of_guessing():
    with pytest.raises(KillCounterError, match="需要横屏"):
        default_kill_rect(1080, 1920)


def test_diff_counts_empty():
    assert diff_counts([]) == []


def test_diff_counts_first_value_only_sets_baseline():
    assert diff_counts([(0.0, 5)]) == []


def test_diff_counts_records_each_increment():
    moments = diff_counts([(0.0, 3), (0.5, 4), (0.75, 4), (1.0, 5), (1.25, 5)])
    assert [m.timestamp for m in moments] == [0.5, 1.0]
    assert [m.count for m in moments] == [4, 5]


def test_diff_counts_skips_unreadable_frames():
    moments = diff_counts([(0.0, 3), (0.5, None), (1.0, 4), (1.25, 4)])
    assert len(moments) == 1
    assert moments[0].timestamp == 1.0


def test_diff_counts_rollback_does_not_double_count():
    readings = [(0.0, 3), (1.0, 4), (1.25, 4), (2.0, 3), (3.0, 4), (3.25, 4), (4.0, 5), (4.25, 5)]
    assert [m.timestamp for m in diff_counts(readings)] == [1.0, 4.0]


def test_diff_counts_preserves_multi_kill_uncertainty_interval():
    moments = diff_counts([(0.0, 2), (0.25, 4), (0.5, 4)])
    assert len(moments) == 1
    assert moments[0].timestamp == 0.12
    assert moments[0].count == 4
    assert moments[0].change_count == 2
    assert moments[0].uncertain_start == 0.0
    assert moments[0].uncertain_end == 0.25
    assert moments[0].needs_review is True


def test_diff_counts_single_increment_has_no_uncertainty_interval():
    moment = diff_counts([(1.0, 3), (2.0, 4), (2.25, 4)])[0]
    assert moment.timestamp == 2.0
    assert moment.change_count == 1
    assert moment.uncertain_start is None
    assert moment.uncertain_end is None
    assert moment.needs_review is False


def test_diff_counts_ignores_huge_jump():
    moments = diff_counts([(0.0, 2), (1.0, 9), (2.0, 3), (2.25, 3)])
    assert [m.timestamp for m in moments] == [2.0]


def test_diff_counts_keeps_five_kill_jump_as_uncertain_event():
    moments = diff_counts([(0.0, 2), (0.25, 7), (0.5, 7)])
    assert len(moments) == 1
    assert moments[0].count == 7
    assert moments[0].change_count == 5
    assert moments[0].needs_review is True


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


def test_scan_dict_counts_counter_increments_not_time_intervals():
    scan = KillCounterScan(
        KillRect(0.1, 0.2, 0.3, 0.4),
        [KillMoment(2.0, 5, change_count=2, uncertain_start=1.0,
                    uncertain_end=3.0, needs_review=True)],
        10,
        9,
    )
    data = scan.as_dict()
    assert data["kill_count"] == 2
    assert len(data["kills"]) == 1
    assert data["kills"][0]["needs_review"] is True


def test_moments_to_events():
    events = moments_to_events([KillMoment(12.5, 7)])
    assert len(events) == 1
    assert events[0].event_type == "kill"
    assert events[0].tier == 1
    assert events[0].raw_text == "K7"
    assert events[0].frame_index == 375
    assert events[0].anchor_source == "kills"


def test_moments_to_events_marks_multi_jump_uncertain():
    event = moments_to_events(
        [KillMoment(2.0, 5, change_count=2, uncertain_start=1.5,
                    uncertain_end=2.5, needs_review=True)]
    )[0]
    assert event.change_count == 2
    assert event.uncertain_start == 1.5
    assert event.uncertain_end == 2.5
    assert event.needs_review is True
    assert event.anchor_source == "kills"


def test_load_moments_roundtrip(tmp_path):
    import json

    path = tmp_path / "kills.json"
    path.write_text(json.dumps(
        KillCounterScan(KillRect(0.1, 0.2, 0.3, 0.4),
                        [KillMoment(1.0, 4), KillMoment(
                            2.5, 5, change_count=2, uncertain_start=2.0,
                            uncertain_end=3.0, needs_review=True,
                        )], 10, 9).as_dict()
    ), encoding="utf-8")
    loaded = load_moments(path)
    assert [(m.timestamp, m.count) for m in loaded] == [(1.0, 4), (2.5, 5)]
    assert loaded[1].change_count == 2
    assert loaded[1].uncertain_start == 2.0
    assert loaded[1].uncertain_end == 3.0
    assert loaded[1].needs_review is True


def test_scan_accepts_30_percent_read_ratio_when_kill_change_is_found(monkeypatch):
    from kingclip import kill_counter as kc

    class _F:
        def __init__(self, index):
            self.timestamp = index / 2
            # 每帧灰度递增，确保画面变化门控判定为「变了」，
            # 这样每次采样都会真正调用 OCR，断言的口径才稳定。
            self.image = __import__("numpy").full((42, 38, 3), index * 20, dtype="uint8")

    class _E:
        def warmup(self):
            pass

    values = iter([3, 3, None, 4, None, None, None, None, None, None])
    monkeypatch.setattr(kc, "RapidOcrEngine", lambda config=None: _E())
    monkeypatch.setattr(kc, "iter_frames", lambda meta, **kw: iter([_F(i) for i in range(10)]))
    monkeypatch.setattr(kc, "read_kill_count_crop", lambda ocr, crop: next(values))
    meta = __import__("kingclip.video.probe", fromlist=["VideoMeta"]).VideoMeta(
        path="x.mp4", width=1920, height=1080, duration_sec=5.0, fps=30.0,
        codec="h264", pix_fmt="yuv420p",
    )

    scan = scan_kill_counter(meta)

    assert scan.read_ratio == 0.3
    assert [(moment.timestamp, moment.count) for moment in scan.moments] == [(1.5, 4)]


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
    monkeypatch.setattr(kc, "read_kill_count_crop", lambda ocr, crop: None)
    with pytest.raises(KillCounterError, match="个人击杀计数 OCR 读取率") as exc:
        scan_kill_counter(__import__("kingclip.video.probe", fromlist=["VideoMeta"]).VideoMeta(
            path="x.mp4", width=1920, height=1080, duration_sec=5.0, fps=30.0,
            codec="h264", pix_fmt="yuv420p"))
    assert "不是视频格式错误" in str(exc.value)
    assert "x,y,w,h=" in str(exc.value)


def test_scan_zero_baseline_then_increment_records_kill(monkeypatch):
    from kingclip import kill_counter as kc

    class _F:
        def __init__(self, ts, value):
            self.timestamp = ts
            self.image = __import__("numpy").full((10, 10, 3), value, dtype="uint8")

    class _E:
        def warmup(self):
            pass

    values = iter([0, 1, 1])
    monkeypatch.setattr(kc, "RapidOcrEngine", lambda config=None: _E())
    monkeypatch.setattr(
        kc, "iter_frames",
        lambda meta, **kw: iter([_F(0.0, 0), _F(0.25, 255), _F(0.5, 255)]),
    )
    monkeypatch.setattr(kc, "read_kill_count_crop", lambda ocr, crop: next(values))
    meta = __import__("kingclip.video.probe", fromlist=["VideoMeta"]).VideoMeta(
        path="x.mp4", width=1920, height=1080, duration_sec=1.0, fps=30.0,
        codec="h264", pix_fmt="yuv420p",
    )
    scan = scan_kill_counter(meta)
    assert [(moment.timestamp, moment.count) for moment in scan.moments] == [(0.25, 1)]


def test_scan_ocr_checks_every_sample_on_ffmpeg_cropped_roi(monkeypatch):
    import numpy as np

    from kingclip import kill_counter as kc

    class _F:
        def __init__(self, index):
            self.timestamp = index / 2
            # 每帧明显变化，确保画面变化门控不会跳过任何采样点，
            # 从而验证「变化时每个采样点都真的调用 OCR」。
            self.image = np.full((42, 38, 3), (index * 20) % 256, dtype=np.uint8)

    class _E:
        def warmup(self):
            pass

    values = iter([0] * 10 + [1] * 10)
    calls = []
    iter_args = {}

    def fake_iter(meta, **kwargs):
        iter_args.update(kwargs)
        return iter([_F(index) for index in range(20)])

    def fake_read(engine, crop):
        calls.append(crop.shape)
        return next(values)

    monkeypatch.setattr(kc, "RapidOcrEngine", lambda config=None: _E())
    monkeypatch.setattr(kc, "iter_frames", fake_iter)
    monkeypatch.setattr(kc, "read_kill_count_crop", fake_read)
    meta = __import__("kingclip.video.probe", fromlist=["VideoMeta"]).VideoMeta(
        path="x.mp4", width=1920, height=1080, duration_sec=5.0, fps=30.0,
        codec="h264", pix_fmt="yuv420p",
    )

    scan = scan_kill_counter(meta)

    assert iter_args["fps"] == 2.0
    assert iter_args["crop_rect"] == (1448, 128, 38, 42)
    assert scan.frames == 20
    assert scan.ocr_calls == 20
    assert len(calls) == 20
    assert all(shape == (42, 38, 3) for shape in calls)
    assert scan.skipped_frames == 0
    assert scan.read_ratio == 1.0
    assert [(moment.timestamp, moment.count) for moment in scan.moments] == [(5.0, 1)]


def test_scan_readable_zero_without_increment_reports_no_kill(monkeypatch):
    from kingclip import kill_counter as kc

    class _F:
        def __init__(self, ts):
            self.timestamp = ts
            self.image = __import__("numpy").zeros((10, 10, 3), dtype="uint8")

    class _E:
        def warmup(self):
            pass

    monkeypatch.setattr(kc, "RapidOcrEngine", lambda config=None: _E())
    monkeypatch.setattr(kc, "iter_frames", lambda meta, **kw: iter([_F(0.0), _F(0.5)]))
    monkeypatch.setattr(kc, "read_kill_count_crop", lambda ocr, crop: 0)
    meta = __import__("kingclip.video.probe", fromlist=["VideoMeta"]).VideoMeta(
        path="x.mp4", width=1920, height=1080, duration_sec=1.0, fps=30.0,
        codec="h264", pix_fmt="yuv420p",
    )
    with pytest.raises(KillCounterError, match="已能读取个人击杀计数"):
        scan_kill_counter(meta)



def test_diff_counts_ignores_one_frame_ocr_spike():
    readings = [(0.0, 3), (0.25, 4), (0.5, 3), (0.75, 3), (1.0, 4), (1.25, 4)]
    got = [(m.timestamp, m.count) for m in diff_counts(readings, confirm_samples=2)]
    assert got == [(1.0, 4)]


def test_diff_counts_default_keeps_lone_growth():
    """真实录屏里一次增长常只被读到一次，默认行为必须保留它。

    紧邻帧读成旧值属于 HUD 闪烁，不能因此丢掉唯一的击杀时刻。
    """
    readings = [(0.0, 0), (0.25, 1), (0.5, None), (0.75, 0), (1.0, 0)]
    got = [(m.timestamp, m.count) for m in diff_counts(readings)]
    assert got == [(0.25, 1)]


def test_read_kill_count_crop_ignores_low_confidence_and_non_digit_text():
    from types import SimpleNamespace

    import numpy as np

    from kingclip.kill_counter import read_kill_count_crop

    class _Engine:
        def recognize(self, image):
            return SimpleNamespace(items=[
                SimpleNamespace(text="K4", score=0.99),
                SimpleNamespace(text="5", score=0.40),
                SimpleNamespace(text="4", score=0.92),
            ])

    assert read_kill_count_crop(_Engine(), np.zeros((42, 38, 3), dtype=np.uint8)) == 4
