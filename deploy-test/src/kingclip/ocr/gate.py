"""文字门控：用极廉价的方法判断 ROI 里"有没有字"，避免对空白帧跑 OCR。

原理：播报文字有描边/发光，与周围背景存在强烈局部对比；中值滤波近似背景后
取绝对差，高差值像素占比即可作为文字密度的代理指标。单帧约 0.2~1ms。
"""

from __future__ import annotations

import cv2
import numpy as np

DIFF_THRESHOLD = 30


def text_ratio(roi_bgr: np.ndarray, blur_kernel: int = 5) -> float:
    """返回高局部对比像素占比（0~1）。"""
    if roi_bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
    k = blur_kernel if blur_kernel % 2 == 1 else blur_kernel + 1
    k = max(3, k)
    background = cv2.medianBlur(gray, k)
    diff = cv2.absdiff(gray, background)
    return float(np.count_nonzero(diff > DIFF_THRESHOLD)) / float(gray.size)


def has_text(roi_bgr: np.ndarray, min_ratio: float, blur_kernel: int = 5) -> tuple[bool, float]:
    ratio = text_ratio(roi_bgr, blur_kernel)
    return ratio >= min_ratio, ratio
