"""去重与连杀级联抑制单元测试。"""

from __future__ import annotations

from kingclip.config import DedupeConfig
from kingclip.detect.dedupe import Detection, dedupe

CFG = DedupeConfig(merge_window_sec=2.5, cascade_window_sec=8.0, suppress_lower_tiers=True)

TIERS = {"first_blood": 0, "double_kill": 2, "triple_kill": 3, "quadra_kill": 4,
         "penta_kill": 5, "team_wipe": 0}


def det(t: float, event_type: str = "double_kill", conf: float = 0.9, idx: int = 0) -> Detection:
    return Detection(
        timestamp=t,
        event_type=event_type,
        label=event_type,
        tier=TIERS[event_type],
        confidence=conf,
        raw_text=event_type,
        frame_index=idx,
    )


def test_merges_consecutive_frames_of_same_banner():
    events = dedupe([det(3.0, idx=6), det(3.5, idx=7), det(4.0, idx=8)], CFG)
    assert len(events) == 1
    assert events[0].timestamp == 3.0
    assert events[0].merged_count == 3


def test_keeps_confidence_of_best_frame():
    events = dedupe(
        [det(3.0, conf=0.6, idx=6), det(3.5, conf=0.98, idx=7), det(4.0, conf=0.7, idx=8)],
        CFG,
    )
    assert len(events) == 1
    assert events[0].confidence == 0.98
    assert events[0].frame_index == 7


def test_separate_banners_beyond_window():
    events = dedupe([det(3.0), det(20.0)], CFG)
    assert len(events) == 2


def test_cascade_suppresses_lower_tier_and_backdates():
    events = dedupe(
        [det(3.0, "double_kill"), det(6.0, "triple_kill")],
        CFG,
    )
    assert len(events) == 1
    assert events[0].event_type == "triple_kill"
    # 起点回溯到第一次播报，保证切片覆盖整场战斗
    assert events[0].timestamp == 3.0


def test_cascade_keeps_highest_tier_only():
    events = dedupe(
        [
            det(3.0, "double_kill"),
            det(4.0, "triple_kill"),
            det(5.0, "quadra_kill"),
        ],
        CFG,
    )
    assert len(events) == 1
    assert events[0].event_type == "quadra_kill"
    assert events[0].timestamp == 3.0


def test_higher_tier_first_suppresses_later_lower():
    events = dedupe([det(3.0, "penta_kill"), det(5.0, "triple_kill")], CFG)
    assert len(events) == 1
    assert events[0].event_type == "penta_kill"


def test_tier_zero_events_never_suppressed():
    events = dedupe(
        [
            det(3.0, "first_blood"),
            det(4.0, "double_kill"),
            det(12.0, "team_wipe"),
        ],
        CFG,
    )
    kinds = [e.event_type for e in events]
    assert "first_blood" in kinds
    assert "team_wipe" in kinds
    assert "double_kill" in kinds


def test_cascade_window_is_respected():
    # 相隔 9s 超过 8s 窗口，不应互相抑制
    events = dedupe([det(3.0, "double_kill"), det(12.0, "triple_kill")], CFG)
    assert len(events) == 2


def test_suppression_can_be_disabled():
    cfg = DedupeConfig(suppress_lower_tiers=False)
    events = dedupe([det(3.0, "double_kill"), det(4.0, "triple_kill")], cfg)
    assert len(events) == 2


def test_empty_input():
    assert dedupe([], CFG) == []
