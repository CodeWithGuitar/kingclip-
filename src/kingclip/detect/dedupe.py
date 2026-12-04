"""事件去重与连杀级联抑制。

两件事必须分开做：
1) 同一播报通常持续 2~3 秒、被抽到多帧 → 按类型 + 时间窗合并；
2) 一次团战会依次播「二连击破 → 三连决胜 → 四连超凡」→ 只保留最高阶，
   并把保留事件的起点回溯到最早那次播报，保证切片覆盖整场战斗。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from kingclip.config import DedupeConfig


@dataclass
class Detection:
    timestamp: float
    event_type: str
    label: str
    tier: int
    confidence: float
    raw_text: str
    frame_index: int
    screenshot_path: str | None = None


@dataclass
class Event:
    timestamp: float
    event_type: str
    label: str
    tier: int
    confidence: float
    raw_text: str
    frame_index: int
    end_timestamp: float = 0.0
    screenshot_path: str | None = None
    needs_review: bool = False
    merged_count: int = 1
    merged_from: list[str] = field(default_factory=list)
    anchor_source: str = "broadcast"
    change_count: int = 1
    uncertain_start: float | None = None
    uncertain_end: float | None = None

    def as_dict(self, review_threshold: float = 0.7) -> dict:
        return {
            "timestamp": round(self.timestamp, 2),
            "end_timestamp": round(self.end_timestamp or self.timestamp, 2),
            "event_type": self.event_type,
            "label": self.label,
            "tier": self.tier,
            "confidence": round(self.confidence, 4),
            "raw_text": self.raw_text,
            "frame_index": self.frame_index,
            "screenshot_path": self.screenshot_path,
            "needs_review": self.needs_review or self.confidence < review_threshold,
            "merged_count": self.merged_count,
            "merged_from": self.merged_from,
            "anchor_source": self.anchor_source,
            "change_count": self.change_count,
            "uncertain_start": (
                round(self.uncertain_start, 2) if self.uncertain_start is not None else None
            ),
            "uncertain_end": (
                round(self.uncertain_end, 2) if self.uncertain_end is not None else None
            ),
        }


def _merge_same_type(detections: list[Detection], window: float) -> list[Event]:
    ordered = sorted(detections, key=lambda d: (d.timestamp, -d.confidence))
    merged: list[Event] = []
    for det in ordered:
        last = merged[-1] if merged else None
        if (
            last
            and last.event_type == det.event_type
            and det.timestamp - last.end_timestamp <= window
        ):
            last.end_timestamp = max(last.end_timestamp, det.timestamp)
            last.merged_count += 1
            if det.confidence > last.confidence:
                last.confidence = det.confidence
                last.raw_text = det.raw_text
                last.frame_index = det.frame_index
                # 截图跟随最高置信度那一帧
                if det.screenshot_path:
                    last.screenshot_path = det.screenshot_path
            continue
        merged.append(
            Event(
                timestamp=det.timestamp,
                end_timestamp=det.timestamp,
                event_type=det.event_type,
                label=det.label,
                tier=det.tier,
                confidence=det.confidence,
                raw_text=det.raw_text,
                frame_index=det.frame_index,
                screenshot_path=det.screenshot_path,
            )
        )
    return merged


def _suppress_cascade(events: list[Event], window: float) -> list[Event]:
    kept: list[Event] = []
    for event in sorted(events, key=lambda e: e.timestamp):
        if event.tier <= 0:
            kept.append(event)
            continue
        drop_new = False
        for idx in range(len(kept) - 1, -1, -1):
            other = kept[idx]
            if event.timestamp - other.timestamp > window:
                break
            if other.tier <= 0:
                continue
            if other.tier < event.tier:
                # 高阶吞并低阶：起点回溯，保证片段从第一杀开始
                event.timestamp = min(event.timestamp, other.timestamp)
                event.merged_from.append(other.event_type)
                event.merged_count += other.merged_count
                kept.pop(idx)
            elif other.tier > event.tier:
                drop_new = True
        if not drop_new:
            kept.append(event)
    return sorted(kept, key=lambda e: e.timestamp)


def dedupe(detections: list[Detection], config: DedupeConfig) -> list[Event]:
    if not detections:
        return []
    events = _merge_same_type(detections, config.merge_window_sec)
    if config.suppress_lower_tiers:
        events = _suppress_cascade(events, config.cascade_window_sec)
    return events
