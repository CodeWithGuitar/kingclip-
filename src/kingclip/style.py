"""参考视频风格分析：把「剪得好」拆成可复用的数字。

只拆四样东西 —— 切点、镜头时长、BPM、节拍网格。
理由：这四样能从成片像素和音轨里**可靠地反推出来**，
而特效、贴纸、运镜藏在原作者的工程文件里，反推不出来。假装能拆是骗人。

分析结果存成 StyleProfile(JSON)，下游 restyle 只依赖这个文件，
所以风格可以离线算一次、反复套用。
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from kingclip.video.probe import VideoMeta, probe
from kingclip.video.sampler import iter_frames

# 切点检测：缩到这个尺寸再比，既快又抗噪
CUT_THUMB = (48, 27)
DEFAULT_SAMPLE_FPS = 8.0
# 相邻切点的最小间隔，避免把一个转场拆成两个切点
MIN_SHOT_SEC = 0.30
# 切点对齐拍点的容差
BEAT_TOLERANCE = 0.10


class StyleError(RuntimeError):
    """风格分析失败。"""


@dataclass
class StyleProfile:
    source: str
    duration: float
    fps: float
    # 参考视频的音轨时长。成片长度要跟它走（没有音轨时退回容器时长）。
    music_sec: float = 0.0
    cut_points: list[float] = field(default_factory=list)
    shot_durations: list[float] = field(default_factory=list)
    bpm: float = 0.0
    beat_times: list[float] = field(default_factory=list)
    beat_aligned_ratio: float = 0.0

    @property
    def shot_count(self) -> int:
        return len(self.shot_durations)

    @property
    def avg_shot(self) -> float:
        return round(sum(self.shot_durations) / len(self.shot_durations), 3) if self.shot_durations else 0.0

    def as_dict(self) -> dict:
        return {
            "source": self.source,
            "duration": round(self.duration, 3),
            "music_sec": round(self.music_sec, 3),
            "fps": round(self.fps, 3),
            "cut_points": [round(t, 3) for t in self.cut_points],
            "shot_durations": [round(d, 3) for d in self.shot_durations],
            "bpm": round(self.bpm, 1),
            "beat_times": [round(t, 3) for t in self.beat_times],
            "beat_count": len(self.beat_times),
            "beat_aligned_ratio": round(self.beat_aligned_ratio, 3),
            "shot_count": self.shot_count,
            "avg_shot": self.avg_shot,
        }

    def to_json(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return target

    @classmethod
    def from_json(cls, path: str | Path) -> StyleProfile:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            source=raw.get("source", ""),
            duration=float(raw.get("duration", 0.0)),
            # 旧样式文件没有 music_sec，退回容器时长（大多数参考视频两者相等）
            music_sec=float(raw.get("music_sec") or raw.get("duration") or 0.0),
            fps=float(raw.get("fps", 0.0)),
            cut_points=[float(x) for x in raw.get("cut_points", [])],
            shot_durations=[float(x) for x in raw.get("shot_durations", [])],
            bpm=float(raw.get("bpm", 0.0)),
            beat_times=[float(x) for x in raw.get("beat_times", [])],
            beat_aligned_ratio=float(raw.get("beat_aligned_ratio", 0.0)),
        )


def detect_cuts(
    meta: VideoMeta,
    *,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
    threshold_k: float = 4.0,
    min_shot: float = MIN_SHOT_SEC,
) -> list[float]:
    """检测硬切点。

    做法：降采样成小灰度图，算相邻帧的平均绝对差。硬切会形成尖峰，
    渐变（镜头晃动、技能光效）不会。阈值用「中位数 + k×MAD」自适应，
    比固定阈值更能适应不同画质。
    """
    diffs: list[tuple[float, float]] = []  # (timestamp, diff)
    prev: np.ndarray | None = None
    for frame in iter_frames(meta, fps=sample_fps):
        thumb = cv2.resize(frame.image, CUT_THUMB, interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY).astype(np.float32)
        if prev is not None:
            diffs.append((frame.timestamp, float(np.mean(np.abs(gray - prev)))))
        prev = gray

    if len(diffs) < 3:
        return []

    values = np.array([d for _t, d in diffs], dtype=np.float32)
    median = float(np.median(values))
    mad = float(np.median(np.abs(values - median))) or 1e-6
    threshold = max(median + threshold_k * mad, median * 3.0, 6.0)

    cuts: list[float] = []
    for timestamp, value in diffs:
        if value < threshold:
            continue
        if cuts and timestamp - cuts[-1] < min_shot:
            continue
        cuts.append(round(timestamp, 3))
    return cuts


def _read_wav_mono(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as fh:
        channels = fh.getnchannels()
        rate = fh.getframerate()
        raw = fh.readframes(fh.getnframes())
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, rate


def extract_audio_wav(video: str | Path, out_wav: Path) -> Path:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", str(Path(video).resolve()),
        "-vn", "-ac", "1", "-ar", "22050", "-c:a", "pcm_s16le",
        str(out_wav.resolve()),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except FileNotFoundError as exc:
        raise StyleError("未找到 ffmpeg，无法提取音轨") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-2:]
        raise StyleError("提取音轨失败: " + "; ".join(tail or ["未知错误"]))
    return out_wav


def estimate_bpm_from_audio(
    samples: np.ndarray, rate: int, *, min_bpm: float = 60.0, max_bpm: float = 200.0
) -> tuple[float, list[float]]:
    """从音频估计 BPM 与节拍时间点。

    做法：能量包络 → 正向差分得 onset → 在 60~200 BPM 对应的滞后范围内做自相关，
    取峰值作为周期；再用相位搜索把节拍网格对齐到最强的 onset 上。
    """
    if samples.size == 0 or rate <= 0:
        raise StyleError("音频为空，无法估计 BPM")

    hop = int(rate * 0.01)
    if hop < 1:
        raise StyleError("采样率过低")
    frames = samples.size // hop
    if frames < 32:
        raise StyleError("音频太短，无法估计 BPM")

    energy = np.array(
        [float(np.sqrt(np.mean(samples[i * hop:(i + 1) * hop] ** 2))) for i in range(frames)],
        dtype=np.float32,
    )
    onset = np.maximum(0.0, np.diff(energy))
    if onset.max() <= 0:
        return 0.0, []

    onset = onset / onset.max()
    hop_sec = hop / rate

    min_lag = max(1, int(round(60.0 / max_bpm / hop_sec)))
    max_lag = min(len(onset) - 1, int(round(60.0 / min_bpm / hop_sec)))
    if max_lag <= min_lag:
        raise StyleError("音频太短，无法覆盖目标 BPM 范围")

    best_lag, best_score = min_lag, -1.0
    for lag in range(min_lag, max_lag + 1):
        a = onset[:-lag]
        b = onset[lag:]
        denom = float(np.sqrt(np.sum(a * a) * np.sum(b * b))) or 1e-9
        score = float(np.sum(a * b) / denom)
        if score > best_score:
            best_lag, best_score = lag, score

    period = best_lag * hop_sec
    bpm = 60.0 / period

    # 相位搜索：把节拍网格挪到 onset 最强处
    best_offset, best_phase = 0.0, -1.0
    for step in range(best_lag):
        offset = step * hop_sec
        idx = np.arange(step, len(onset), best_lag)
        score = float(onset[idx].sum()) if idx.size else 0.0
        if score > best_phase:
            best_offset, best_phase = offset, score

    total = len(onset) * hop_sec
    beats = []
    t = best_offset
    while t <= total:
        beats.append(round(float(t), 3))
        t += period
    return round(bpm, 1), beats


def _beat_alignment(cuts: list[float], beats: list[float], tolerance: float = BEAT_TOLERANCE) -> float:
    if not cuts or not beats:
        return 0.0
    beat_arr = np.array(beats, dtype=np.float32)
    hits = 0
    for cut in cuts:
        idx = int(np.argmin(np.abs(beat_arr - cut)))
        if abs(float(beat_arr[idx]) - cut) <= tolerance:
            hits += 1
    return round(hits / len(cuts), 3)


def analyze_style(video_path: str | Path, *, sample_fps: float = DEFAULT_SAMPLE_FPS) -> StyleProfile:
    """分析参考视频，得到可复用的剪辑风格。"""
    video = Path(video_path)
    meta = probe(video)

    cuts = detect_cuts(meta, sample_fps=sample_fps)
    boundaries = [0.0, *cuts, meta.duration_sec]
    durations = [
        round(b - a, 3) for a, b in zip(boundaries, boundaries[1:], strict=False) if b - a > 0.05
    ]

    bpm, beats = 0.0, []
    if meta.has_audio:
        with tempfile.TemporaryDirectory() as tmp:
            wav = extract_audio_wav(video, Path(tmp) / "a.wav")
            samples, rate = _read_wav_mono(wav)
        bpm, beats = estimate_bpm_from_audio(samples, rate)

    return StyleProfile(
        source=str(video),
        duration=round(meta.duration_sec, 3),
        music_sec=round(meta.audio_duration_sec or meta.duration_sec, 3),
        fps=meta.fps,
        cut_points=cuts,
        shot_durations=durations,
        bpm=bpm,
        beat_times=beats,
        beat_aligned_ratio=_beat_alignment(cuts, beats),
    )


def summarize(profile: StyleProfile) -> str:
    """人类可读摘要，用于命令行与调试。"""
    if not profile.shot_durations:
        return "没有检测到镜头切分"
    shortest = min(profile.shot_durations)
    longest = max(profile.shot_durations)
    lines = [
        f"镜头数 {profile.shot_count}，平均 {profile.avg_shot:.2f}s "
        f"（最短 {shortest:.2f}s / 最长 {longest:.2f}s）",
        f"BPM {profile.bpm:.0f}，节拍点 {len(profile.beat_times)} 个，"
        f"切点落在拍上 {profile.beat_aligned_ratio:.0%}",
    ]
    median = sorted(profile.shot_durations)[len(profile.shot_durations) // 2]
    lines.append(f"中位镜头 {median:.2f}s " + ("→ 快节奏" if median < 1.5 else "→ 中慢节奏"))
    return "\n".join(lines)


def beat_grid(profile: StyleProfile) -> list[float]:
    """返回节拍网格；没有音频时退化为等间隔（按中位镜头时长）。"""
    if profile.beat_times:
        return profile.beat_times
    if not profile.shot_durations:
        return []
    step = sorted(profile.shot_durations)[len(profile.shot_durations) // 2]
    count = int(math.floor(profile.duration / step)) + 1
    return [round(i * step, 3) for i in range(count)]
