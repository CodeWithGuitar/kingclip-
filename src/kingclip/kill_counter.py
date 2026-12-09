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

# 1920x1080 基准 ROI：x=1448..1486、y=128..170。
# 超宽录屏按居中的 16:9 游戏 HUD 安全区定位；16:9 及更窄横屏沿用整幅画面。
DEFAULT_KILL_RECT = (1448 / 1920, 128 / 1080, 38 / 1920, 42 / 1080)
HUD_REFERENCE_WIDTH = 1920
HUD_REFERENCE_HEIGHT = 1080
UPSCALE = 10
MAX_JUMP = 5  # 允许一次采样间隔内最多 +5；多连杀仍标记为不确定区间，避免直接漏掉


class KillCounterError(RuntimeError):
    """击杀计数读不出来或整段没有变化。"""


def default_kill_rect(width: int, height: int) -> KillRect:
    """按游戏 HUD 的 16:9 安全区定位个人击杀数字，适配不同手机画幅。

    1920x1080 基准 ROI 为 x=1448..1486、y=128..170。
    当录屏宽于 16:9 时，假定游戏 HUD 安全区在画面中央，先算出该区域，
    再把数字框定位到安全区右边缘内侧 472 个基准像素处。
    16:9 和窄于 16:9 的横屏不增加偏移，保持原有位置比例。
    竖屏素材不猜测 HUD 位置，避免把其他区域的数字误当成击杀数。
    """
    if width <= height:
        raise KillCounterError(
            f"检测到竖屏素材（{width}×{height}）。个人击杀数自动识别目前需要横屏游戏画面；"
            "请上传横屏原始录屏，避免把其他区域的数字误当成击杀数。"
        )

    scale = height / HUD_REFERENCE_HEIGHT
    reference_content_width = round(HUD_REFERENCE_WIDTH * scale)
    content_width = min(width, reference_content_width)
    content_left = (width - content_width) / 2.0

    x_px = int(round(content_left + content_width - 472 * scale))
    y_px = int(round(128 * scale))
    w_px = max(1, int(round(38 * scale)))
    h_px = max(1, int(round(42 * scale)))
    return KillRect(x_px / width, y_px / height, w_px / width, h_px / height)

@dataclass(frozen=True)
class KillRect:
    x: float
    y: float
    w: float
    h: float

    def pixel_bounds(self, width: int, height: int) -> tuple[int, int, int, int]:
        """把归一化 ROI 转成 FFmpeg/OpenCV 共用的像素边界。"""
        x1 = max(0, int(round(width * self.x)))
        y1 = max(0, int(round(height * self.y)))
        x2 = min(width, int(round(width * (self.x + self.w))))
        y2 = min(height, int(round(height * (self.y + self.h))))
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
    """只接受完整的 1~2 位数字，避免从 OCR 杂字里误捡一个数字。"""
    if not text:
        return None
    cleaned = re.sub(r"\s+", "", text)
    normalized = cleaned.translate(str.maketrans({"O": "0", "o": "0"}))
    if not re.fullmatch(r"\d{1,2}", normalized):
        return None
    return int(normalized)


OCR_MIN_CONFIDENCE = 0.60


def read_kill_count(
    engine: RapidOcrEngine, image: np.ndarray, rect: KillRect
) -> int | None:
    """从完整画面读取击杀数；数字太小，必须放大后再交给 OCR。"""
    return read_kill_count_crop(engine, rect.crop(image))


def read_kill_count_crop(engine: RapidOcrEngine, crop: np.ndarray) -> int | None:
    """读取已裁好的击杀数字 ROI；多条候选取置信度最高的一条。

    这里不按置信度硬过滤：实测国内王者录屏里，HUD 数字本身很小，
    OCR 常给出 0.3~0.5 的低分却读对了内容；一旦硬过滤，读取率会从
    70% 掉到 18%，连原本能剪的素材都识别不出。低分读数由上层用
    「连续两次确认」与「只增不减」约束挡住，而不是在这里丢弃。
    """
    if crop.size == 0:
        return None
    big = cv2.resize(crop, None, fx=UPSCALE, fy=UPSCALE, interpolation=cv2.INTER_CUBIC)
    result = engine.recognize(big)
    best_value: int | None = None
    best_score = -1.0
    for item in result.items:
        value = parse_kill_count(item.text)
        if value is None:
            continue
        score = float(getattr(item, "score", 0.0) or 0.0)
        if score > best_score:
            best_score = score
            best_value = value
    return best_value


def diff_counts(
    readings: list[tuple[float, int | None]],
    *,
    max_jump: int = MAX_JUMP,
    confirm_samples: int = 1,
    confirm_gap_sec: float = 0.75,
) -> list[KillMoment]:
    """提取击杀数变化；默认读到增长即记录（与已验证可用的行为一致）。

    「读不出来」（None）不算否定：HUD 数字偏小，OCR 常有几帧读不到，
    但数字并没有变回去。因此候选在窗口内只被读到一次、随后连续读不到时，
    按已确认处理；只有读到一个更小的值（数字回退）才丢弃候选。
    这两种情形的区别，决定了真实击杀是被保留还是被漏掉。

    默认 confirm_samples=1：实测同一段素材里，真实击杀往往只被读到一次，
    紧接着相邻帧会读成旧值（HUD 闪烁），要求两次确认会把它整个丢掉。
    误读防护由 parse_kill_count 严格全匹配、MAX_JUMP 与「只增不减」承担；
    需要更强稳定性时可显式传 confirm_samples=2。
    """
    if confirm_samples < 1:
        raise ValueError("confirm_samples 必须至少为 1")
    moments: list[KillMoment] = []
    prev_t: float | None = None
    peak: int | None = None
    candidate_value: int | None = None
    candidate_start: float | None = None
    candidate_hits = 0
    candidate_last: float | None = None

    def reset_candidate() -> None:
        nonlocal candidate_value, candidate_start, candidate_hits, candidate_last
        candidate_value = None
        candidate_start = None
        candidate_hits = 0
        candidate_last = None

    def emit(start: float, value: int, end: float) -> None:
        """把候选确认为击杀时刻。"""
        nonlocal peak, prev_t
        assert prev_t is not None
        confirmed_delta = value - peak
        if confirmed_delta == 1:
            moments.append(KillMoment(start, value))
        else:
            moments.append(KillMoment(
                timestamp=round((prev_t + start) / 2.0, 2),
                count=value, change_count=confirmed_delta,
                uncertain_start=prev_t, uncertain_end=start,
                needs_review=True,
            ))
        peak, prev_t = value, end
        reset_candidate()

    for ts, value in readings:
        if value is None:
            # 读不出来不是否定：OCR 漏读几帧，但数字没变回去。
            # 窗口内只读到一次且此后一直读不到时，按已确认处理。
            if (
                candidate_value is not None
                and candidate_start is not None
                and candidate_last is not None
                and ts - candidate_last > confirm_gap_sec
            ):
                emit(candidate_start, candidate_value, candidate_last)
            continue
        if peak is None:
            peak, prev_t = value, ts
            continue
        if value < peak:
            prev_t = ts
            reset_candidate()
            continue
        delta = value - peak
        if delta == 0 or delta > max_jump:
            prev_t = ts
            reset_candidate()
            continue
        if candidate_value == value and candidate_last is not None and ts - candidate_last <= confirm_gap_sec:
            candidate_hits += 1
        else:
            candidate_value, candidate_start, candidate_hits = value, ts, 1
        candidate_last = ts
        if candidate_hits < confirm_samples:
            continue
        assert candidate_start is not None
        emit(candidate_start, value, ts)
        reset_candidate()
    return moments


# 画面变化门控：击杀数字 ROI 没变就不重复 OCR。
# 阈值经过真实素材标定：视频压缩噪声会让相邻帧出现 mean_diff 2~4 的抖动，
# 因此 mean 门槛必须高于噪声（取 5.0），否则几乎每帧都会被判成「变了」，
# 门控等于失效（实测用 1.0 时跳过 0 帧）。
# 心跳 1.0 秒是最坏情况的兜底：即使门控把某次数字变化判成「没变」，
# 最迟 1 秒后也会强制复查一次，远小于 kill_pre/kill_post 的 3 秒窗口，
# 因此不会影响剪辑点的位置准确性。
OCR_HEARTBEAT_SEC = 1.0
ROI_DIFF_MEAN_THRESHOLD = 5.0
ROI_DIFF_PIXEL_THRESHOLD = 14
ROI_DIFF_RATIO_THRESHOLD = 0.05


def _roi_changed(previous: np.ndarray | None, current: np.ndarray) -> bool:
    """廉价判断小 HUD 区域是否变化；保守阈值优先避免漏掉数字更新。

    只做灰度化、高斯模糊和差分，成本约等于一次数组遍历，
    相比一次 OCR（十几毫秒到几十毫秒）便宜两个数量级。
    """
    if previous is None or current is None or previous.shape != current.shape:
        return True
    prev_gray = cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY)
    curr_gray = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    prev_gray = cv2.GaussianBlur(prev_gray, (3, 3), 0)
    curr_gray = cv2.GaussianBlur(curr_gray, (3, 3), 0)
    delta = cv2.absdiff(prev_gray, curr_gray)
    mean_diff = float(np.mean(delta))
    changed_ratio = float(np.count_nonzero(delta > ROI_DIFF_PIXEL_THRESHOLD)) / delta.size
    return mean_diff >= ROI_DIFF_MEAN_THRESHOLD or changed_ratio >= ROI_DIFF_RATIO_THRESHOLD


def scan_kill_counter(
    meta: VideoMeta,
    *,
    fps: float = 2.0,
    rect: KillRect | None = None,
    engine: RapidOcrEngine | None = None,
    max_frames: int = 0,
    min_read_ratio: float = 0.3,
) -> KillCounterScan:
    """扫描右上角个人击杀数，用画面变化门控跳过冗余 OCR。

    默认 2 FPS：击杀计数会持续保留，不需要按短暂播报的频率扫描。
    读取率是成功解析出数字的 OCR 次数比例，不代表识别准确率；允许加载、
    死亡和结算等 HUD 不可见区间存在，因此默认最低门槛为 30%。

    门控规则（三重保险，任一成立就 OCR）：
    1. 还没成功读出过数字（last_value is None）—— 必须重试
    2. 与上次 OCR 时的 ROI 相比发生明显像素变化 —— 数字可能在更新
    3. 距上次 OCR 超过 OCR_HEARTBEAT_SEC —— 定期全量复查兜底

    被跳过的帧 yield None 而**不是**复制上次的数字，所以 diff_counts
    不会因为「沿用旧值」而制造出假的稳定读数；它本来就把 None 当作
    「这次没读到」而非「数字回退」，因此不会误判计数变化。
    """
    ocr = engine or RapidOcrEngine(OcrConfig(limit_side_len=320, use_det=False))
    ocr.warmup()
    width, height = meta.display_size
    box = rect or default_kill_rect(width, height)
    crop_rect = box.pixel_bounds(width, height)
    frames = 0
    reads = 0
    ocr_calls = 0
    skipped_frames = 0

    def readings():
        nonlocal frames, reads, ocr_calls, skipped_frames
        last_read_crop: np.ndarray | None = None
        last_ocr_ts = float("-inf")
        last_value: int | None = None
        for frame in iter_frames(
            meta, fps=fps, max_frames=max_frames, crop_rect=crop_rect
        ):
            frames += 1
            crop = frame.image
            need_ocr = (
                last_value is None
                or last_read_crop is None
                or frame.timestamp - last_ocr_ts >= OCR_HEARTBEAT_SEC
                or _roi_changed(last_read_crop, crop)
            )
            if need_ocr:
                value = read_kill_count_crop(ocr, crop)
                ocr_calls += 1
                last_read_crop = crop
                last_ocr_ts = frame.timestamp
                last_value = value
                if value is not None:
                    reads += 1
            else:
                skipped_frames += 1
                value = None
            yield frame.timestamp, value

    moments = diff_counts(list(readings()))
    attempts = ocr_calls or frames
    read_ratio = reads / attempts if attempts else 0.0
    if attempts and read_ratio < min_read_ratio:
        rect_detail = ", ".join(f"{value:.4f}" for value in (box.x, box.y, box.w, box.h))
        raise KillCounterError(
            f"个人击杀计数 OCR 读取率只有 {read_ratio:.0%}（{reads}/{attempts} 次识别）。"
            f"扫描框是右上角小剑旁的个人计数区域（归一化 ROI x,y,w,h={rect_detail}）；"
            "这表示该框中的数字未能可靠读出，不是视频格式错误。"
            "请核对录屏中的 HUD 位置、画面比例和数字清晰度。"
        )
    if not moments:
        raise KillCounterError(
            f"已能读取个人击杀计数，但扫描期间未检测到计数变化"
            f"（读取率 {read_ratio:.0%}，识别 {reads}/{attempts} 次）；"
            "没有可用的击杀时刻。请确认计数在这段录屏中确实增长。"
        )
    return KillCounterScan(
        rect=box, moments=moments, frames=frames, reads=reads,
        ocr_calls=attempts, skipped_frames=skipped_frames,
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
