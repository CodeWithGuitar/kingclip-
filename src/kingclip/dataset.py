"""数据集审计：在开始标注/评估之前，先把"数据本身靠不靠谱"查出来。

为什么需要它
------------
P1.5b 要的是可信基线，而可信基线的前提是**成规模且一致的标注集**。
手工维护 CSV 很容易出四类错，且都不报错、只让最终指标悄悄失真：

1. 标注指向的视频根本不在样本目录里（改名/删文件后残留）→ 该条永远算漏检；
2. 样本存在但没标注 → 召回率被系统性高估（这批"空白"从不进入统计）；
3. 时间越界或 end<start → 匹配逻辑静默失败；
4. 样本全是同一分辨率/帧率 → 指标看起来漂亮，但换机型就崩。

本模块把这些前置检查机械化，让"数据问题"在写代码之前暴露。
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from kingclip.evaluate import GroundTruthEvent, load_annotations
from kingclip.video.probe import ProbeError, probe

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".m4v"}

# 蓝图要求：≥10 段样本、≥50 个事件才算"有统计意义"
DEFAULT_MIN_VIDEOS = 10
DEFAULT_MIN_EVENTS = 50


@dataclass(frozen=True)
class SampleInfo:
    name: str
    width: int
    height: int
    fps: float
    duration: float

    @property
    def aspect(self) -> str:
        return f"{self.width}:{self.height}"

    @property
    def key(self) -> str:
        """用于判断"分辨率×帧率"是否重复，做覆盖度统计。"""
        return f"{self.width}x{self.height}@{round(self.fps)}"


@dataclass
class Issue:
    level: str  # error | warning
    video: str
    message: str

    def as_dict(self) -> dict:
        return {"level": self.level, "video": self.video, "message": self.message}


@dataclass
class DatasetReport:
    samples: list[SampleInfo]
    rows: list[GroundTruthEvent]
    issues: list[Issue] = field(default_factory=list)
    negative_videos: set[str] = field(default_factory=set)
    min_videos: int = DEFAULT_MIN_VIDEOS
    min_events: int = DEFAULT_MIN_EVENTS

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "warning"]

    @property
    def annotated_videos(self) -> set[str]:
        """已标注正样本与人工确认的纯负样本。"""
        return {r.video for r in self.rows} | self.negative_videos

    def per_type(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self.rows:
            counts[row.event_type] = counts.get(row.event_type, 0) + 1
        return dict(sorted(counts.items(), key=lambda kv: -kv[1]))

    def coverage(self) -> dict[str, int]:
        buckets: dict[str, int] = {}
        for sample in self.samples:
            buckets[sample.key] = buckets.get(sample.key, 0) + 1
        return dict(sorted(buckets.items()))

    def ready(self) -> bool:
        """是否达到"可以算可信基线"的最低门槛。"""
        return (
            not self.errors
            and len(self.annotated_videos) == len(self.samples)
            and len(self.samples) >= self.min_videos
            and len(self.rows) >= self.min_events
        )

    def as_dict(self) -> dict:
        return {
            "videos": len(self.samples),
            "events": len(self.rows),
            "total_duration_sec": round(sum(s.duration for s in self.samples), 1),
            "annotated_videos": len(self.annotated_videos),
            "negative_videos": len(self.negative_videos),
            "negative_video_names": sorted(self.negative_videos),
            "per_type": self.per_type(),
            "coverage": self.coverage(),
            "ready_for_baseline": self.ready(),
            "targets": {"min_videos": self.min_videos, "min_events": self.min_events},
            "errors": [i.as_dict() for i in self.errors],
            "warnings": [i.as_dict() for i in self.warnings],
        }

    def to_markdown(self) -> str:
        lines = [
            "| 项 | 值 |",
            "| --- | --- |",
            f"| 样本数 | {len(self.samples)}（目标 ≥{self.min_videos}） |",
            f"| 已分类样本（正样本 + 纯负样本） | {len(self.annotated_videos)} |",
            f"| 纯负样本 | {len(self.negative_videos)} |",
            f"| 标注事件数 | {len(self.rows)}（目标 ≥{self.min_events}） |",
            f"| 总时长 | {sum(s.duration for s in self.samples):.1f}s |",
            f"| 阻塞错误 | {len(self.errors)} |",
            f"| 警告 | {len(self.warnings)} |",
            f"| 可做可信基线 | {'是' if self.ready() else '否'} |",
            "",
            "| 分辨率×帧率 | 样本数 |",
            "| --- | --- |",
        ]
        for key, count in self.coverage().items():
            lines.append(f"| {key} | {count} |")
        if self.per_type():
            lines += ["", "| 事件类型 | 数量 |", "| --- | --- |"]
            for key, count in self.per_type().items():
                lines.append(f"| {key} | {count} |")
        return "\n".join(lines)


def scan_samples(directory: str | Path) -> tuple[list[SampleInfo], list[Issue]]:
    """扫描样本目录，读取每个视频的元数据。无法解析的文件记为错误。"""
    root = Path(directory)
    samples: list[SampleInfo] = []
    issues: list[Issue] = []
    if not root.exists():
        return samples, [Issue("error", "-", f"样本目录不存在: {root}")]

    for path in sorted(root.iterdir()):
        if not path.is_file() or path.suffix.lower() not in VIDEO_SUFFIXES:
            continue
        try:
            meta = probe(path)
        except ProbeError as exc:
            issues.append(Issue("error", path.name, f"无法解析视频: {exc}"))
            continue
        width, height = meta.display_size
        samples.append(
            SampleInfo(
                name=path.name,
                width=width,
                height=height,
                fps=meta.fps,
                duration=meta.duration_sec,
            )
        )
    return samples, issues


def _overlaps(a: GroundTruthEvent, b: GroundTruthEvent) -> bool:
    return a.video == b.video and a.event_type == b.event_type and a.start < b.end and b.start < a.end


def audit(
    samples: list[SampleInfo],
    rows: list[GroundTruthEvent],
    *,
    extra_issues: list[Issue] | None = None,
    negative_videos: list[str] | set[str] | None = None,
    min_videos: int = DEFAULT_MIN_VIDEOS,
    min_events: int = DEFAULT_MIN_EVENTS,
) -> DatasetReport:
    """检查样本与标注的一致性、覆盖度与规模。纯逻辑，不读视频文件。"""
    report = DatasetReport(
        samples=list(samples),
        rows=list(rows),
        issues=list(extra_issues or []),
        negative_videos=set(negative_videos or []),
        min_videos=min_videos,
        min_events=min_events,
    )
    by_name = {s.name: s for s in samples}
    known = set(by_name)

    # 1) 标注指向不存在的视频
    for video in sorted({r.video for r in rows} - known):
        report.issues.append(
            Issue("error", video, "标注里的视频在样本目录中不存在（改名或已删除？）")
        )

    positive_names = {r.video for r in rows}
    # 2) 纯负样本必须显式列出，且不能与正样本冲突。
    for name in sorted(report.negative_videos - known):
        report.issues.append(Issue("error", name, "纯负样本清单中的视频不在样本目录中"))
    for name in sorted(report.negative_videos & positive_names):
        report.issues.append(Issue("error", name, "同一视频不能同时是正样本和纯负样本"))

    # 3) 未分类样本不进入评估，必须在标注 CSV 或负样本清单中明确分类。
    for name in sorted(known - positive_names - report.negative_videos):
        report.issues.append(
            Issue("warning", name, "样本没有事件标注，也未列为人工确认的纯负样本；不会进入评估统计")
        )

    # 4) 时间越界 / 时序错误
    for row in rows:
        sample = by_name.get(row.video)
        if row.start < 0 or row.end <= row.start:
            report.issues.append(
                Issue("error", row.video, f"标注区间非法: {row.start}~{row.end}")
            )
            continue
        if sample and row.end > sample.duration + 0.5:
            report.issues.append(
                Issue(
                    "error",
                    row.video,
                    f"标注超出视频时长: end={row.end:.2f}s > {sample.duration:.2f}s",
                )
            )
        if sample and row.start >= sample.duration:
            report.issues.append(
                Issue("error", row.video, f"标注起点超过视频时长: {row.start:.2f}s")
            )

    # 5) 同类型窗口重叠（多半是重复录入）
    ordered = sorted(rows, key=lambda r: (r.video, r.event_type, r.start))
    for left, right in zip(ordered, ordered[1:], strict=False):
        if _overlaps(left, right):
            report.issues.append(
                Issue(
                    "warning",
                    left.video,
                    f"同类型标注窗口重叠: {left.event_type} {left.start:.2f}~{left.end:.2f}"
                    f" 与 {right.start:.2f}~{right.end:.2f}",
                )
            )

    # 6) 覆盖度
    if len({s.key for s in samples}) < 2 and len(samples) >= 2:
        report.issues.append(
            Issue("warning", "-", "所有样本的分辨率×帧率完全相同，指标无法反映跨机型表现")
        )
    if len({s.width for s in samples}) < 2 and len(samples) >= 3:
        report.issues.append(
            Issue("warning", "-", "所有样本宽度相同，缺少不同分辨率样本")
        )

    # 7) 规模门槛
    if len(samples) < min_videos:
        report.issues.append(
            Issue("warning", "-", f"样本数 {len(samples)} < 目标 {min_videos}，统计意义不足")
        )
    if len(rows) < min_events:
        report.issues.append(
            Issue("warning", "-", f"标注事件数 {len(rows)} < 目标 {min_events}，统计意义不足")
        )

    return report


def load_all_annotations(directory: str | Path) -> tuple[list[GroundTruthEvent], list[Issue]]:
    """读取目录下所有 CSV 标注并合并。"""
    root = Path(directory)
    rows: list[GroundTruthEvent] = []
    issues: list[Issue] = []
    if not root.exists():
        return rows, [Issue("error", "-", f"标注目录不存在: {root}")]
    for path in sorted(root.glob("*.csv")):
        try:
            rows.extend(load_annotations(path, allow_empty=True))
        except Exception as exc:  # 单个文件坏掉不该阻断整次审计
            issues.append(Issue("error", path.name, f"标注文件无法读取: {exc}"))
    return rows, issues


def write_skeleton(
    path: str | Path,
    samples: list[SampleInfo],
    rows: list[GroundTruthEvent],
    negative_videos: list[str] | set[str] | None = None,
) -> int:
    """为尚未标注的样本生成待填骨架，返回新增行数。

    骨架行的时间与类型留空，填完后把行补全即可；空行不会被 evaluate 读取，
    所以这个文件在填完之前不能直接用于评估。
    """
    annotated = {r.video for r in rows} | set(negative_videos or [])
    pending = [s.name for s in samples if s.name not in annotated]
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["video", "start", "end", "event_type"])
        for name in pending:
            writer.writerow([name, "", "", ""])
    return len(pending)
