"""ROI 选取与裁剪。"""

from __future__ import annotations

import cv2
import numpy as np

from kingclip.config import RoiProfile, RoiRect


class ProfileNotFound(LookupError):
    """指定的 ROI 配置不存在。"""


def select_profile(
    profiles: list[RoiProfile], aspect: float, name: str | None = None
) -> RoiProfile:
    """按名称或画幅比例挑选 ROI 配置。"""
    if not profiles:
        raise ProfileNotFound("ROI 配置为空")
    if name:
        for profile in profiles:
            if profile.name == name:
                return profile
        available = ", ".join(p.name for p in profiles)
        raise ProfileNotFound(f"找不到 ROI 配置 {name}，可选: {available}")

    best: RoiProfile | None = None
    best_delta = float("inf")
    for profile in profiles:
        delta = abs(profile.aspect_ratio - aspect)
        if delta <= profile.aspect_tolerance and delta < best_delta:
            best, best_delta = profile, delta
    return best or profiles[0]


def crop_roi(image: np.ndarray, rect: RoiRect) -> np.ndarray:
    height, width = image.shape[:2]
    x1, y1, x2, y2 = rect.to_pixels(width, height)
    return image[y1:y2, x1:x2]


def draw_roi_box(image: np.ndarray, rect: RoiRect, color=(0, 200, 255)) -> np.ndarray:
    height, width = image.shape[:2]
    x1, y1, x2, y2 = rect.to_pixels(width, height)
    canvas = image.copy()
    cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 3)
    return canvas


def upscale_for_preview(roi: np.ndarray, min_width: int = 640) -> np.ndarray:
    """预览用：ROI 通常很扁很小，放大后才能肉眼判断是否框对。"""
    if roi.shape[1] >= min_width:
        return roi
    scale = min_width / roi.shape[1]
    return cv2.resize(
        roi, (min_width, max(1, int(roi.shape[0] * scale))), interpolation=cv2.INTER_NEAREST
    )


def imwrite_unicode(path, image: np.ndarray, quality: int = 90) -> bool:
    """写图到磁盘，支持中文路径。

    cv2.imwrite 在 Windows 下遇到非 ASCII 路径会**静默失败**（返回 False 不抛错），
    用户目录包含中文时会导致截图全部丢失，因此统一走 imencode + 字节写入。
    """
    from pathlib import Path

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    ok, buffer = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        return False
    target.write_bytes(buffer.tobytes())
    return True


def imread_unicode(path) -> np.ndarray | None:
    """读图，支持中文路径。

    cv2.imread 用 ANSI 路径打开文件，非 ASCII 路径直接返回 None（同样不抛错）。
    改用 np.fromfile + cv2.imdecode 绕开文件系统编码问题。
    """
    from pathlib import Path

    target = Path(path)
    if not target.exists():
        return None
    try:
        buffer = np.fromfile(str(target), dtype=np.uint8)
    except OSError:
        return None
    if buffer.size == 0:
        return None
    return cv2.imdecode(buffer, cv2.IMREAD_COLOR)
