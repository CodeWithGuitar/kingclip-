"""视频元数据探测（ffprobe 封装）。"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


class ProbeError(RuntimeError):
    """ffprobe 探测失败。"""


@dataclass(frozen=True)
class VideoMeta:
    path: str
    width: int
    height: int
    duration_sec: float
    fps: float
    codec: str
    pix_fmt: str
    rotation: int = 0
    has_audio: bool = False
    # 音轨时长。成片长度要跟参考视频的音乐走，所以必须单独量音轨而不是用容器时长。
    # 无音轨或读不到时为 0.0。
    audio_duration_sec: float = 0.0
    bit_rate: int = 0
    size_bytes: int = 0

    @property
    def display_size(self) -> tuple[int, int]:
        """按 ffmpeg 自动旋转后的显示尺寸。"""
        if abs(self.rotation) % 180 == 90:
            return self.height, self.width
        return self.width, self.height

    @property
    def aspect_ratio(self) -> float:
        w, h = self.display_size
        return w / h if h else 0.0

    def as_dict(self) -> dict:
        w, h = self.display_size
        return {
            "path": self.path,
            "width": w,
            "height": h,
            "coded_width": self.width,
            "coded_height": self.height,
            "rotation": self.rotation,
            "duration_sec": round(self.duration_sec, 3),
            "fps": round(self.fps, 3),
            "codec": self.codec,
            "pix_fmt": self.pix_fmt,
            "has_audio": self.has_audio,
            "audio_duration_sec": round(self.audio_duration_sec, 3),
            "bit_rate": self.bit_rate,
            "size_bytes": self.size_bytes,
        }


def _parse_fraction(value: str | None) -> float:
    if not value or value == "0/0":
        return 0.0
    if "/" in value:
        num, den = value.split("/", 1)
        try:
            return float(num) / float(den) if float(den) else 0.0
        except ValueError:
            return 0.0
    try:
        return float(value)
    except ValueError:
        return 0.0


def _extract_rotation(stream: dict) -> int:
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            try:
                return int(float(side["rotation"]))
            except (TypeError, ValueError):
                continue
    tag = (stream.get("tags") or {}).get("rotate")
    if tag:
        try:
            return int(float(tag))
        except (TypeError, ValueError):
            return 0
    return 0


def ensure_ffmpeg() -> None:
    for exe in ("ffmpeg", "ffprobe"):
        if shutil.which(exe) is None:
            raise ProbeError(f"未找到 {exe}，请先安装 FFmpeg 并加入 PATH")


def probe(path: str | Path) -> VideoMeta:
    """读取视频元数据。失败抛 ProbeError。"""
    video = Path(path)
    if not video.exists():
        raise ProbeError(f"文件不存在: {video}")
    if video.stat().st_size == 0:
        raise ProbeError(f"文件为空: {video}")

    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        video.resolve().as_posix(),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except FileNotFoundError as exc:
        raise ProbeError("未找到 ffprobe，请先安装 FFmpeg 并加入 PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise ProbeError("ffprobe 超时（文件可能损坏）") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        raise ProbeError(f"ffprobe 失败: {detail[-1] if detail else '未知错误'}")

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ProbeError("ffprobe 输出无法解析") from exc

    streams = data.get("streams") or []
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        raise ProbeError("文件中没有视频流")

    fmt = data.get("format") or {}
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise ProbeError("无法获取视频分辨率")

    fps = _parse_fraction(video_stream.get("avg_frame_rate")) or _parse_fraction(
        video_stream.get("r_frame_rate")
    )
    duration = 0.0
    for raw in (video_stream.get("duration"), fmt.get("duration")):
        try:
            duration = float(raw)
            if duration > 0:
                break
        except (TypeError, ValueError):
            continue

    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    audio_duration = 0.0
    if audio_stream is not None:
        for raw in (audio_stream.get("duration"), fmt.get("duration")):
            try:
                audio_duration = float(raw)
                if audio_duration > 0:
                    break
            except (TypeError, ValueError):
                continue

    return VideoMeta(
        path=str(video.resolve()),
        width=width,
        height=height,
        duration_sec=duration,
        fps=fps,
        codec=str(video_stream.get("codec_name") or ""),
        pix_fmt=str(video_stream.get("pix_fmt") or ""),
        rotation=_extract_rotation(video_stream),
        has_audio=audio_stream is not None,
        audio_duration_sec=audio_duration,
        bit_rate=int(float(fmt.get("bit_rate") or 0)),
        size_bytes=int(float(fmt.get("size") or video.stat().st_size)),
    )
