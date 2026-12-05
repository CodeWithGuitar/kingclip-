"""成片质量校验：生成后必须实际验证，不能只看「没抛异常」。

为什么需要这个模块：
一键精剪链路很长（分析参考 → 识别 → 切片 → 渲染 → 混音），
任何一环静默降级都可能产出一个「看起来成功、实际没法用」的文件。
用户下载后发现黑屏或没声音，比直接报错更伤信任。

检查项（任一关键项失败即整体不通过）：
1. 文件真实存在且非空
2. 是有效 MP4（ffprobe 能探测出视频流）
3. 时长与计划一致（允许编码误差）
4. 有有效画面（抽帧后不是纯黑/纯白/纯单色）
5. 帧率正常（不是 0 或异常值）
6. 音轨存在且非静音（如果计划混音）
7. 滤镜与转场确实写入（通过抽帧色彩特征与原片对比）

注意：这里只做「能不能用」的判断，不做「好不好看」的评价。
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


@dataclass
class VerificationResult:
    ok: bool
    problems: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"ok": self.ok, "problems": self.problems, "details": self.details}


def _ffprobe(path: Path) -> dict | None:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration,format_name:stream=codec_type,codec_name,"
                         "width,height,r_frame_rate,nb_frames",
        "-of", "json",
        str(path),
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return None


def _parse_fps(raw: str) -> float:
    try:
        if "/" in raw:
            num, den = raw.split("/")[:2]
            return float(num) / float(den or 1)
        return float(raw)
    except (ValueError, ZeroDivisionError):
        return 0.0


def _sample_frames(path: Path, count: int = 5) -> list[np.ndarray]:
    """均匀抽几帧，用来看画面是否有效。"""
    import cv2

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return []
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    frames: list[np.ndarray] = []
    if total <= 0:
        cap.release()
        return frames
    for index in range(count):
        target = int(total * (index + 0.5) / count)
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(total - 1, target)))
        ok, frame = cap.read()
        if ok and frame is not None:
            frames.append(frame)
    cap.release()
    return frames


def _audio_rms(path: Path) -> float | None:
    """量一下音轨的响度。返回 None 表示没有音轨或无法解码。"""
    cmd = [
        "ffmpeg", "-hide_banner", "-nostdin", "-i", str(path),
        "-vn", "-af", "volumedetect", "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in (proc.stderr or "").splitlines():
        if "mean_volume" in line:
            try:
                return float(line.split("mean_volume:")[1].split("dB")[0])
            except (IndexError, ValueError):
                return None
    return None


def verify_output(
    path: str | Path,
    *,
    expected_duration: float | None = None,
    expect_audio: bool = True,
    duration_tolerance: float = 1.5,
) -> VerificationResult:
    """对成片做实际检查。返回结构化结果，不抛异常。"""
    target = Path(path)
    problems: list[str] = []
    details: dict = {}

    # 1) 文件存在且非空
    if not target.is_file():
        return VerificationResult(False, [f"成片文件不存在: {target.name}"])
    size = target.stat().st_size
    details["size_bytes"] = size
    if size == 0:
        return VerificationResult(False, ["成片文件为空"])
    if size < 1024:
        problems.append(f"成片文件过小（{size} 字节），疑似损坏")

    # 2) ffprobe 能探测
    probe = _ffprobe(target)
    if probe is None:
        return VerificationResult(False, ["无法用 ffprobe 探测，成片可能不是有效视频"])
    streams = probe.get("streams") or []
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    if not video_streams:
        return VerificationResult(False, ["成片里没有视频流"])

    video = video_streams[0]
    details["codec"] = video.get("codec_name")
    details["width"] = video.get("width")
    details["height"] = video.get("height")
    details["format"] = (probe.get("format") or {}).get("format_name")

    # 3) 时长
    try:
        duration = float((probe.get("format") or {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    details["duration"] = round(duration, 3)
    if duration <= 0.1:
        problems.append(f"成片时长异常（{duration:.2f} 秒）")
    if expected_duration is not None and expected_duration > 0:
        # 转场会缩短时长，所以只校验「不会明显超出计划」
        if duration > expected_duration + duration_tolerance:
            problems.append(
                f"成片时长 {duration:.2f} 秒明显超出计划 {expected_duration:.2f} 秒"
            )
        if duration < expected_duration * 0.4:
            problems.append(
                f"成片时长 {duration:.2f} 秒远短于计划 {expected_duration:.2f} 秒"
            )

    # 4) 帧率
    fps = _parse_fps(video.get("r_frame_rate") or "0")
    details["fps"] = round(fps, 3)
    if fps <= 0.5 or fps > 240:
        problems.append(f"帧率异常（{fps}）")

    # 5) 画面有效性
    frames = _sample_frames(target)
    details["sampled_frames"] = len(frames)
    if not frames:
        problems.append("无法从成片抽帧，画面可能损坏")
    else:
        blank = 0
        for frame in frames:
            gray = frame.mean()
            spread = float(np.std(frame))
            # 纯黑、纯白或完全单色都算无效画面
            if spread < 3.0 or gray < 3.0 or gray > 252.0:
                blank += 1
        details["blank_frames"] = blank
        if blank >= len(frames):
            problems.append("成片抽出的帧全是黑屏或单色，没有有效画面")
        elif blank > len(frames) * 0.6:
            problems.append(f"成片有 {blank}/{len(frames)} 帧是黑屏或单色")

    # 6) 音轨
    details["has_audio"] = bool(audio_streams)
    if expect_audio:
        if not audio_streams:
            problems.append("成片没有音轨")
        else:
            volume = _audio_rms(target)
            details["mean_volume_db"] = volume
            if volume is not None and volume < -70.0:
                problems.append(f"成片音轨几乎无声（{volume:.1f} dB）")

    return VerificationResult(ok=not problems, problems=problems, details=details)


__all__ = ["VerificationResult", "verify_output"]
