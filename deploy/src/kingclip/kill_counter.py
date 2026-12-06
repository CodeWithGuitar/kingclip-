"""个人击杀计数锚点：读右上角小剑旁边的数字。

和 scoreboard 的区别（很重要）
------------------------------
- `scoreboard.py` 读顶部 `N vs M` **团队比分**，两侧都会涨；
- 本模块读 HUD 里 `⚔ N / ☠ N / ✋ N` 那一排的**第一个数字**（小剑旁的击杀数），
  只属于当前玩家/当前视角，每次自己击杀 +1。

用户明确要的是后者：以这个数字的变化时刻为锚点，向左/右各截一段时长。
之前误把团队比分差当"击杀数"去做评分权重，那是两回事。

**这个数字的语义（2026-11-29 交叉验证确认）**
----------------------------------------------
它统计的是**我方这一边的击杀**，不是全场。同一段 12 分钟素材实测：

| 时刻 | 比分 | 剑旁数字 |
| --- | --- | --- |
| 300s | 5vs0 | 2 |
| 450s | 10vs2 | 4 |
| 600s | 16vs5 | 6 |
| 700s | 21vs6 | 8 |

比分左侧 5→10→16→21 涨得比剑快，是因为那里面含**对方**的击杀。
31 次比分变化中，7 次与我方剑计数同步（121.5/307.5/337.5/520.5/593/652/678.5），
其余 24 次是对方击杀——所以剑计数封顶在 8 是正确的，不是漏读。

ROI 定位（1920x1080 实测，2026-11-29）
-------------------------------------
整排刻度：小剑 x1425~1450、击杀数 x1448~1486、骷髅 x1490~1520。
数字只有约 38x42 像素，必须放大 10 倍再 OCR；`use_det=False` 把小块当一行识别，
实测 9/9 读对、置信度 0.98~1.0。换成检测层反而会被剑形图标干扰。

限制
----
- 只知道"自己杀了人"，不知道杀的是谁、是不是连杀；
- 数字从 9 变 10 会变两位，OCR 仍可读，但要做单调性约束防止误读；
- 观战面板/回放遮住 HUD 时会漏读，靠单调性 + 峰值去抖过滤。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from kingclip.config import OcrConfig
from kingclip.detect.dedupe import Event
from kingclip.ocr.engine import RapidOcrEngine
from kingclip.video.probe import VideoMeta
from kingclip.video.sampler import iter_frames

# 小剑右边那个击杀数（归一化到 1920x1080）
DEFAULT_KILL_RECT = (1448 / 1920, 128 / 1080, 38 / 1920, 42 / 1080)
UPSCALE = 10
MAX_JUMP = 3  # 一次最多连续 +3（团战里三杀），超过判误读


class KillCounterError(RuntimeError):
    """击杀计数读不出来或整段没有变化。"""


@dataclass(frozen=True)
class KillRect:
    x: float
    y: float
    w: float
    h: float

    def pixel_bounds(self, width: int, height: int) -> tuple[int, int, int, int]:
        """把归一化 ROI 转成 FFmpeg/OpenCV 共用的像素边界。"""
        x1 = max(0, int(width * self.x))
        y1 = max(0, int(height * self.y))
        x2 = min(width, int(width * (self.x + self.w)))
        y2 = min(height, int(height * (self.y + self.h)))
        if x2 <= x1 or y2 <= y1:
            raise ValueError("击杀计数 ROI 超出视频画面范围")
        return x1, y1, x2 - x1, y2 - y1

    def crop(self, image: np.ndarray) -> np.ndarray:
        height, width = image.shape[:2]
        x, y, crop_width, crop_height = self.pixel_bounds(width, height)
        return image[y:y + crop_height, x:x + crop_width]


@dataclass(frozen=True)
class KillMoment:
    """个人击杀计数变化；multi-count 跳变只记录一个不确定区间。"""

    timestamp: float
    count: int
    change_count: int = 1
    uncertain_start: float | None = None
    uncertain_end: float | None = None
    needs_review: bool = False

    def as_dict(self) -> dict:
        data = {
            "timestamp": round(self.timestamp, 2),
            "count": self.count,
            "change_count": self.change_count,
            "needs_review": self.needs_review,
        }
        if self.uncertain_start is not None:
            data["uncertain_start"] = round(self.uncertain_start, 2)
        if self.uncertain_end is not None:
            data["uncertain_end"] = round(self.uncertain_end, 2)
        return data


@dataclass(frozen=True)
class KillCounterScan:
    rect: KillRect
    moments: list[KillMoment]
    frames: int
    reads: int
    ocr_calls: int = 0
    skipped_frames: int = 0

    @property
    def read_ratio(self) -> float:
        # reads 是真正 OCR 成功次数；旧版构造方式没有 ocr_calls，兼容按 frames 计算。
        attempts = self.ocr_calls or self.frames
        return round(self.reads / attempts, 3) if attempts else 0.0

    def as_dict(self) -> dict:
        return {
            "rect": {"x": round(self.rect.x, 5), "y": round(self.rect.y, 5),
                     "w": round(self.rect.w, 5), "h": round(self.rect.h, 5)},
            "frames": self.frames,
            "reads": self.reads,
            "ocr_calls": self.ocr_calls or self.frames,
            "skipped_frames": self.skipped_frames,
            "read_ratio": self.read_ratio,
            "kill_count": sum(moment.change_count for moment in self.moments),
            "kills": [m.as_dict() for m in self.moments],
        }


def parse_kill_count(text: str) -> int | None:
    """从 OCR 文本里取击杀数。纯函数。只接受 1~2 位数字。"""
    if not text:
        return None
    cleaned = re.sub(r"\s+", "", text)
    # In this digits-only HUD crop, OCR commonly mistakes the zero glyph for O.
    normalized = cleaned.translate(str.maketrans({"O": "0", "o": "0"}))
    match = re.search(r"\d{1,2}", normalized)
    return int(match.group()) if match else None


def read_kill_count(
    engine: RapidOcrEngine, image: np.ndarray, rect: KillRect
) -> int | None:
    """从完整画面读取击杀数；数字太小，必须放大后再交给 OCR。"""
    return read_kill_count_crop(engine, rect.crop(image))


def read_kill_count_crop(engine: RapidOcrEngine, crop: np.ndarray) -> int | None:
    """直接读取已经裁好的击杀数字 ROI，避免重复裁整张画面。"""
    if crop.size == 0:
        return None
    big = cv2.resize(crop, None, fx=UPSCALE, fy=UPSCALE, interpolation=cv2.INTER_CUBIC)
    result = engine.recognize(big)
    for item in result.items:
        value = parse_kill_count(item.text)
        if value is not None:
            return value
    return None


def diff_counts(
    readings: list[tuple[float, int | None]],
    *,
    max_jump: int = MAX_JUMP,
) -> list[KillMoment]:
    """从 `(时间戳, 击杀数或 None)` 序列里提取递增时刻。纯函数。

    单调性约束：击杀数只增不减；回退（回放拖动/误读）重置基线但不回退峰值。
    一次读取中涨多个人头时保留真实时间区间，不伪造每颗击杀的精确时刻。
    """
    moments: list[KillMoment] = []
    prev: tuple[int, float] | None = None
    peak: int | None = None
    for ts, value in readings:
        if value is None:
            continue
        if prev is None:
            prev, peak = (value, ts), value
            continue
        assert peak is not None
        if value < peak:
            prev = (value, ts)
            continue
        delta = value - peak
        if delta == 0:
            prev = (value, ts)
            continue
        if delta > max_jump:
            prev = (value, ts)  # 误读，峰值不动
            continue
        prev_t = prev[1]
        if delta == 1:
            moments.append(KillMoment(ts, value))
        else:
            moments.append(
                KillMoment(
                    timestamp=round((prev_t + ts) / 2.0, 2),
                    count=value,
                    change_count=delta,
                    uncertain_start=prev_t,
                    uncertain_end=ts,
                    needs_review=True,
                )
            )
        peak = value
        prev = (value, ts)
    return moments


# 仅当击杀数字 ROI 发生明显变化时才调用 OCR；同时定期全量复查，防止门控漏掉变化。
OCR_HEARTBEAT_SEC = 2.0
ROI_DIFF_MEAN_THRESHOLD = 1.0
ROI_DIFF_PIXEL_THRESHOLD = 14
ROI_DIFF_RATIO_THRESHOLD = 0.02


def _roi_changed(previous: np.ndarray | None, current: np.ndarray) -> bool:
    """廉价判断小 HUD 区域是否变化；保守阈值优先避免漏掉数字更新。"""
    if previous is None or previous.shape != current.shape:
        return True
    prev_gray = cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY)
    curr_gray = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    prev_gray = cv2.GaussianBlur(prev_gray, (3, 3), 0)
    curr_gray = cv2.GaussianBlur(curr_gray, (3, 3), 0)
    delta = cv2.absdiff(prev_gray, curr_gray)
    mean_diff = float(np.mean(delta))
    changed_ratio = float(np.count_nonzero(delta >= ROI_DIFF_PIXEL_THRESHOLD)) / float(delta.size)
    return mean_diff >= ROI_DIFF_MEAN_THRESHOLD or changed_ratio >= ROI_DIFF_RATIO_THRESHOLD


def scan_kill_counter(
    meta: VideoMeta,
    *,
    fps: float = 2.0,
    rect: KillRect | None = None,
    engine: RapidOcrEngine | None = None,
    max_frames: int = 0,
    min_read_ratio: float = 0.5,
) -> KillCounterScan:
    """扫描整段视频。先在 FFmpeg 内裁 HUD，再以变化门控减少重复 OCR。"""
    ocr = engine or RapidOcrEngine(OcrConfig(limit_side_len=320, use_det=False))
    ocr.warmup()
    box = rect or KillRect(*DEFAULT_KILL_RECT)
    width, height = meta.display_size
    crop_rect = box.pixel_bounds(width, height)
    # iter_frames 返回的已经是 HUD ROI，不再是完整视频帧。
    roi_rect = KillRect(0.0, 0.0, 1.0, 1.0)
    frames = 0
    reads = 0
    ocr_calls = 0
    skipped_frames = 0
    last_value: int | None = None
    last_crop: np.ndarray | None = None
    last_ocr_timestamp: float | None = None
    retry_candidate = False

    def readings():
        nonlocal frames, reads, ocr_calls, skipped_frames
        nonlocal last_value, last_crop, last_ocr_timestamp, retry_candidate
        for frame in iter_frames(
            meta, fps=fps, max_frames=max_frames, crop_rect=crop_rect
        ):
            frames += 1
            changed = last_crop is not None and _roi_changed(last_crop, frame.image)
            retry_now = retry_candidate
            heartbeat_due = (
                last_ocr_timestamp is None
                or frame.timestamp - last_ocr_timestamp >= OCR_HEARTBEAT_SEC
            )
            should_ocr = last_value is None or changed or retry_now or heartbeat_due

            if should_ocr:
                value = read_kill_count(ocr, frame.image, roi_rect)
                ocr_calls += 1
                last_ocr_timestamp = frame.timestamp
                if value is not None:
                    reads += 1
                    last_value = value
                    # 变化后的下一帧再确认一次，防止数字动画/短暂模糊造成误读。
                    retry_candidate = changed
                    if retry_now and not changed:
                        retry_candidate = False
                else:
                    retry_candidate = changed or retry_now
                effective_value = last_value
            else:
                skipped_frames += 1
                effective_value = last_value

            yield frame.timestamp, effective_value
            last_crop = frame.image

    moments = diff_counts(list(readings()))
    read_ratio = reads / ocr_calls if ocr_calls else 0.0
    if frames and read_ratio < min_read_ratio:
        rect_detail = ", ".join(f"{value:.4f}" for value in (box.x, box.y, box.w, box.h))
        raise KillCounterError(
            f"个人击杀计数 OCR 读取率只有 {read_ratio:.0%}（{reads}/{ocr_calls} 次识别）。"
            f"扫描框是右上角小剑旁的个人计数区域（归一化 ROI x,y,w,h={rect_detail}）；"
            "这表示该框中的数字未能可靠读出，不是视频格式错误。"
            "请核对录屏中的 HUD 位置、画面比例和数字清晰度。"
        )
    if not moments:
        raise KillCounterError(
            f"已能读取个人击杀计数，但扫描期间未检测到计数变化"
            f"（OCR 读取率 {read_ratio:.0%}，识别 {reads}/{ocr_calls} 次）；"
            "没有可用的击杀时刻。请确认计数在这段录屏中确实增长。"
        )
    return KillCounterScan(
        rect=box, moments=moments, frames=frames, reads=reads,
        ocr_calls=ocr_calls, skipped_frames=skipped_frames,
    )


def moments_to_events(moments: list[KillMoment]) -> list[Event]:
    """转成统一 Event，让下游选段/预算无需改动。"""
    return [
        Event(
            timestamp=m.timestamp,
            event_type="kill",
            label=(
                f"个人击杀计数 K{m.count}"
                if m.change_count == 1
                else f"个人击杀计数变化 +{m.change_count}"
            ),
            tier=1,
            confidence=0.95,
            raw_text=(
                f"K{m.count}" if m.change_count == 1
                else f"K{m.count} (+{m.change_count} in uncertain interval)"
            ),
            frame_index=int(m.timestamp * 30),
            end_timestamp=(
                m.uncertain_end if m.uncertain_end is not None else m.timestamp
            ),
            needs_review=m.needs_review,
            anchor_source="kills",
            change_count=m.change_count,
            uncertain_start=m.uncertain_start,
            uncertain_end=m.uncertain_end,
        )
        for m in moments
    ]


def load_moments(path: str | Path) -> list[KillMoment]:
    """从 `kingclip kills --save` 的 JSON 读回击杀时刻。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        KillMoment(
            timestamp=float(m["timestamp"]),
            count=int(m["count"]),
            change_count=int(m.get("change_count", 1)),
            uncertain_start=(
                float(m["uncertain_start"]) if m.get("uncertain_start") is not None else None
            ),
            uncertain_end=(
                float(m["uncertain_end"]) if m.get("uncertain_end") is not None else None
            ),
            needs_review=bool(m.get("needs_review", False)),
        )
        for m in raw.get("kills", [])
    ]
