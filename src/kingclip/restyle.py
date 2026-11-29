"""按参考视频的节奏重组自己的素材。

思路：先把「我的素材」拼成一条虚拟的连续带（每个高光窗口一段），
再按参考视频的镜头时长序列，从这条带上连续切下去。
这样参考视频有几个镜头，成片就有几个镜头，节奏天然一致。

不做的事（不要假装做了）：变速、转场、特效 —— 它们需要第二层处理，
本轮只解决「节奏像不像」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from kingclip.audio import mix_bgm
from kingclip.clip import (
    ClipPlan,
    ClipResult,
    SegmentResult,
    concat_segments,
    cut_segment,
)
from kingclip.clip import verify as clip_verify
from kingclip.config import ClipConfig
from kingclip.detect.dedupe import Event
from kingclip.motion import expand_around_anchors, motion_curve
from kingclip.style import StyleProfile
from kingclip.video.probe import probe


class RestyleError(RuntimeError):
    """按风格重组失败。"""


@dataclass(frozen=True)
class SourceSpan:
    video: Path
    start: float
    end: float

    @property
    def duration(self) -> float:
        return round(self.end - self.start, 3)


@dataclass(frozen=True)
class Slice:
    video: Path
    start: float
    duration: float

    @property
    def end(self) -> float:
        return round(self.start + self.duration, 3)


@dataclass
class RestyleResult:
    slices: list[Slice]
    segments: list[SegmentResult] = field(default_factory=list)
    output_path: Path | None = None
    total_duration: float = 0.0
    used_ratio_of_reference: float = 0.0

    def as_dict(self) -> dict:
        return {
            "slice_count": len(self.slices),
            "output": str(self.output_path) if self.output_path else None,
            "total_duration": round(self.total_duration, 2),
            "reference_shots": len(self.slices),
            "slices": [
                {
                    "video": s.video.name,
                    "start": round(s.start, 2),
                    "duration": round(s.duration, 2),
                }
                for s in self.slices
            ],
        }


def build_spans(
    video: Path,
    duration: float,
    events: list[Event],
    *,
    pre: float = 4.0,
    post: float = 3.0,
    min_span: float = 0.5,
) -> list[SourceSpan]:
    """把事件窗口展开成素材带。重叠窗口合并，避免同一段画面被切两次。"""
    spans: list[SourceSpan] = []
    for event in sorted(events, key=lambda e: e.timestamp):
        start = max(0.0, event.timestamp - pre)
        end = min(duration, event.timestamp + post)
        if end - start < min_span:
            continue
        if spans and start <= spans[-1].end:
            last = spans[-1]
            spans[-1] = SourceSpan(video=video, start=last.start, end=max(last.end, end))
        else:
            spans.append(SourceSpan(video=video, start=start, end=end))
    return spans


def _expand_spans(
    spans: list[SourceSpan], needed: int, min_chunk: float = 1.0
) -> list[SourceSpan]:
    """素材段少于镜头数时，把最长的段对半拆开。

    拆分的下限是 min_chunk —— 调用方应传入「最长镜头时长」。
    拆得比镜头还短的话，任何一段都装不下那个镜头，就只能截断，成片会变得很碎。
    """
    work = list(spans)
    guard = 0
    while len(work) < needed and guard < 32:
        guard += 1
        idx = max(range(len(work)), key=lambda i: work[i].duration)
        chunk = work[idx]
        if chunk.duration < max(min_chunk, 0.8) * 2:
            break
        mid = round(chunk.start + chunk.duration / 2, 3)
        work[idx:idx + 1] = [
            SourceSpan(chunk.video, chunk.start, mid),
            SourceSpan(chunk.video, mid, chunk.end),
        ]
    return work


def _stagger(spans: list[SourceSpan]) -> list[SourceSpan]:
    """把素材段交错排列，让相邻镜头在原始素材里相距足够远。

    只把长段对半拆开还不够：拆出来的两半在时间上首尾相连，
    按顺序取仍然是连续画面，观众依然看不到"切"。必须交错。
    """
    total = len(spans)
    if total <= 2:
        return list(spans)

    stride = max(1, total // 2)
    used = [False] * total
    ordered: list[SourceSpan] = []
    cursor = 0
    for _ in range(total):
        ordered.append(spans[cursor])
        used[cursor] = True
        if all(used):
            break
        cursor = (cursor + stride) % total
        while used[cursor]:
            cursor = (cursor + 1) % total
    return ordered


def slice_by_durations(
    spans: list[SourceSpan],
    durations: list[float],
    *,
    max_slices: int = 0,
    jump: bool = True,
) -> list[Slice]:
    """按给定时长序列切片段。

    jump=True（默认）：相邻镜头尽量来自**相距较远**的素材位置，形成真实的跳切。
    连续取同一段会拼成一条无缝画面，观众感受不到节奏——这是闭环验证发现的问题。
    """
    if not spans or not durations:
        return []

    targets = durations[:max_slices] if max_slices else durations
    longest = max(targets) if targets else 1.0
    work = _expand_spans(spans, len(targets), min_chunk=longest) if jump else list(spans)
    if jump:
        work = _stagger(work)

    slices: list[Slice] = []
    used = [0.0] * len(work)
    cursor = 0

    for target in targets:
        # 优先找一个「剩余足够」的素材段，保证一个目标时长 = 一个镜头
        chosen = None
        for k in range(len(work)):
            idx = (cursor + k) % len(work)
            if work[idx].duration - used[idx] >= target - 1e-6:
                chosen = idx
                break

        if chosen is None:
            # 素材不够：取剩余最多的一段，能切多少切多少，然后继续下一个镜头
            best = max(range(len(work)), key=lambda i: work[i].duration - used[i])
            available = work[best].duration - used[best]
            if available < 0.3:
                break
            span = work[best]
            slices.append(
                Slice(span.video, round(span.start + used[best], 3), round(available, 3))
            )
            used[best] += available
            cursor = best + 1
            continue

        span = work[chosen]
        slices.append(Slice(span.video, round(span.start + used[chosen], 3), target))
        used[chosen] += target
        cursor = chosen + 1

    return slices


def snap_durations(
    durations: list[float],
    beats: list[float],
    *,
    tolerance: float = 0.12,
    min_shot: float = 0.40,
) -> tuple[list[float], float]:
    """把镜头边界吸附到最近的节拍点。返回 (吸附后时长, 对齐率)。

    为什么需要：参考视频 86% 的切点落在鼓点上，而我们只是"照抄时长"。
    抄出来的总长一致，但每一刀不见得踩在拍上——观众感觉"不燃"就是这个原因。

    tolerance 默认 120ms：超过这个距离还硬吸，会让镜头长短明显变形（看起来像卡了一下）。
    """
    if not durations or not beats:
        return list(durations), 0.0

    beat_arr = np.asarray(beats, dtype=np.float64)
    boundaries = np.cumsum(durations)

    snapped: list[float] = []
    prev = 0.0
    hits = 0
    for boundary in boundaries:
        idx = int(np.argmin(np.abs(beat_arr - boundary)))
        nearest = float(beat_arr[idx])
        target = nearest if abs(nearest - boundary) <= tolerance else float(boundary)
        if abs(nearest - boundary) <= tolerance:
            hits += 1
        length = target - prev
        if length < min_shot:  # 吸附后太短会像卡帧，放弃这一刀
            length = float(boundary) - prev
            target = float(boundary)
        snapped.append(round(length, 3))
        prev = target

    return snapped, round(hits / len(boundaries), 3)


def build_spans_motion(
    meta,
    events: list[Event],
    *,
    video: Path | None = None,
    sample_fps: float = 6.0,
    pre_max: float = 6.0,
    post_max: float = 4.0,
) -> list[SourceSpan]:
    """用运动强度决定每一波的宽度，而不是固定前后摇。

    锚点仍然是击杀播报（检测可靠），但窗口边界由画面动作量决定：
    动作落下去就收，动作还在就继续。这样才剪得进"打斗"，剪掉"走路"。
    """
    target = Path(video) if video else Path(meta.path)
    points = motion_curve(meta, sample_fps=sample_fps)
    if not points:
        return []
    windows = expand_around_anchors(
        points, [e.timestamp for e in events], pre_max=pre_max, post_max=post_max
    )
    return [SourceSpan(video=target, start=w.start, end=w.end) for w in windows]


def reference_durations(profile: StyleProfile, *, skip_tail: bool = True) -> list[float]:
    """取参考视频的镜头时长序列。

    默认丢掉最后一段：成片的最后一个镜头常被截断（视频结尾没剪干净），
    照搬会让成片以半截镜头收尾。
    """
    durations = list(profile.shot_durations)
    if skip_tail and len(durations) > 2:
        durations = durations[:-1]
    return durations


def render_restyle(
    slices: list[Slice],
    clip_config: ClipConfig,
    out_dir: str | Path,
    *,
    concat: bool = True,
    bgm: Path | None = None,
    game_volume: float = 0.35,
    bgm_volume: float = 0.60,
) -> RestyleResult:
    """按切片列表渲染并拼接；给了 bgm 就把它铺上去。

    参考视频的音乐往往就是成片的灵魂，所以默认会混入（由 CLI 决定传不传）。
    游戏原声压到 0.35：保留技能打击感，又不盖住音乐。
    """
    if not slices:
        raise RestyleError("没有可用的切片：素材总时长可能短于参考视频的单个镜头")

    out_root = Path(out_dir)
    seg_dir = out_root / "segments"
    result = RestyleResult(slices=slices)

    for idx, piece in enumerate(slices):
        plan = ClipPlan(
            event_type="restyle",
            event_time=piece.start,
            start=piece.start,
            end=piece.end,
            label="",
        )
        name = f"seg_{idx:03d}_{piece.start:07.2f}s.mp4"
        path = cut_segment(piece.video, plan, seg_dir / name, clip_config)
        meta = probe(path)
        result.segments.append(
            SegmentResult(
                plan=plan,
                path=path,
                duration=meta.duration_sec,
                has_audio=meta.has_audio,
                source_duration=meta.duration_sec,
            )
        )

    if concat:
        result.output_path = concat_segments(
            [s.path for s in result.segments], out_root / "restyled.mp4"
        )
        if bgm is not None:
            if not bgm.exists():
                raise RestyleError(f"BGM 文件不存在: {bgm}")
            has_game_audio = probe(result.output_path).has_audio
            result.output_path = mix_bgm(
                result.output_path,
                bgm,
                out_root / "restyled_bgm.mp4",
                game_volume=game_volume,
                bgm_volume=bgm_volume,
                has_game_audio=has_game_audio,
            )
        result.total_duration = probe(result.output_path).duration_sec
    else:
        result.total_duration = round(sum(s.duration for s in result.segments), 3)

    return result


def verify(result: RestyleResult, reference_total: float) -> list[str]:
    """校验：时长是否贴合参考、切点误差、音轨是否存在。"""
    problems = clip_verify(
        ClipResult(
            plans=[s.plan for s in result.segments],
            segments=result.segments,
            output_path=result.output_path,
            total_duration=result.total_duration,
        )
    )
    if reference_total > 0 and result.total_duration > 0:
        drift = abs(result.total_duration - reference_total) / reference_total
        if drift > 0.10:
            problems.append(
                f"成片 {result.total_duration:.2f}s 与参考 {reference_total:.2f}s 相差 {drift:.0%}"
                "（超过 10%，可能是素材不够长）"
            )
    return problems
