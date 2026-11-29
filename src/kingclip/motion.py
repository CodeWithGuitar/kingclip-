"""用画面运动强度找「真正在打」的片段。

为什么不再用固定前后摇
----------------------
之前是「播报时间点前 12 秒、后 8 秒」。一局打斗可能只有 5 秒，
剩下 15 秒全是走路、清兵、看地图——这就是「该剪的没剪、不该剪的剪进去了」。

运动强度怎么算
--------------
两路特征取加权：
1. 相邻帧的平均绝对差（整体动作量）
2. 显著变化像素的占比（爆发性动作，如技能释放、多人混战）

都做 z-score 后加权，再滑动平滑。只用灰度缩略图，10 分钟的录屏也只花几十秒。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from kingclip.video.probe import VideoMeta
from kingclip.video.sampler import iter_frames

# 采样帧率：6 FPS 足够捕捉战斗开始/结束，又不会太慢
DEFAULT_SAMPLE_FPS = 6.0
THUMB = (64, 36)
# 变化幅度超过这个值算「显著变化」
SIGNIFICANT_DIFF = 25.0


@dataclass(frozen=True)
class MotionPoint:
    timestamp: float
    score: float


@dataclass(frozen=True)
class HighlightWindow:
    start: float
    end: float
    score: float
    peak: float

    @property
    def duration(self) -> float:
        return round(self.end - self.start, 3)

    def as_dict(self) -> dict:
        return {
            "start": round(self.start, 2),
            "end": round(self.end, 2),
            "duration": self.duration,
            "score": round(self.score, 3),
            "peak": round(self.peak, 3),
        }


def _zscore(values: np.ndarray) -> np.ndarray:
    std = float(values.std())
    if std < 1e-6:
        return np.zeros_like(values)
    return (values - float(values.mean())) / std


def motion_curve(
    meta: VideoMeta, *, sample_fps: float = DEFAULT_SAMPLE_FPS
) -> list[MotionPoint]:
    """返回逐帧的运动强度曲线（已标准化到 0~1）。"""
    prev: np.ndarray | None = None
    diffs: list[float] = []
    changed: list[float] = []
    stamps: list[float] = []

    for frame in iter_frames(meta, fps=sample_fps):
        thumb = cv2.resize(frame.image, THUMB, interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY).astype(np.float32)
        if prev is not None:
            delta = np.abs(gray - prev)
            diffs.append(float(delta.mean()))
            changed.append(float((delta > SIGNIFICANT_DIFF).mean()))
            stamps.append(frame.timestamp)
        prev = gray

    if not diffs:
        return []

    d = _zscore(np.asarray(diffs, dtype=np.float32))
    c = _zscore(np.asarray(changed, dtype=np.float32))
    raw = 0.6 * d + 0.4 * c

    # 滑动平均：避免单帧噪声把窗口切碎
    kernel = np.ones(3, dtype=np.float32) / 3.0
    smooth = np.convolve(raw, kernel, mode="same")

    lo, hi = float(smooth.min()), float(smooth.max())
    span = hi - lo
    normalized = (smooth - lo) / span if span > 1e-6 else np.zeros_like(smooth)
    return [
        MotionPoint(timestamp=round(t, 3), score=round(float(s), 4))
        for t, s in zip(stamps, normalized, strict=True)
    ]


def pick_windows(
    points: list[MotionPoint],
    *,
    percentile: float = 70.0,
    min_duration: float = 1.5,
    max_gap: float = 1.0,
    max_total: float = 0.0,
) -> list[HighlightWindow]:
    """从运动曲线里挑出高光区间。纯函数。

    - 高于分位阈值的连续段才算候选；
    - 间隔小于 max_gap 的相邻段合并（一次团战中间会有短暂平静）；
    - 太短的丢掉；
    - max_total>0 时按平均强度从高到低累加，直到达到目标总时长。
    """
    if not points:
        return []

    scores = np.array([p.score for p in points], dtype=np.float32)
    times = np.array([p.timestamp for p in points], dtype=np.float32)
    # 纯分位数在"少数帧很亮、多数帧很暗"时会失效（p70 落在暗区，等于全选）；
    # 纯"中位数+系数×峰值"在真实素材上又过严（一段窗口都挑不出来）。
    # 取两者较大值：分位数保证常规场景，均值兜住双峰分布。
    threshold = max(float(np.percentile(scores, percentile)), float(scores.mean()))

    mask = scores >= threshold
    if not mask.any():
        return []

    period = float(np.median(np.diff(times))) if len(times) > 1 else 0.5

    windows: list[HighlightWindow] = []
    start_idx: int | None = None
    last_idx = -1
    for idx, flag in enumerate(mask):
        if flag:
            if start_idx is None:
                start_idx = idx
            last_idx = idx
        elif start_idx is not None and (idx - last_idx) * period > max_gap:
            windows.append(_make_window(times, scores, start_idx, last_idx, period))
            start_idx = None
    if start_idx is not None:
        windows.append(_make_window(times, scores, start_idx, last_idx, period))

    windows = [w for w in windows if w.duration >= min_duration]
    windows.sort(key=lambda w: w.score, reverse=True)

    if max_total > 0:
        kept: list[HighlightWindow] = []
        total = 0.0
        for w in windows:
            remaining = max_total - total
            if remaining <= min_duration:
                break
            if w.duration <= remaining + 1e-6:
                kept.append(w)
                total += w.duration
            else:
                # 最后一段按剩余预算截断，而不是整段丢掉
                kept.append(HighlightWindow(w.start, round(w.start + remaining, 3), w.score, w.peak))
                total = max_total
                break
        windows = kept

    return sorted(windows, key=lambda w: w.start)


def _make_window(
    times: np.ndarray, scores: np.ndarray, start_idx: int, end_idx: int, period: float
) -> HighlightWindow:
    segment = scores[start_idx:end_idx + 1]
    return HighlightWindow(
        start=round(float(times[start_idx]), 3),
        # 末尾补一个采样周期，否则窗口会比实际少一帧
        end=round(float(times[end_idx]) + period, 3),
        score=round(float(segment.mean()), 4),
        peak=round(float(segment.max()), 4),
    )


def trim_quiet_edges(
    points: list[MotionPoint],
    window: HighlightWindow,
    anchors: list[float],
    *,
    trim_ratio: float = 0.5,
    min_duration: float = 2.5,
    guard: float = 0.5,
) -> HighlightWindow:
    """裁掉窗口两端的平静段，但保住锚点和最短时长。纯函数。

    为什么要二次筛
    --------------
    `expand_around_anchors` 用的 `rise_ratio=0.35` 是扫出来的折中值：
    调到 0.45 会把窗口压到 2.2s（剪不出动作），0.25 又等于没筛。
    问题是它仍然放行「动作已衰减但没跌破 0.35」的边缘帧，
    加上 `min_duration` 向两侧补足，成片里就会出现走路/清兵的尾巴。

    所以这里**不动已验证的扩展阈值**，只在窗口内部做一次更严格的收边：
    以窗口自身峰值为参照，两端连续低于 `peak × trim_ratio` 的帧被裁掉。
    两条硬约束：
    1. 锚点前后 `guard` 秒内不许裁——击杀时刻是核心，不能切掉；
    2. 裁完不能短于 `min_duration`——太短的镜头观众看不清。

    两条都满足不了时返回原窗口（宁可留尾巴，也不能切掉击杀）。
    """
    if not points or trim_ratio <= 0 or trim_ratio >= 1.0:
        return window
    times = np.asarray([p.timestamp for p in points], dtype=np.float32)
    scores = np.asarray([p.score for p in points], dtype=np.float32)
    period = float(np.median(np.diff(times))) if len(times) > 1 else 0.5

    lo = int(np.searchsorted(times, window.start, side="left"))
    hi = int(np.searchsorted(times, window.end, side="right"))
    if hi - lo < 3:
        return window

    seg = scores[lo:hi]
    peak = float(seg.max())
    floor = peak * trim_ratio
    if floor <= 0:
        return window

    # 锚点必须留住；没有锚点时退化成窗口中心（调用方一般都会给）
    if anchors:
        keep_from = float(min(anchors)) - guard
        keep_to = float(max(anchors)) + guard
    else:
        mid = (window.start + window.end) / 2.0
        keep_from = keep_to = mid

    new_lo = lo
    while new_lo < hi - 1 and scores[new_lo] < floor and times[new_lo] < keep_from:
        new_lo += 1
    new_hi = hi - 1
    while new_hi > new_lo and scores[new_hi] < floor and times[new_hi] > keep_to:
        new_hi -= 1

    duration = float(times[new_hi]) - float(times[new_lo]) + period
    if duration < min_duration:
        # 对称往回扩；扩不满就放弃裁剪，避免切掉击杀
        steps = int(np.ceil((min_duration - duration) / (2.0 * period)))
        new_lo = max(lo, new_lo - steps)
        new_hi = min(hi - 1, new_hi + steps)
        if float(times[new_hi]) - float(times[new_lo]) + period < min_duration:
            return window

    if new_lo == lo and new_hi == hi - 1:
        return window

    kept = scores[new_lo:new_hi + 1]
    return HighlightWindow(
        start=round(float(times[new_lo]), 3),
        end=round(float(times[new_hi]) + period, 3),
        score=round(float(kept.mean()), 4),
        peak=round(float(kept.max()), 4),
    )


def expand_around_anchors(
    points: list[MotionPoint],
    anchors: list[float],
    *,
    pre_max: float = 6.0,
    post_max: float = 4.0,
    rise_ratio: float = 0.35,
    min_duration: float = 2.5,
    trim_ratio: float = 0.5,
) -> list[HighlightWindow]:
    """以击杀时刻为锚点，用运动曲线决定这一波的起止。纯函数。

    为什么必须混合：
    只靠运动强度分不开「走路」和「打斗」——角色一直在动，帧差差不多（实测 3/6 命中）。
    只靠固定窗口又会把走路剪进去。所以：**播报定位置，运动定宽度**。

    做法：从锚点向前/向后走，直到运动强度跌破「本次峰值 × rise_ratio」，
    并受 pre_max / post_max 约束。rise_ratio 默认 0.35：
    实测 0.25 会纳入一半素材（等于没筛），0.55 又只剩 1 秒（剪不出动作）。

    生成窗口后再用 `trim_ratio` 做一次内部收边，去掉边缘残留的平静帧
    （改动阈值会破坏上面已验证的 0.35，所以两次筛分开）。
    `trim_ratio=0` 可关掉收边，行为与旧版完全一致。
    """
    if not points or not anchors:
        return []

    times = np.array([p.timestamp for p in points], dtype=np.float32)
    scores = np.array([p.score for p in points], dtype=np.float32)
    period = float(np.median(np.diff(times))) if len(times) > 1 else 0.5

    windows: list[HighlightWindow] = []
    for anchor in anchors:
        center = int(np.argmin(np.abs(times - anchor)))
        # 以锚点附近 ±1.5s 的峰值作为这一波的参照强度
        lo = int(np.searchsorted(times, anchor - 1.5, side="left"))
        hi = int(np.searchsorted(times, anchor + 1.5, side="right"))
        peak = float(scores[lo:hi].max()) if hi > lo else float(scores[center])
        floor = peak * rise_ratio

        start_idx = center
        limit = int(np.searchsorted(times, anchor - pre_max, side="left"))
        while start_idx > limit and scores[start_idx - 1] >= floor:
            start_idx -= 1

        end_idx = center
        limit = int(np.searchsorted(times, anchor + post_max, side="right")) - 1
        while end_idx < limit and scores[end_idx + 1] >= floor:
            end_idx += 1

        win = _make_window(times, scores, start_idx, end_idx, period)
        if win.duration < min_duration:
            # 太短的动作片观众看不清，向两侧对称补足
            deficit = (min_duration - win.duration) / 2
            win = HighlightWindow(
                start=round(max(0.0, win.start - deficit), 3),
                end=round(win.end + deficit, 3),
                score=win.score,
                peak=win.peak,
            )
        if trim_ratio > 0:
            # 收边时只认落在本窗口里的锚点；merge 前每个窗口通常只有一个。
            inside = [a for a in anchors if win.start - 0.01 <= a <= win.end + 0.01]
            win = trim_quiet_edges(
                points, win, inside, trim_ratio=trim_ratio, min_duration=min_duration
            )
        windows.append(win)

    return merge_windows(windows)


def merge_windows(windows: list[HighlightWindow], *, gap: float = 0.4) -> list[HighlightWindow]:
    """合并重叠或几乎相接的窗口，避免同一波战斗出两段。"""
    if not windows:
        return []
    ordered = sorted(windows, key=lambda w: w.start)
    merged: list[HighlightWindow] = [ordered[0]]
    for win in ordered[1:]:
        last = merged[-1]
        if win.start <= last.end + gap:
            merged[-1] = HighlightWindow(
                start=last.start,
                end=max(last.end, win.end),
                score=round((last.score + win.score) / 2, 4),
                peak=max(last.peak, win.peak),
            )
        else:
            merged.append(win)
    return merged


def analyze_motion(
    meta: VideoMeta,
    *,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
    percentile: float = 70.0,
    min_duration: float = 1.5,
    max_gap: float = 1.0,
    max_total: float = 0.0,
) -> list[HighlightWindow]:
    """一步到位：算曲线 + 挑区间。"""
    points = motion_curve(meta, sample_fps=sample_fps)
    return pick_windows(
        points,
        percentile=percentile,
        min_duration=min_duration,
        max_gap=max_gap,
        max_total=max_total,
    )
