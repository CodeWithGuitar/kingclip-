"""观战/回放素材的击杀锚点：读顶部比分。

为什么需要
----------
引擎原本靠击杀播报（「二连击破」「团灭」）定位高光。但**观战/回放视角不显示播报**：
实测一段 12 分钟观战录像，OCR 只读到 HUD 数字与「击败」提示，播报一个都没有，
整段只检出 2 段高光（9.8 秒）——等于失效。

观战画面里稳定存在的是顶部比分 `N vs M`：计数变化可作事件证据；采样间隔内的多次变化无法分别定位，必须保留不确定区间。
所以把它作为第二套锚点。

必须说清楚的限制
----------------
- 只知道「某队多了一个人头」，**不知道是谁杀的、是不是连杀**；
- 回放面板/暂停遮住比分时会漏读，靠单调性约束 + 时间去抖过滤误读；
- 比分跳变超过 4 视为误读，不计击杀；
- POV 录像有播报，比比分更精确，所以默认仍然优先用播报。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from kingclip.config import OcrConfig
from kingclip.detect.dedupe import Event
from kingclip.ocr.engine import RapidOcrEngine
from kingclip.video.probe import VideoMeta
from kingclip.video.sampler import iter_frames

# 比分在 16:9 王者 HUD 上的默认位置（归一化）。
# 实测 1920x1080 观战画面：x 0.656~0.720、y 0.121~0.161，四周留一点余量。
DEFAULT_SCORE_RECT = (0.648, 0.112, 0.084, 0.058)

# 单次比分跳变超过这个值，判定为 OCR 误读（正常一次最多两三杀）
MAX_JUMP = 4

# 播报与比分指向同一次击杀的时间容差。播报会持续 2~3 秒、比分采样有 ±0.25s
# 误差，取 2s 让两者能对上；对不上才认为是比分独有的击杀。
MERGE_TOLERANCE = 2.0

# 真实素材实测：OCR 会把比分里的数字读成形近字母（220.5s 的 `4 vs0` 没事，
# 292.5s 的 `5 vs O` 把 0 读成了大写 O）。这些字符只在「N vs M」的两个
# 捕获组里做归一，不会碰 `vs` 本身，避免把 VS 里的 S 也换掉。
_CHAR_FIX = {
    "O": "0", "o": "0", "D": "0", "０": "0", "〇": "0",
    "l": "1", "I": "1", "|": "1", "i": "1",
    "Z": "2", "z": "2",
    "S": "5", "s": "5",
    "B": "8",
    "b": "6", "G": "6",
    "q": "9", "g": "9",
}
_NUMISH = r"[0-9OoD０〇lI|iZzSsBbGgq]"
# 捕获组允许形近字母，后面再逐字符还原；仍然最多两位、后面不许再跟数字。
SCORE_PATTERN = re.compile(
    rf"({_NUMISH}{{1,2}})\s*[vV][sS]\s*({_NUMISH}{{1,2}})(?!\d)"
)


def _to_int(chunk: str) -> int | None:
    out: list[str] = []
    for ch in chunk:
        if "0" <= ch <= "9":
            out.append(ch)
        elif ch in _CHAR_FIX:
            out.append(_CHAR_FIX[ch])
        else:
            return None
    return int("".join(out)) if out else None


class ScoreboardError(RuntimeError):
    """比分无法读取或素材里没有比分。"""


@dataclass(frozen=True)
class ScoreRect:
    x: float
    y: float
    w: float
    h: float

    def crop(self, image: np.ndarray) -> np.ndarray:
        height, width = image.shape[:2]
        x1 = max(0, int(width * self.x))
        y1 = max(0, int(height * self.y))
        x2 = min(width, int(width * (self.x + self.w)))
        y2 = min(height, int(height * (self.y + self.h)))
        return image[y1:y2, x1:x2]

    def as_dict(self) -> dict:
        return {
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "w": round(self.w, 4),
            "h": round(self.h, 4),
        }


@dataclass(frozen=True)
class KillMark:
    """比分变化；多个人头的单次跳变保留为不确定区间。"""

    timestamp: float
    side: str  # left / right / both / unknown
    score: tuple[int, int]
    change_count: int = 1
    uncertain_start: float | None = None
    uncertain_end: float | None = None
    needs_review: bool = False

    def as_dict(self) -> dict:
        data = {
            "timestamp": round(self.timestamp, 2),
            "side": self.side,
            "score": list(self.score),
            "change_count": self.change_count,
            "needs_review": self.needs_review,
        }
        if self.uncertain_start is not None:
            data["uncertain_start"] = round(self.uncertain_start, 2)
        if self.uncertain_end is not None:
            data["uncertain_end"] = round(self.uncertain_end, 2)
        return data


def parse_score(text: str) -> tuple[int, int] | None:
    """从 OCR 文本里解析比分。纯函数。

    必须容忍 `3vs0`、`3 vs 0`、`3VS 0`，以及 OCR 把 `0` 读成 `O` 的 `5 vs O`；
    `(?!\\d)` 让 `3vs0100`（比分后面粘了金币数字）整条被拒绝，
    宁可这一帧读不到，也不要吃进多余数字造成误读。
    """
    if not text:
        return None
    cleaned = re.sub(r"\s+", "", text)
    match = SCORE_PATTERN.search(cleaned)
    if not match:
        return None
    left = _to_int(match.group(1))
    right = _to_int(match.group(2))
    if left is None or right is None:
        return None
    return left, right


def read_score(
    engine: RapidOcrEngine, image: np.ndarray, rect: ScoreRect
) -> tuple[int, int] | None:
    """读一帧的比分。读不到返回 None（遮挡、模糊、转场都会导致读不到）。"""
    result = engine.recognize(rect.crop(image))
    for item in result.items:
        if "vs" in item.text.replace(" ", "").lower():
            return parse_score(item.text)
    return None


def locate_score_rect(
    meta: VideoMeta, *, engine: RapidOcrEngine | None = None, samples: int = 3
) -> ScoreRect:
    """在画面里自动找「N vs M」的位置，找不到就用默认值。

    不写死坐标是因为 HUD 会随版本/模式变；自动定位失败也不算致命，
    后面读不出来会报错并提示手动指定。
    """
    ocr = engine or RapidOcrEngine(OcrConfig(limit_side_len=1600))
    ocr.warmup()

    duration = meta.duration_sec or 1.0
    # 先取中段（对局进行中，比分稳定可见），再往两头退。
    fractions = [0.35, 0.6, 0.15, 0.8, 0.45][: max(1, min(samples, 5))]
    for frac in fractions:
        start = max(0.0, duration * frac)
        try:
            frame = next(iter_frames(meta, fps=1.0, start=start, max_frames=1))
        except StopIteration:
            continue
        height, width = frame.image.shape[:2]
        for item in ocr.recognize(frame.image).items:
            if "vs" not in item.text.replace(" ", "").lower():
                continue
            xs = [p[0] for p in item.box]
            ys = [p[1] for p in item.box]
            if not xs or not ys:
                continue
            x1, x2 = min(xs) / width, max(xs) / width
            y1, y2 = min(ys) / height, max(ys) / height
            return ScoreRect(
                x=max(0.0, round(x1 - 0.010, 4)),
                y=max(0.0, round(y1 - 0.010, 4)),
                w=round((x2 - x1) + 0.020, 4),
                h=round((y2 - y1) + 0.020, 4),
            )

    return ScoreRect(*DEFAULT_SCORE_RECT)


@dataclass(frozen=True)
class ScoreScan:
    """一次比分扫描的完整结果，含读取率（用来判断锚点是否可信）。"""

    rect: ScoreRect
    marks: list[KillMark]
    frames: int
    reads: int

    @property
    def read_ratio(self) -> float:
        return round(self.reads / self.frames, 3) if self.frames else 0.0

    def as_dict(self) -> dict:
        return {
            "rect": self.rect.as_dict(),
            "frames": self.frames,
            "reads": self.reads,
            "read_ratio": self.read_ratio,
            "kill_count": sum(mark.change_count for mark in self.marks),
            "kills": [m.as_dict() for m in self.marks],
        }


def diff_scores(
    readings: Iterable[tuple[float, tuple[int, int] | None]],
) -> list[KillMark]:
    """从 `(时间戳, 比分或 None)` 序列里提取击杀。**纯函数**，不碰视频也不碰 OCR。

    单调性约束：比分只允许变大。变小说明读错或视频回退（回放拖动），
    这时重置基线而不是记成击杀——宁可少记，不要凭空造高光。

    抽成独立函数是为了能直接用构造的比分序列做单测，不必准备真实视频，
    也不必 mock OCR；`scan_scoreboard` 只负责把帧喂进来。
    """
    marks: list[KillMark] = []
    baseline: tuple[int, int, float] | None = None  # 上一次读到的比分与时间
    peak: tuple[int, int] | None = None  # 历史最大比分

    for ts, score in readings:
        if score is None:
            continue
        if baseline is None:
            baseline = (score[0], score[1], ts)
            peak = (score[0], score[1])
            continue

        assert peak is not None
        prev_t = baseline[2]

        # 回退：回放拖动或误读。重置基线但**不回退历史峰值**——
        # 否则比分跌下去再涨回来会把同一颗人头记两次。
        if score[0] < peak[0] or score[1] < peak[1]:
            baseline = (score[0], score[1], ts)
            continue

        d_left, d_right = score[0] - peak[0], score[1] - peak[1]
        delta = d_left + d_right
        if delta == 0:
            baseline = (score[0], score[1], ts)
            continue
        if delta > MAX_JUMP:
            # 跳变过大判为误读；峰值不动，等下一次可信读数。
            baseline = (score[0], score[1], ts)
            continue

        # 一次采样间隔里可能增加多个人头，但无法知道各自精确时刻。
        side = "left" if d_left and not d_right else "right" if d_right and not d_left else "both"
        if delta == 1:
            marks.append(KillMark(ts, side, score))
        else:
            marks.append(
                KillMark(
                    timestamp=round((prev_t + ts) / 2.0, 2),
                    side=side,
                    score=score,
                    change_count=delta,
                    uncertain_start=prev_t,
                    uncertain_end=ts,
                    needs_review=True,
                )
            )
        peak = (score[0], score[1])
        baseline = (score[0], score[1], ts)

    return marks


def scan_scoreboard(
    meta: VideoMeta,
    *,
    fps: float = 2.0,
    rect: ScoreRect | None = None,
    engine: RapidOcrEngine | None = None,
    max_frames: int = 0,
    min_read_ratio: float = 0.5,
    use_det: bool = False,
) -> ScoreScan:
    """扫描整段视频，从比分变化提取击杀时刻。

    `use_det=False`（默认）把小 ROI 整块当一行识别，快；
    `use_det=True` 走完整检测层，慢但路径独立——用于交叉验证真值。
    """
    ocr = engine or RapidOcrEngine(OcrConfig(limit_side_len=320, use_det=use_det))
    ocr.warmup()
    box = rect or locate_score_rect(meta, engine=engine)

    frames = 0
    reads = 0

    def readings() -> Iterable[tuple[float, tuple[int, int] | None]]:
        nonlocal frames, reads
        # 生成器保持流式：内存占用与视频时长无关，只有 marks 会累积。
        for frame in iter_frames(meta, fps=fps, max_frames=max_frames):
            frames += 1
            score = read_score(ocr, frame.image, box)
            if score is not None:
                reads += 1
            yield frame.timestamp, score

    marks = diff_scores(readings())

    if frames and reads / frames < min_read_ratio:
        raise ScoreboardError(
            f"比分读取率只有 {reads / frames:.0%}（{reads}/{frames}），"
            "可能不是观战视角，或比分被面板遮挡。用 kingclip score 命令先确认坐标。"
        )
    if not marks:
        raise ScoreboardError(
            f"从头到尾比分没有变化（读取率 {reads}/{frames}）。"
            "这段素材可能没有击杀，或者不是对局录像。"
        )
    return ScoreScan(rect=box, marks=marks, frames=frames, reads=reads)


def detect_kills(meta: VideoMeta, **kwargs) -> list[KillMark]:
    """只要击杀时刻时的便捷入口。"""
    return scan_scoreboard(meta, **kwargs).marks


def marks_to_events(marks: list[KillMark], *, tier: int = 1) -> list[Event]:
    """把比分击杀转成统一的 Event，让下游（运动窗口/选段/预算）无需改动。

    注意 tier 取 1：比分只能证明"有人被杀了"，证明不了连杀档次，
    所以不冒充二连/三连，避免质量分被虚高的档次拉偏。
    """
    events: list[Event] = []
    for mark in marks:
        events.append(
            Event(
                timestamp=mark.timestamp,
                event_type="kill",
                label=(
                    "击杀"
                    if mark.change_count == 1
                    else f"比分变化 +{mark.change_count}"
                ),
                tier=tier,
                confidence=0.9,
                raw_text=f"{mark.score[0]}vs{mark.score[1]}",
                frame_index=int(mark.timestamp * 30),
                end_timestamp=(
                    mark.uncertain_end if mark.uncertain_end is not None else mark.timestamp
                ),
                needs_review=mark.needs_review,
                anchor_source="score",
                change_count=mark.change_count,
                uncertain_start=mark.uncertain_start,
                uncertain_end=mark.uncertain_end,
            )
        )
    return events


def should_use_score_anchor(
    meta: VideoMeta,
    events: list[Event],
    *,
    min_duration: float = 120.0,
    min_events: int = 3,
) -> bool:
    """判断该不该改用比分锚点（auto 策略的判据）。

    观战/回放视角不显示播报，特征是「视频很长、却几乎没事件」。
    短视频集锦本来就没几个击杀，不能拿它当播报失效的证据——否则会给
    正常素材平白加一次全片 OCR 扫描。
    """
    if (meta.duration_sec or 0.0) < min_duration:
        return False
    return len(events) < min_events


def merge_anchors(
    events: list[Event], marks: list[KillMark], *, tolerance: float = MERGE_TOLERANCE
) -> list[Event]:
    """把比分击杀补进播报事件，时间相近的算同一次、保留播报。

    播报带档次信息（二连/团灭），比只证明"有人头"的比分更值钱，
    冲突时留播报；只有比分独有的击杀才补成 Event。
    """
    merged = list(events)
    extra = [
        mark
        for mark in marks
        if not any(abs(e.timestamp - mark.timestamp) <= tolerance for e in events)
    ]
    merged.extend(marks_to_events(extra))
    merged.sort(key=lambda e: e.timestamp)
    return merged


def load_marks(path: str | Path) -> list[KillMark]:
    """从 `kingclip score --save` 的 JSON 读回击杀列表。"""
    import json

    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        KillMark(
            timestamp=float(m["timestamp"]),
            side=str(m.get("side", "unknown")),
            score=tuple(int(value) for value in m["score"]),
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
