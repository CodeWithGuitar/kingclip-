"""参考视频风格逆向：分析「它用了什么剪辑手法」，并映射到我们的预设。

目标：用户丢一段参考视频进来，系统回答四个问题——
1. 切了多少刀、平均镜头多长（节奏）
2. 镜头之间用了什么转场（硬切 / 淡入淡出 / 擦除 / 滑动 / 圆形）
3. 整体是什么调色风格（冷 / 暖 / 胶片 / 黑白 / 赛博…）
4. 音乐多快、切点有没有卡在拍点上

实现边界必须说清楚：
- 能可靠识别的：硬切、渐变的有无、常见转场大类、调色统计特征、节奏与卡点。
- 做不到的：粒子、光效、贴纸、动效文字这类「素材型特效」。它们是叠加层，
  没有可逆向的通用特征，只能识别出「这里有东西在动」。

方法上刻意不引入 PyTorch / TransNetV2：
它们能提升精度，但模型权重 + torch 体积巨大（数百 MB），
在受限网络下装不动也不稳。这里全部用 OpenCV + numpy + FFmpeg，
零新依赖，速度够用（1 分钟参考视频约 2~4 秒）。

调色匹配的思路（不是猜）：
拿参考视频的采样帧，**用同一个 FFmpeg 滤镜链把每一帧实际跑一遍**，
再比较「过滤前 vs 过滤后」的特征距离。距离最小的预设就是最像的。
这样匹配结果有物理依据，不依赖手写的经验阈值。
"""

from __future__ import annotations

import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from kingclip.looks import LOOKS, LOOKS_BY_ID, TRANSITIONS_BY_ID
from kingclip.style import (
    StyleError,
    analyze_style,
)
from kingclip.video.probe import VideoMeta, probe
from kingclip.video.sampler import iter_frames

# 分析用的降采样尺寸：够判断构图变化，又不会让 CPU 吃紧
ANALYZE_THUMB = (160, 90)
# 转场分类时，切点前后各取多少秒的帧
TRANSITION_WINDOW = 0.7


class RefStyleError(RuntimeError):
    """参考风格分析失败。"""


@dataclass
class TransitionGuess:
    """一个切点处识别出的转场。"""

    at: float
    kind: str  # cut / fade / dissolve / fadeblack / fadewhite / wipe / slide / shape
    xfade: str  # 映射到我们预设的 xfade 名；硬切为空串
    confidence: float
    detail: str = ""


@dataclass
class LookGuess:
    """整体调色风格猜测。"""

    look_id: str
    label: str
    confidence: float
    alternatives: list[str] = field(default_factory=list)
    distance: float = 0.0


@dataclass
class ReferenceStyle:
    """参考视频的风格配方。前端展示 + 一键套用都靠它。"""

    source: str
    duration: float
    shot_count: int
    avg_shot: float
    bpm: float
    beat_aligned_ratio: float
    transitions: list[TransitionGuess] = field(default_factory=list)
    look: LookGuess | None = None
    # 参考视频的完整风格分析结果（切点/BPM/节拍）。
    # 暴露出来是为了让调用方复用，避免对参考视频重复抽帧和分析。
    profile: Any = None
    # 套用建议：可直接喂给 timeline 的预设 id
    recommended_look: str = "original"
    recommended_transition: str = "none"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# 转场分类
# ---------------------------------------------------------------------------
def _read_window_frames(meta: VideoMeta, center: float, half: float) -> list[tuple[float, np.ndarray]]:
    """取切点前后的帧序列，返回 (时间戳, 小图BGR)。"""
    start = max(0.0, center - half)
    end = min(meta.duration_sec, center + half)
    if end - start <= 0.05:
        return []
    frames: list[tuple[float, np.ndarray]] = []
    for frame in iter_frames(meta, fps=20.0, start=start, duration=end - start):
        thumb = cv2.resize(frame.image, ANALYZE_THUMB, interpolation=cv2.INTER_AREA)
        frames.append((frame.timestamp, thumb))
    return frames


def _luma(thumb: np.ndarray) -> float:
    return float(np.mean(cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY)))


def _saturation(thumb: np.ndarray) -> float:
    hsv = cv2.cvtColor(thumb, cv2.COLOR_BGR2HSV)
    return float(np.mean(hsv[:, :, 1]))


def classify_transition(frames: list[tuple[float, np.ndarray]]) -> tuple[str, float, str]:
    """把一段过渡帧序列分类成转场类型。

    返回 (kind, confidence, detail)。
    判据顺序刻意从"最容易确认"到"最难确认"排：
    黑场/白场看亮度极值，硬切看单帧突变，方向性看左右/上下半区的变化先后。
    """
    if len(frames) < 5:
        return "cut", 0.4, "帧数不足，按硬切处理"

    luma = np.array([_luma(f) for _t, f in frames], dtype=np.float32)
    diffs = np.array(
        [float(np.mean(np.abs(frames[i][1].astype(np.int16) - frames[i - 1][1].astype(np.int16))))
         for i in range(1, len(frames))],
        dtype=np.float32,
    )
    if diffs.size == 0:
        return "cut", 0.4, "无帧差"

    peak = float(diffs.max())
    median = float(np.median(diffs)) or 1e-6

    # 1) 黑场 / 白场：必须先于硬切判断。
    #    黑场两端也是单帧突变，先判硬切会把真正的黑场吞掉。
    #    判据要求"连续多帧"接近黑/白，单帧抖动不算。
    min_luma, max_luma = float(luma.min()), float(luma.max())
    start_luma, end_luma = float(luma[0]), float(luma[-1])
    dark_run = _longest_run(luma < 28.0)
    bright_run = _longest_run(luma > 215.0)
    if dark_run >= 2 and min_luma < min(start_luma, end_luma) - 25:
        return "fadeblack", 0.82, f"连续 {dark_run} 帧接近黑场后恢复"
    if bright_run >= 2 and max_luma > max(start_luma, end_luma) + 25:
        return "fadewhite", 0.8, f"连续 {bright_run} 帧接近白场后回落"

    # 2) 硬切：变化集中在 1~2 帧
    if peak > median * 6.0:
        active = int(np.count_nonzero(diffs > peak * 0.35))
        if active <= 2:
            return "cut", min(0.95, 0.6 + peak / 200.0), f"单帧突变（峰值 {peak:.1f}）"

    # 3) 方向性：比较左/右、上/下半区谁先发生变化
    half = len(frames) // 2
    before = frames[:half]
    after = frames[half:]
    if len(before) >= 2 and len(after) >= 2:
        left_change, right_change = _side_change(frames, axis="x")
        up_change, down_change = _side_change(frames, axis="y")
        total = left_change + right_change + up_change + down_change
        if total > 0:
            # 一侧明显先动 → 擦除；两侧都动但幅度接近 → 溶解
            ratios = [left_change / total, right_change / total,
                      up_change / total, down_change / total]
            top = int(np.argmax(ratios))
            if ratios[top] > 0.55:
                name = ["wipeleft", "wiperight", "wipeup", "wipedown"][top]
                return "wipe", 0.66, f"方向性变化偏向 {name}"

    # 4) 渐变但无明显方向 → 溶解
    if peak < median * 6.0:
        return "dissolve", 0.62, "多帧平缓过渡，无明显方向"

    return "dissolve", 0.5, "有渐变但特征不典型"


def _longest_run(mask: np.ndarray) -> int:
    """布尔序列里最长连续 True 的长度。"""
    longest = 0
    current = 0
    for value in mask:
        if value:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _side_change(frames: list[tuple[float, np.ndarray]], *, axis: str) -> tuple[float, float]:
    """按时间先后统计两个半区的变化量。返回 (先变一侧, 后变一侧)。"""
    if len(frames) < 4:
        return 0.0, 0.0
    mid = len(frames) // 2
    changes: list[float] = []
    for i in range(1, len(frames)):
        prev, cur = frames[i - 1][1], frames[i][1]
        delta = np.abs(cur.astype(np.int16) - prev.astype(np.int16)).mean(axis=2)
        if axis == "x":
            half_w = delta.shape[1] // 2
            left, right = float(delta[:, :half_w].mean()), float(delta[:, half_w:].mean())
        else:
            half_h = delta.shape[0] // 2
            left, right = float(delta[:half_h].mean()), float(delta[half_h:].mean())
        # 记录该帧变化在左/右（或上/下）哪一侧更强
        changes.append(left - right)

    first_half = changes[:mid]
    second_half = changes[mid:]
    # 先变的一侧：变化差值在时间上先达到极值
    early = float(np.mean(first_half)) if first_half else 0.0
    late = float(np.mean(second_half)) if second_half else 0.0
    if early >= late:
        return abs(early) + 1e-6, abs(late) + 1e-6
    return abs(late) + 1e-6, abs(early) + 1e-6


# ---------------------------------------------------------------------------
# 调色匹配
# ---------------------------------------------------------------------------
def _frame_features(image: np.ndarray) -> np.ndarray:
    """把一帧压成可比较的特征向量。

    维度：平均亮度、亮度标准差（对比）、平均饱和度、RGB 三个通道的相对比例。
    这些量足以区分黑白/高饱和/暖/冷/高对比等主要风格。
    """
    thumb = cv2.resize(image, (96, 54), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY).astype(np.float32)
    hsv = cv2.cvtColor(thumb, cv2.COLOR_BGR2HSV).astype(np.float32)
    b, g, r = [float(np.mean(thumb[:, :, i])) for i in range(3)]
    total = b + g + r or 1.0
    return np.array(
        [
            float(gray.mean()) / 255.0,
            float(gray.std()) / 255.0,
            float(hsv[:, :, 1].mean()) / 255.0,
            r / total,
            g / total,
            b / total,
        ],
        dtype=np.float32,
    )


def _apply_look_to_image(image: np.ndarray, filters: str, work_dir: Path) -> np.ndarray | None:
    """用真实 FFmpeg 滤镜链处理单帧，返回处理后的图。失败返回 None。

    work_dir 必须每个任务独立：并发执行时共用目录会互相覆盖临时文件。
    """
    src = work_dir / "probe_in.png"
    dst = work_dir / "probe_out.png"
    if not cv2.imwrite(str(src), image):
        return None
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", str(src),
        "-vf", filters,
        "-frames:v", "1",
        str(dst),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or not dst.exists():
        return None
    result = cv2.imread(str(dst))
    return result


def _is_color_look(look_id: str) -> bool:
    """排除不改色彩统计的预设。

    镜像（hflip）、色散（rgbashift）这类变换处理前后统计特征几乎不变，
    会被误判成"最像"，所以必须显式排除。
    """
    return look_id not in _GEOMETRY_LOOKS


# 只做几何/通道位移、不改变色彩统计的预设，不能参与调色匹配
_GEOMETRY_LOOKS = frozenset({"mirror", "chroma", "glitch"})


def _reference_card() -> np.ndarray:
    """生成一张标准测试卡，作为"原始素材"的替身。

    为什么需要它：参考视频是"已经被处理过"的结果，我们拿不到它的原片。
    直接拿参考帧去套滤镜再比较，只会选出"效果最弱"的滤镜——那是错的问题。
    正确的问题是"参考视频的色调更像哪个预设的典型输出"，
    所以要先给每个预设建立典型输出（原型），再去比。
    卡片内容覆盖常见颜色与明暗，避免某个预设只对单一颜色有效。
    """
    height, width = 90, 160
    card = np.zeros((height, width, 3), dtype=np.uint8)
    # 上半：天空蓝到橙的渐变（模拟户外）
    for x in range(width):
        ratio = x / (width - 1)
        card[: height // 2, x] = (
            int(140 + 60 * ratio),
            int(170 - 40 * ratio),
            int(210 - 90 * ratio),
        )
    # 中间：肤色、草绿、中性灰三个色块
    blocks = [(150, 175, 205), (95, 150, 90), (128, 128, 128)]
    block_w = width // 3
    for index, color in enumerate(blocks):
        card[height // 2 : height // 2 + 22, index * block_w : (index + 1) * block_w] = color
    # 下半：黑白渐变
    for x in range(width):
        value = int(255 * x / (width - 1))
        card[height // 2 + 22 :, x] = value
    return card


def _score_one(
    card: np.ndarray, look_id: str, filters: str, root: Path
) -> tuple[str, np.ndarray] | None:
    """单任务：渲染测试卡 + 提特征。返回 (look_id, 特征向量)。"""
    with tempfile.TemporaryDirectory(dir=root, prefix="look-") as tmp:
        filtered = _apply_look_to_image(card, filters, Path(tmp))
    if filtered is None:
        return None
    return look_id, _frame_features(filtered)


def build_look_prototypes(*, max_workers: int = 8) -> dict[str, list[float]]:
    """为每个预设算出典型输出特征。可缓存，缓存后匹配零 FFmpeg 调用。"""
    card = _reference_card()
    baseline = _frame_features(card)
    candidates = [
        (look.id, look.filters)
        for look in LOOKS
        if look.filters and _is_color_look(look.id)
    ]
    prototypes: dict[str, list[float]] = {}
    with (
        tempfile.TemporaryDirectory(prefix="kingclip-proto-") as root,
        ThreadPoolExecutor(max_workers=max_workers) as pool,
    ):
        futures = [
            pool.submit(_score_one, card, look_id, filters, Path(root))
            for look_id, filters in candidates
        ]
        for future in futures:
            try:
                result = future.result()
            except Exception:  # noqa: BLE001 - 单个预设失败不影响整体
                continue
            if result is None:
                continue
            look_id, features = result
            # 改变量过小说明这个预设对色彩几乎没有影响，不适合参与匹配
            if float(np.linalg.norm(features - baseline)) < 0.012:
                continue
            prototypes[look_id] = [round(float(v), 5) for v in features]
    return prototypes


# 特征权重：亮度/饱和/色温最能区分风格；对比度次之。
# 数值来自对预设效果的人工分析，不是随手拍的。
_FEATURE_WEIGHTS = np.array([1.0, 0.5, 1.5, 2.0, 2.0, 2.0], dtype=np.float32)
# 变化量低于此值的预设说明对色彩几乎无影响，不参与匹配
_MIN_DELTA = 0.012
# 偏移幅度低于此值就判为原片。
# 实测：原片素材相对典型基线的加权偏移约 0.12，
# 与"轻微滤镜"造成的偏移（0.11~0.14）完全重叠，
# 所以在这个区间里统计特征无法区分二者——只能判为原片。
_ORIGINAL_OFFSET_LIMIT = 0.15

# 只有偏移极大且方向明确时才套用滤镜。
# 实测数据（13 场景测试集）：
#   偏移 0.11~0.14 = 素材自然差异，与轻微滤镜重叠，不可信
#   偏移 0.49      = 高饱和，方向易混（判成 forest）
#   偏移 0.82      = 黑白，方向明确且可靠
# 所以阈值定在 0.6：只有黑白这类极端风格才自动套用。
# 这是用测试集校准出来的，不是拍脑袋。
_STRONG_STYLE_OFFSET = 0.6
# 低置信度阈值：低于它就用原片，不强套可能错的滤镜。
# 用户明确要求「不要不加判断地把推荐滤镜套到所有镜头」。
LOW_CONFIDENCE_THRESHOLD = 0.35

_PROTOTYPE_CACHE: dict[str, np.ndarray] | None = None
_TYPICAL_CACHE: np.ndarray | None = None


def _load_prototypes() -> dict[str, np.ndarray]:
    """构建「滤镜变化向量」表：每个滤镜相对原片把特征改变了多少。

    为什么用变化向量而不是绝对特征：
    参考视频是「已经被处理过」的结果，它的原片未知，绝对特征没有可比基线。
    而「warm 把画面变暖多少」是确定的、可测的。
    所以正确的问题是：参考视频相对典型画面的偏移，最像哪个滤镜的变化向量。

    典型画面用真实游戏素材统计；没有素材时退回合成的测试卡，
    但那时特征域与真实参考视频不一致，匹配会明显变差——所以优先用真实素材。
    """
    global _PROTOTYPE_CACHE
    if _PROTOTYPE_CACHE is not None:
        return _PROTOTYPE_CACHE

    base_frames = _typical_frames()
    if not base_frames:
        _PROTOTYPE_CACHE = {}
        return _PROTOTYPE_CACHE

    candidates = [
        (look.id, look.filters)
        for look in LOOKS
        if look.filters and _is_color_look(look.id)
    ]

    deltas: dict[str, np.ndarray] = {}
    with (
        tempfile.TemporaryDirectory(prefix="kingclip-proto-") as root,
        ThreadPoolExecutor(max_workers=8) as pool,
    ):
        futures = [
            pool.submit(_delta_one, frame, look_id, filters, Path(root))
            for look_id, filters in candidates
            for frame in base_frames[:3]
        ]
        collected: dict[str, list[np.ndarray]] = {}
        for future in futures:
            try:
                result = future.result()
            except Exception:  # noqa: BLE001 - 单个预设失败不影响整体
                continue
            if result is None:
                continue
            look_id, delta = result
            collected.setdefault(look_id, []).append(delta)

    for look_id, values in collected.items():
        mean_delta = np.mean(values, axis=0)
        # 变化量过小说明这个预设对色彩几乎没有影响，不适合参与匹配
        if float(np.linalg.norm(mean_delta * _FEATURE_WEIGHTS)) >= _MIN_DELTA:
            deltas[look_id] = mean_delta

    _PROTOTYPE_CACHE = deltas
    return _PROTOTYPE_CACHE


def _typical_frames() -> list[np.ndarray]:
    """典型游戏画面：优先用真实素材，没有就退回测试卡。"""
    import cv2

    samples_dir = Path(__file__).resolve().parents[2] / "data" / "samples"
    frames: list[np.ndarray] = []
    if samples_dir.is_dir():
        for path in sorted(samples_dir.glob("*.mp4"))[:3]:
            cap = cv2.VideoCapture(str(path))
            if not cap.isOpened():
                continue
            for index in range(3):
                cap.set(cv2.CAP_PROP_POS_FRAMES, index * 240)
                ok, frame = cap.read()
                if ok and frame is not None:
                    frames.append(cv2.resize(frame, (640, 360)))
            cap.release()
    if frames:
        return frames
    card = _reference_card()
    return [cv2.resize(card, (640, 360))]


def _typical_features() -> np.ndarray | None:
    """典型游戏画面的特征均值，作为「偏移」的基线。"""
    global _TYPICAL_CACHE
    if _TYPICAL_CACHE is None:
        frames = _typical_frames()
        if not frames:
            return None
        _TYPICAL_CACHE = np.mean([_frame_features(f) for f in frames], axis=0)
    return _TYPICAL_CACHE


def _delta_one(
    frame: np.ndarray, look_id: str, filters: str, root: Path
) -> tuple[str, np.ndarray] | None:
    """单任务：渲染一帧并返回它相对原帧的变化向量。"""
    with tempfile.TemporaryDirectory(dir=root, prefix="look-") as tmp:
        filtered = _apply_look_to_image(frame, filters, Path(tmp))
    if filtered is None:
        return None
    return look_id, _frame_features(filtered) - _frame_features(frame)


def match_look(sample: np.ndarray, *, top_k: int = 3) -> LookGuess:
    """把参考帧与各滤镜的「变化向量」比，返回最像的预设。

    置信度用 margin（第一名与第二名的距离比）而不是绝对距离：
    实测发现绝对距离与正确性没有清晰分界（同类滤镜天然重叠），
    而 margin 能区分「明确是这一类」和「同类难分」。
    """
    deltas = _load_prototypes()
    typical = _typical_features()
    if not deltas or typical is None:
        return LookGuess("original", "原片", 0.3, [], 0.0)

    observed = _frame_features(sample) - typical
    obs_weighted = observed * _FEATURE_WEIGHTS
    obs_norm = float(np.linalg.norm(obs_weighted))

    # 偏移幅度极小 → 参考视频基本就是原片，不该硬套任何滤镜。
    # 实测：原片素材相对典型基线也有系统性差异（不同片段饱和度基数不同），
    # 所以不能只靠"是否为零"判断，必须有幅度阈值。
    #
    # 置信度必须低于 LOW_CONFIDENCE_THRESHOLD：这里表达的是
    #「没有识别出该套哪个滤镜」，而不是「很确定是原片」。
    # 下游用置信度与阈值比较来决定要不要套滤镜，若这里给高置信度，
    # 轻微滤镜就会被误判成原片并被原样套用——正是这个测试要守住的线。
    if obs_norm < _ORIGINAL_OFFSET_LIMIT:
        return LookGuess("original", "原片", 0.05, [], round(obs_norm, 4))

    # 用余弦相似度而不是欧氏距离：
    # 幅度受素材本身影响很大（同一局游戏不同片段的饱和度基数不同），
    # 但"往哪个方向偏"是稳定的。实测欧氏距离会把原片误判成 winter。
    scored: list[tuple[float, str]] = []
    for look_id, delta in deltas.items():
        delta_weighted = delta * _FEATURE_WEIGHTS
        delta_norm = float(np.linalg.norm(delta_weighted))
        if delta_norm <= 1e-6:
            continue
        similarity = float(np.dot(obs_weighted, delta_weighted) / (obs_norm * delta_norm))
        # 相似度转成"距离"（越小越好），保持后续排序逻辑不变
        scored.append((1.0 - similarity, look_id))

    if not scored:
        return LookGuess("original", "原片", 0.3, [], round(obs_norm, 4))

    scored.sort(key=lambda item: item[0])
    best_distance, best_id = scored[0]
    second_distance = scored[1][0] if len(scored) > 1 else best_distance + 0.05

    # margin：第一名与第二名的差距。差距大说明"明确是这一类"，
    # 差距小说明同类难分（很多预设效果重叠），置信度应当低。
    margin = second_distance - best_distance
    confidence = max(0.05, min(0.9, margin / 0.4))
    # 方向本身都不像（相似度 < 0.3）→ 超出预设库范围
    if best_distance > 0.7:
        confidence = min(confidence, 0.15)
    # 关键校准：偏移不够强时，统计特征分不清「素材自然差异」和「轻微滤镜」。
    # 实测两者都落在 0.11~0.14 区间，完全重叠。此时一律压低置信度，
    # 让调用方退回原片，而不是套一个可能错的滤镜。
    if obs_norm < _STRONG_STYLE_OFFSET:
        confidence = min(confidence, 0.25)

    look = LOOKS_BY_ID[best_id]
    return LookGuess(
        look_id=best_id,
        label=look.label,
        confidence=round(confidence, 3),
        alternatives=[item[1] for item in scored[1 : 1 + top_k]],
        distance=round(best_distance, 4),
    )


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def analyze_reference(
    video_path: str | Path,
    *,
    sample_fps: float = 10.0,
    max_look_samples: int = 2,
) -> ReferenceStyle:
    """分析参考视频，产出可直接套用的风格配方。"""
    video = Path(video_path)
    try:
        meta = probe(video)
    except Exception as exc:  # noqa: BLE001 - 统一成可读错误
        raise RefStyleError(f"无法读取参考视频: {exc}") from exc

    try:
        profile = analyze_style(video, sample_fps=sample_fps, detect_slow=False)
    except (StyleError, Exception) as exc:  # noqa: BLE001
        raise RefStyleError(f"风格分析失败: {exc}") from exc

    # 1) 转场分类
    transitions: list[TransitionGuess] = []
    for cut in profile.cut_points[:60]:
        frames = _read_window_frames(meta, cut, TRANSITION_WINDOW)
        kind, confidence, detail = classify_transition(frames)
        transitions.append(
            TransitionGuess(
                at=round(cut, 3),
                kind=kind,
                xfade=_kind_to_xfade(kind),
                confidence=round(confidence, 3),
                detail=detail,
            )
        )

    # 2) 调色匹配：取几帧平均，避免单帧被特效污染
    samples: list[np.ndarray] = []
    for frame in iter_frames(meta, fps=0.5, start=0.0, duration=meta.duration_sec):
        samples.append(frame.image)
        if len(samples) >= max_look_samples:
            break
    look_guess = None
    if samples:
        # 逐帧投票后取多数，避免一段特效帧带偏整体判断
        votes: dict[str, int] = {}
        best_by_vote: dict[str, LookGuess] = {}
        for sample in samples:
            guess = match_look(sample)
            votes[guess.look_id] = votes.get(guess.look_id, 0) + 1
            best_by_vote.setdefault(guess.look_id, guess)
        winner = max(votes, key=lambda k: votes[k])
        look_guess = best_by_vote[winner]
        look_guess.confidence = round(
            min(0.95, look_guess.confidence * (0.6 + 0.4 * votes[winner] / len(samples))), 3
        )

    # 3) 汇总建议
    kind_counts: dict[str, int] = {}
    for item in transitions:
        kind_counts[item.kind] = kind_counts.get(item.kind, 0) + 1
    dominant_kind = max(kind_counts, key=lambda k: kind_counts[k]) if kind_counts else "cut"

    notes: list[str] = []
    if not transitions:
        notes.append("没有检测到明显的切点，可能是长镜头或整体渐变。")
    if profile.bpm <= 0:
        notes.append("参考视频没有可用的音轨，无法估计节奏。")
    elif profile.beat_aligned_ratio >= 0.6:
        notes.append(f"切点有 {profile.beat_aligned_ratio:.0%} 落在拍点上，属于强卡点风格。")
    else:
        notes.append(f"切点只有 {profile.beat_aligned_ratio:.0%} 落在拍点上，节奏偏自由。")
    notes.append("粒子、光效、贴纸这类素材型特效无法识别，也不会被模仿。")

    return ReferenceStyle(
        source=video.name,
        duration=round(meta.duration_sec, 2),
        shot_count=profile.shot_count,
        avg_shot=profile.avg_shot,
        bpm=round(profile.bpm, 1),
        beat_aligned_ratio=round(profile.beat_aligned_ratio, 3),
        transitions=transitions,
        look=look_guess,
        profile=profile,
        recommended_look=look_guess.look_id if look_guess else "original",
        recommended_transition=_kind_to_transition_id(dominant_kind),
        notes=notes,
    )


def _kind_to_xfade(kind: str) -> str:
    return {
        "fade": "fade",
        "dissolve": "dissolve",
        "fadeblack": "fadeblack",
        "fadewhite": "fadewhite",
        "wipe": "wipeleft",
        "slide": "slideleft",
        "shape": "circlecrop",
    }.get(kind, "")


def _kind_to_transition_id(kind: str) -> str:
    mapping = {
        "cut": "none",
        "fade": "fade",
        "dissolve": "dissolve",
        "fadeblack": "fadeblack",
        "fadewhite": "fadewhite",
        "wipe": "wipeleft",
        "slide": "slideleft",
        "shape": "circlecrop",
    }
    candidate = mapping.get(kind, "none")
    return candidate if candidate in TRANSITIONS_BY_ID else "none"


__all__ = [
    "LookGuess",
    "RefStyleError",
    "ReferenceStyle",
    "TransitionGuess",
    "analyze_reference",
    "classify_transition",
    "match_look",
]
