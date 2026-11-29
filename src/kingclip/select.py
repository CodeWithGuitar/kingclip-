"""素材优先选段：先决定用哪些画面，再决定节奏。

为什么需要这一层
----------------
用户的原话是「成片时长从素材里挑最好的」。而在这一层出现之前，restyle 是反过来的：
参考视频 8 秒 7 个镜头，成片就只能是 8 秒 7 刀——素材里另外 20 秒更精彩的画面全部丢弃。
参考视频 60 秒而素材只有 8 秒好画面时，又会被迫拿差画面凑时长。

正确分工：
- **素材**决定剪哪些、总共多长；
- **参考**只决定一刀多长（节奏密度）、切点踩在哪一拍。

质量分怎么来的（必须说清楚，别当成模型评分）
--------------------------------------------
三个可解释的量，各自归一化后加权：

1. `peak` 动作峰值——单帧最大画面变化，代表"爆发力"；
2. `mean` 平均动作量——代表"持续对抗"，用来压制只闪一下的假高潮；
3. `tier` 事件档次——五杀 > 四杀 > 三杀 > 双杀 > 一血（来自关键词配置）。

这三项都是启发式，**没有人工标注的"好看程度"做监督**，所以不能叫模型评分。
它能保证的是排序可解释、可复现、可调；不能保证和每个人的主观判断一致。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from kingclip.detect.dedupe import Event
from kingclip.motion import expand_around_anchors, motion_curve
from kingclip.restyle import SourceSpan

# 三项权重。峰值最高是因为"高光"本身指的是爆发时刻；
# 平均动作量防止单帧闪烁被判成高光；档次只作为同分时的排序依据。
PEAK_WEIGHT = 0.45
MEAN_WEIGHT = 0.35
TIER_WEIGHT = 0.20

# 短于这个时长的窗口不进入候选：一刀不到 1 秒，观众看不清在打什么。
MIN_CANDIDATE_SEC = 1.0


@dataclass(frozen=True)
class Candidate:
    """一个候选高光窗口，带质量分。"""

    span: SourceSpan
    event_types: tuple[str, ...]
    tier: int
    peak: float
    mean: float
    quality: float = 0.0

    @property
    def duration(self) -> float:
        return self.span.duration

    def as_dict(self) -> dict:
        return {
            "video": self.span.video.name,
            "start": round(self.span.start, 2),
            "duration": self.duration,
            "event_types": list(self.event_types),
            "tier": self.tier,
            "peak": round(self.peak, 2),
            "mean": round(self.mean, 2),
            "quality": round(self.quality, 3),
        }


def _normalize(values: list[float]) -> list[float]:
    """min-max 归一化。全部相等时返回 0.5，避免除零后全变 0 分。"""
    if not values:
        return []
    low, high = min(values), max(values)
    if high - low < 1e-9:
        return [0.5] * len(values)
    return [(v - low) / (high - low) for v in values]


def score_candidates(candidates: list[Candidate]) -> list[Candidate]:
    """给候选窗口打质量分（0~1）。纯函数。"""
    if not candidates:
        return []
    peaks = _normalize([c.peak for c in candidates])
    means = _normalize([c.mean for c in candidates])
    tiers = _normalize([float(c.tier) for c in candidates])
    scored: list[Candidate] = []
    for cand, p, m, t in zip(candidates, peaks, means, tiers, strict=True):
        quality = PEAK_WEIGHT * p + MEAN_WEIGHT * m + TIER_WEIGHT * t
        scored.append(replace(cand, quality=round(quality, 4)))
    return scored


def build_candidates(
    meta,
    events: list[Event],
    *,
    video: Path | None = None,
    sample_fps: float = 6.0,
    pre_max: float = 6.0,
    post_max: float = 4.0,
) -> list[Candidate]:
    """从一段素材里提取候选高光窗口并打分。

    窗口位置由击杀播报决定（检测可靠），宽度由运动曲线决定（动作落下去就收）。
    事件类型与档次按"时间落在窗口内"回填——窗口合并后仍能知道这一波包含哪些击杀。
    """
    if not events:
        return []
    points = motion_curve(meta, sample_fps=sample_fps)
    if not points:
        return []

    windows = expand_around_anchors(
        points, [e.timestamp for e in events], pre_max=pre_max, post_max=post_max
    )
    if not windows:
        return []

    target = Path(video) if video else Path(meta.path)
    raw: list[Candidate] = []
    for win in windows:
        inside = [e for e in events if win.start - 0.01 <= e.timestamp <= win.end + 0.01]
        raw.append(
            Candidate(
                span=SourceSpan(target, win.start, win.end),
                event_types=tuple(sorted({e.event_type for e in inside})),
                tier=max((e.tier for e in inside), default=0),
                peak=win.peak,
                mean=win.score,
            )
        )
    return score_candidates(raw)


def select_best(
    candidates: list[Candidate],
    *,
    max_total: float = 60.0,
    min_duration: float = MIN_CANDIDATE_SEC,
) -> list[Candidate]:
    """在总时长预算内挑质量最高的候选，按时间顺序返回。

    max_total<=0 表示不限预算（完全由素材决定总长）。
    装不下的候选直接跳过——让更短的候选补位，而不是截断它，
    因为截断会把这一波击杀的收尾砍掉。
    """
    usable = [c for c in candidates if c.duration >= min_duration]
    if not usable:
        return []
    # 传进来的候选若没打分（quality 全为 0），按时间顺序挑就是"谁在前面谁上"。
    # 这是静默的错误结果，所以这里补打一次——打分后最高分必为 1.0，不会误判。
    if all(c.quality == 0.0 for c in usable):
        usable = score_candidates(usable)

    ranked = sorted(usable, key=lambda c: (-c.quality, c.span.start))
    chosen: list[Candidate] = []
    total = 0.0
    for cand in ranked:
        if max_total > 0 and total + cand.duration > max_total + 1e-6:
            continue
        chosen.append(cand)
        total += cand.duration
        if max_total > 0 and total >= max_total - 0.5:
            break

    return sorted(chosen, key=lambda c: (str(c.span.video), c.span.start))


def dropped_seconds(candidates: list[Candidate], chosen: list[Candidate]) -> float:
    """没被选中的素材时长，用于如实汇报「丢了什么」。"""
    chosen_keys = {(str(c.span.video), c.span.start) for c in chosen}
    return round(
        sum(c.duration for c in candidates if (str(c.span.video), c.span.start) not in chosen_keys),
        2,
    )
