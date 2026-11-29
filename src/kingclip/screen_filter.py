"""过滤复活/观战界面：击杀后玩家死亡时画面会切到灰色英雄列表 + 倒计时。

为什么需要
----------
观战素材里每次击杀都可能伴随死亡回放面板。它有两个特征：
1. 画面整体被压暗（实测灰度均值 41，正常游戏 67）；
2. 可量化颜色数显著减少（实测 1500~1700，正常游戏 3000+）。

只靠亮度会误伤暗色地图/夜战，所以要求两个条件同时满足。
实测全片 1449 帧命中 56 帧（3.9%），抽帧核对 10/10 正确。
只做检测，不做"补帧"——剔除总比用假画面填充安全。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from kingclip.video.probe import VideoMeta
from kingclip.video.sampler import iter_frames

DEFAULT_MAX_GRAY = 52.0
DEFAULT_MAX_COLORS = 2100
# 下限：复活界面虽然颜色少，但仍有英雄头像/文字/边框，实测 1500~1700。
# 合成测试素材是纯色块+文字，只有 5~12 色；没有下限会把它误判成灰屏。
DEFAULT_MIN_COLORS = 300
COLOR_GRID = 8  # 量化步长：把 BGR 值除以它再数唯一颜色


@dataclass(frozen=True)
class ScreenMark:
    timestamp: float
    gray: float
    colors: int

    def as_dict(self) -> dict:
        return {
            "timestamp": round(self.timestamp, 2),
            "gray": round(self.gray, 1),
            "colors": self.colors,
        }


def screen_features(image: np.ndarray) -> tuple[float, int]:
    """返回 (灰度均值, 量化颜色数)。纯函数。"""
    if image.size == 0:
        return 0.0, 0
    gray = float(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).mean())
    quantized = image[::COLOR_GRID, ::COLOR_GRID] // COLOR_GRID
    colors = len(np.unique(quantized.reshape(-1, 3), axis=0))
    return round(gray, 2), colors


def looks_like_death(
    gray: float,
    colors: int,
    *,
    max_gray: float = DEFAULT_MAX_GRAY,
    max_colors: int = DEFAULT_MAX_COLORS,
    min_colors: int = DEFAULT_MIN_COLORS,
) -> bool:
    """纯判据：灰度低、颜色数落在中间区间才算死亡界面。"""
    return gray < max_gray and min_colors <= colors < max_colors


def is_death_screen(
    image: np.ndarray,
    *,
    max_gray: float = DEFAULT_MAX_GRAY,
    max_colors: int = DEFAULT_MAX_COLORS,
    min_colors: int = DEFAULT_MIN_COLORS,
) -> bool:
    """判断单帧是不是复活/观战界面。纯函数。"""
    gray, colors = screen_features(image)
    return looks_like_death(
        gray, colors, max_gray=max_gray, max_colors=max_colors, min_colors=min_colors
    )


def scan_death_frames(
    meta: VideoMeta,
    *,
    fps: float = 2.0,
    max_gray: float = DEFAULT_MAX_GRAY,
    max_colors: int = DEFAULT_MAX_COLORS,
    min_colors: int = DEFAULT_MIN_COLORS,
) -> list[ScreenMark]:
    """扫描整段视频，返回死亡界面帧的时刻与特征。"""
    marks: list[ScreenMark] = []
    for frame in iter_frames(meta, fps=fps):
        gray, colors = screen_features(frame.image)
        if gray < max_gray and min_colors <= colors < max_colors:
            marks.append(ScreenMark(round(frame.timestamp, 3), gray, colors))
    return marks
