"""多规格归一：把不同分辨率/帧率/画幅的素材统一成同一个规格，才能拼成一个成片。

为什么是「缩放 + 黑边」而不是「居中裁切」
----------------------------------------
游戏画面的关键信息（击杀播报、技能栏、小地图）分布在四角。居中裁切会把它们切掉，
用户看到的就不是他打的那一局了。所以宁可留黑边，也不裁内容。

为什么不单独做一次转码
----------------------
归一参数直接合进裁剪滤镜链，一次编码完成。多一道转码 = 多一次画质损失 + 多一倍耗时。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass


class ConformError(ValueError):
    """规格无法统一。"""


@dataclass(frozen=True)
class VideoSpec:
    width: int
    height: int
    fps: float

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ConformError(f"分辨率无效: {self.width}x{self.height}")
        if self.fps <= 0:
            raise ConformError(f"帧率无效: {self.fps}")

    @property
    def area(self) -> int:
        return self.width * self.height

    @property
    def aspect(self) -> float:
        return self.width / self.height

    def key(self) -> str:
        return f"{self.width}x{self.height}@{round(self.fps)}"

    def as_dict(self) -> dict:
        return {"width": self.width, "height": self.height, "fps": round(self.fps, 3)}


def _even(value: int) -> int:
    """H.264 要求宽高为偶数。"""
    return value - (value % 2)


def pick_target(specs: Sequence[VideoSpec]) -> VideoSpec:
    """选出群体里的「代表规格」。

    规则（按优先级）：
    1. 分辨率出现次数最多的胜出 —— 多数素材无需缩放，画质损失最小；
    2. 并列时取面积更大的 —— 宁可把小的放大，不把大的缩小；
    3. 帧率取出现次数最多的，并列取较低 —— 30fps 比 60fps 体积小一半，画质感知差异小。
    """
    if not specs:
        raise ConformError("没有可用的素材规格")

    size_counts = Counter((s.width, s.height) for s in specs)
    best_count = max(size_counts.values())
    candidates = [size for size, count in size_counts.items() if count == best_count]
    width, height = max(candidates, key=lambda wh: (wh[0] * wh[1], wh[0]))

    fps_counts = Counter(round(s.fps) for s in specs)
    best_fps_count = max(fps_counts.values())
    fps = min(f for f, count in fps_counts.items() if count == best_fps_count)

    return VideoSpec(width=_even(width), height=_even(height), fps=float(fps))


def needs_conform(specs: Sequence[VideoSpec]) -> bool:
    """所有素材已经一致时不必加滤镜，省一次无谓的缩放。"""
    return len({(s.width, s.height, round(s.fps)) for s in specs}) > 1


def fit_filter(target: VideoSpec, *, pad_color: str = "black") -> str:
    """缩放并居中补边的滤镜链。

    `setsar=1` 不能省：有些录屏带非方形像素比，SAR 不一致会让 concat 拼接失败或画面变形。
    """
    width = _even(target.width)
    height = _even(target.height)
    fps = max(1, round(target.fps))
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color},"
        f"setsar=1,fps={fps}"
    )
