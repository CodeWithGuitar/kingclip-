"""评估：把引擎输出与人工标注对比，算出 Precision / Recall / F1 / 漏检率 / 重复率。

设计要点
--------
1. **口径一致**：标注是一段段"播报出现"的记录，而引擎会把级联播报折叠成一个事件。
   因此标注在比对前先跑一遍与引擎相同的 dedupe 规则，否则永远少算。
2. **重复 ≠ 误报**：同一事件被检出多次算"重复"，检出了根本不存在的事件才算"误报"。
   两者对产品的意义完全不同（前者体验差，后者是假高光）。
3. **不粉饰**：没有匹配上的标注就是漏检，不做"差不多就算对"。
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

from kingclip.config import DedupeConfig, KeywordsConfig, KeywordSpec
from kingclip.detect.dedupe import Detection, Event, dedupe

ANNOTATION_COLUMNS = ("video", "start", "end", "event_type")


class AnnotationError(ValueError):
    """标注文件格式错误。"""


@dataclass(frozen=True)
class GroundTruthEvent:
    video: str
    start: float
    end: float
    event_type: str


@dataclass
class MatchRow:
    gt: GroundTruthEvent
    pred: Event | None

    @property
    def hit(self) -> bool:
        return self.pred is not None

    @property
    def offset(self) -> float | None:
        return round(self.pred.timestamp - self.gt.start, 2) if self.pred else None


@dataclass
class VideoScore:
    video: str
    rows: list[MatchRow] = field(default_factory=list)
    false_positives: list[Event] = field(default_factory=list)
    duplicates: list[Event] = field(default_factory=list)
    missing_prediction: bool = False

    @property
    def tp(self) -> int:
        return sum(1 for r in self.rows if r.hit)

    @property
    def fn(self) -> int:
        return sum(1 for r in self.rows if not r.hit)

    @property
    def fp(self) -> int:
        return len(self.false_positives)

    @property
    def dup(self) -> int:
        return len(self.duplicates)

    @property
    def predicted(self) -> int:
        return self.tp + self.fp + self.dup


@dataclass
class EvalReport:
    videos: list[VideoScore]
    tolerance: float
    collapsed_gt: bool

    # ---- 汇总指标 ----
    @property
    def tp(self) -> int:
        return sum(v.tp for v in self.videos)

    @property
    def fn(self) -> int:
        return sum(v.fn for v in self.videos)

    @property
    def fp(self) -> int:
        return sum(v.fp for v in self.videos)

    @property
    def dup(self) -> int:
        return sum(v.dup for v in self.videos)

    @property
    def negative_videos(self) -> int:
        """明确标注为纯负样本、且没有正事件标注的视频数。"""
        return sum(1 for video in self.videos if not video.rows)

    @property
    def precision(self) -> float:
        denom = self.tp + self.fp + self.dup
        return round(self.tp / denom, 4) if denom else 0.0

    @property
    def recall(self) -> float:
        denom = self.tp + self.fn
        return round(self.tp / denom, 4) if denom else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return round(2 * p * r / (p + r), 4) if (p + r) else 0.0

    @property
    def miss_rate(self) -> float:
        denom = self.tp + self.fn
        return round(self.fn / denom, 4) if denom else 0.0

    @property
    def duplicate_rate(self) -> float:
        denom = self.tp + self.fp + self.dup
        return round(self.dup / denom, 4) if denom else 0.0

    def per_type(self) -> dict[str, dict[str, float]]:
        stats: dict[str, dict[str, float]] = {}

        def bucket_of(event_type: str) -> dict[str, float]:
            return stats.setdefault(event_type, {"gt": 0, "tp": 0, "fn": 0, "fp": 0})

        for video in self.videos:
            for row in video.rows:
                b = bucket_of(row.gt.event_type)
                b["gt"] += 1
                b["tp" if row.hit else "fn"] += 1
            for event in video.false_positives:
                bucket_of(event.event_type)["fp"] += 1
            for event in video.duplicates:
                bucket_of(event.event_type)["fp"] += 1

        for b in stats.values():
            denom = b["tp"] + b["fn"]
            b["recall"] = round(b["tp"] / denom, 4) if denom else 0.0
        return stats

    def to_dict(self) -> dict:
        return {
            "tolerance_sec": self.tolerance,
            "collapsed_gt": self.collapsed_gt,
            "summary": {
                "tp": self.tp,
                "fp": self.fp,
                "fn": self.fn,
                "duplicate": self.dup,
                "negative_videos": self.negative_videos,
                "evaluated_videos": len(self.videos),
                "precision": self.precision,
                "recall": self.recall,
                "f1": self.f1,
                "miss_rate": self.miss_rate,
                "duplicate_rate": self.duplicate_rate,
            },
            "per_type": self.per_type(),
            "videos": [
                {
                    "video": v.video,
                    "prediction_found": not v.missing_prediction,
                    "ground_truth_events": len(v.rows),
                    "is_negative_sample": not v.rows,
                    "tp": v.tp,
                    "fp": v.fp,
                    "fn": v.fn,
                    "duplicate": v.dup,
                    "matches": [
                        {
                            "event_type": r.gt.event_type,
                            "gt_start": round(r.gt.start, 2),
                            "gt_end": round(r.gt.end, 2),
                            "pred_timestamp": round(r.pred.timestamp, 2) if r.pred else None,
                            "offset_sec": r.offset,
                        }
                        for r in v.rows
                    ],
                    "missed": [
                        {"event_type": r.gt.event_type, "start": round(r.gt.start, 2)}
                        for r in v.rows
                        if not r.hit
                    ],
                    "false_positives": [
                        {
                            "event_type": e.event_type,
                            "timestamp": round(e.timestamp, 2),
                            "raw_text": e.raw_text,
                        }
                        for e in v.false_positives
                    ],
                    "duplicates": [
                        {"event_type": e.event_type, "timestamp": round(e.timestamp, 2)}
                        for e in v.duplicates
                    ],
                }
                for v in self.videos
            ],
        }

    def to_markdown(self) -> str:
        lines = [
            "| 指标 | 数值 |",
            "| --- | --- |",
            f"| 评估视频数 | {len(self.videos)} |",
            f"| 纯负样本视频数 | {self.negative_videos} |",
            f"| 标注事件数（折叠后） | {self.tp + self.fn} |",
            f"| 命中 TP | {self.tp} |",
            f"| 漏检 FN | {self.fn} |",
            f"| 误报 FP | {self.fp} |",
            f"| 重复检测 | {self.dup} |",
            f"| Precision | {self.precision:.4f} |",
            f"| Recall | {self.recall:.4f} |",
            f"| F1 | {self.f1:.4f} |",
            f"| 漏检率 | {self.miss_rate:.4f} |",
            f"| 重复率 | {self.duplicate_rate:.4f} |",
            f"| 时间容差 | ±{self.tolerance}s |",
            "",
            "| 事件类型 | 标注数 | 命中 | 漏检 | 误报 | 召回率 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for event_type, s in sorted(self.per_type().items()):
            lines.append(
                f"| {event_type} | {int(s['gt'])} | {int(s['tp'])} | {int(s['fn'])} "
                f"| {int(s['fp'])} | {s['recall']:.4f} |"
            )
        return "\n".join(lines)


def load_annotations(
    path: str | Path, *, allow_empty: bool = False
) -> list[GroundTruthEvent]:
    """读取标注 CSV。必须含 video/start/end/event_type 四列。"""
    target = Path(path)
    if not target.exists():
        raise AnnotationError(f"标注文件不存在: {target}")

    rows: list[GroundTruthEvent] = []
    with target.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise AnnotationError("标注文件为空")
        headers = {h.strip().lower(): h for h in reader.fieldnames}
        missing = [c for c in ANNOTATION_COLUMNS if c not in headers]
        if missing:
            raise AnnotationError(
                f"标注缺少列: {', '.join(missing)}（需要 {', '.join(ANNOTATION_COLUMNS)}）"
            )

        for lineno, raw in enumerate(reader, start=2):
            video = (raw.get(headers["video"]) or "").strip()
            if not video:
                continue
            etype = (raw.get(headers["event_type"]) or "").strip()
            try:
                start = float(raw.get(headers["start"]) or "")
                end = float(raw.get(headers["end"]) or start)
            except (TypeError, ValueError) as exc:
                raise AnnotationError(f"第 {lineno} 行时间不是数字: {raw}") from exc
            if end < start:
                raise AnnotationError(f"第 {lineno} 行 end 早于 start")
            rows.append(GroundTruthEvent(video=video, start=start, end=end, event_type=etype))

    if not rows and not allow_empty:
        raise AnnotationError("标注文件没有任何有效行")
    return rows


def load_negative_videos(path: str | Path) -> list[str]:
    """读取纯负样本清单：每行一个视频文件名，空行和 # 注释忽略。"""
    target = Path(path)
    if not target.exists():
        raise AnnotationError(f"纯负样本清单不存在: {target}")

    videos: list[str] = []
    seen: set[str] = set()
    for lineno, raw in enumerate(target.read_text(encoding="utf-8-sig").splitlines(), start=1):
        name = raw.strip()
        if not name or name.startswith("#"):
            continue
        if "/" in name or chr(92) in name:
            raise AnnotationError(
                f"纯负样本清单第 {lineno} 行只能写视频文件名，不能写路径: {name}"
            )
        if name in seen:
            raise AnnotationError(f"纯负样本清单第 {lineno} 行重复: {name}")
        seen.add(name)
        videos.append(name)
    return videos


def _tier_of(keywords: KeywordsConfig, event_type: str) -> int:
    spec: KeywordSpec | None = keywords.events.get(event_type)
    return spec.tier if spec else 0


def _collapse(
    rows: list[GroundTruthEvent], keywords: KeywordsConfig, dedupe_cfg: DedupeConfig
) -> list[GroundTruthEvent]:
    """对标注施加与引擎相同的合并/级联规则，保证比对口径一致。"""
    detections = [
        Detection(
            timestamp=r.start,
            event_type=r.event_type,
            label=r.event_type,
            tier=_tier_of(keywords, r.event_type),
            confidence=1.0,
            raw_text="",
            frame_index=0,
        )
        for r in rows
    ]
    events = dedupe(detections, dedupe_cfg)
    ends = {r.event_type: r.end for r in sorted(rows, key=lambda r: -r.end)}
    return [
        GroundTruthEvent(
            video=rows[0].video,
            start=e.timestamp,
            end=max(ends.get(e.event_type, e.timestamp), e.timestamp),
            event_type=e.event_type,
        )
        for e in events
    ]


def _score_video(
    video: str,
    gt_rows: list[GroundTruthEvent],
    predictions: list[Event],
    tolerance: float,
) -> VideoScore:
    score = VideoScore(video=video)
    used: set[int] = set()

    for gt in sorted(gt_rows, key=lambda r: r.start):
        best_idx: int | None = None
        best_delta = float("inf")
        for idx, pred in enumerate(predictions):
            if idx in used or pred.event_type != gt.event_type:
                continue
            delta = abs(pred.timestamp - gt.start)
            if delta <= tolerance and delta < best_delta:
                best_idx, best_delta = idx, delta
        if best_idx is None:
            score.rows.append(MatchRow(gt=gt, pred=None))
        else:
            used.add(best_idx)
            score.rows.append(MatchRow(gt=gt, pred=predictions[best_idx]))

    for idx, pred in enumerate(predictions):
        if idx in used:
            continue
        # 未被使用的预测：同类型且落在某条标注容差内 → 重复；否则 → 误报
        is_dup = any(
            pred.event_type == gt.event_type and abs(pred.timestamp - gt.start) <= tolerance
            for gt in gt_rows
        )
        (score.duplicates if is_dup else score.false_positives).append(pred)

    return score


def _prediction_path(pred_dir: Path, video: str) -> Path | None:
    """按约定查找 <pred_dir>/<video_stem>/events.json。"""
    stem = Path(video).stem
    candidates = [pred_dir / stem / "events.json", pred_dir / f"{stem}.json"]
    return next((candidate for candidate in candidates if candidate.exists()), None)


def _load_predictions(
    pred_dir: Path, video: str, path: Path | None = None
) -> list[Event]:
    """读取预测事件；区分文件缺失和合法的空事件列表。"""
    path = path or _prediction_path(pred_dir, video)
    if path is not None:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [
                Event(
                    timestamp=float(e["timestamp"]),
                    event_type=e["event_type"],
                    label=e.get("label", e["event_type"]),
                    tier=int(e.get("tier", 0)),
                    confidence=float(e.get("confidence", 0.0)),
                    raw_text=e.get("raw_text", ""),
                    frame_index=int(e.get("frame_index", 0)),
                    end_timestamp=float(e.get("end_timestamp", e["timestamp"])),
                    screenshot_path=e.get("screenshot_path"),
                )
                for e in data.get("events", [])
            ]
    return []


def evaluate(
    annotations: str | Path,
    predictions_dir: str | Path,
    keywords: KeywordsConfig,
    dedupe_config: DedupeConfig,
    tolerance: float = 3.0,
    collapse_gt: bool = True,
    negative_videos: list[str] | None = None,
) -> EvalReport:
    """对比标注与预测，返回可序列化的评估报告。"""
    if tolerance <= 0:
        raise ValueError("tolerance 必须为正数")

    rows = load_annotations(annotations, allow_empty=True)
    negative_names = list(negative_videos or [])
    if any(not name or "/" in name or chr(92) in name for name in negative_names):
        raise AnnotationError("纯负样本清单只能包含非空视频文件名，不能包含路径")
    if len(set(negative_names)) != len(negative_names):
        raise AnnotationError("纯负样本清单存在重复视频名")
    positive_names = {row.video for row in rows}
    overlap = sorted(positive_names & set(negative_names))
    if overlap:
        raise AnnotationError(
            "同一视频不能同时出现在正样本标注和纯负样本清单中: " + ", ".join(overlap)
        )
    video_names = list(dict.fromkeys([row.video for row in rows] + negative_names))
    if not video_names:
        raise AnnotationError("没有可评估的视频：请提供事件标注或纯负样本清单")

    unknown = sorted({r.event_type for r in rows} - set(keywords.events))
    if unknown:
        raise AnnotationError(
            f"标注中出现未知事件类型: {', '.join(unknown)}；"
            f"可用类型: {', '.join(sorted(keywords.events))}"
        )

    pred_dir = Path(predictions_dir)
    scores: list[VideoScore] = []
    for video in video_names:
        video_rows = [r for r in rows if r.video == video]
        gt = (
            _collapse(video_rows, keywords, dedupe_config)
            if collapse_gt and video_rows
            else video_rows
        )
        prediction_path = _prediction_path(pred_dir, video)
        preds = _load_predictions(pred_dir, video, prediction_path)
        score = _score_video(video, gt, preds, tolerance)
        score.missing_prediction = prediction_path is None
        scores.append(score)

    return EvalReport(videos=scores, tolerance=tolerance, collapsed_gt=collapse_gt)
