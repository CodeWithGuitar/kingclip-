"""流式抽帧：FFmpeg 解码 → rawvideo 管道 → numpy，不落盘、不整段载入。"""

from __future__ import annotations

import contextlib
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np

from kingclip.video.probe import VideoMeta


class SamplerError(RuntimeError):
    """抽帧过程失败。"""


@dataclass
class Frame:
    index: int
    timestamp: float
    image: np.ndarray

    @property
    def shape(self) -> tuple[int, int]:
        return self.image.shape[1], self.image.shape[0]


def _target_size(meta: VideoMeta, scale_width: int) -> tuple[int, int]:
    width, height = meta.display_size
    if scale_width and scale_width != width:
        target_w = int(scale_width)
        target_h = int(round(height * target_w / width / 2) * 2)
        return target_w, max(2, target_h)
    return width, height


def _build_command(
    meta: VideoMeta,
    *,
    fps: float,
    scale_width: int,
    start: float,
    duration: float | None,
    crop_rect: tuple[int, int, int, int] | None,
) -> tuple[list[str], int, int]:
    filters = [f"fps={fps:.6f}"]
    if crop_rect is not None:
        crop_x, crop_y, crop_width, crop_height = crop_rect
        source_width, source_height = meta.display_size
        if (
            crop_x < 0 or crop_y < 0 or crop_width < 1 or crop_height < 1
            or crop_x + crop_width > source_width
            or crop_y + crop_height > source_height
        ):
            raise ValueError("crop_rect 超出视频画面范围")
        # 先按目标帧率丢帧，再在 FFmpeg 内裁剪；Python 只接收需要分析的小区域。
        filters.append(f"crop={crop_width}:{crop_height}:{crop_x}:{crop_y}:exact=1")
        width, height = crop_width, crop_height
        if scale_width and scale_width != width:
            target_w = int(scale_width)
            target_h = int(round(height * target_w / width / 2) * 2)
            filters.append(f"scale={target_w}:{max(2, target_h)}:flags=bicubic")
            width, height = target_w, max(2, target_h)
    else:
        width, height = _target_size(meta, scale_width)
        if (width, height) != tuple(meta.display_size):
            filters.append(f"scale={width}:{height}:flags=bicubic")

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    # 输入端 seek 比输出端 seek 快得多；配合 -t 精确截取区间
    if start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", meta.path]
    if duration is not None and duration > 0:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += [
        "-an",
        "-sn",
        "-dn",
        "-vf",
        ",".join(filters),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "pipe:1",
    ]
    return cmd, width, height


def _read_exact(stream, size: int) -> bytes | None:
    """从管道读满 size 字节；EOF 返回 None。"""
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


# 抽帧看门狗超时（秒）。单个视频解析不该超过这么久；
# 超时说明文件损坏或编码异常，继续等只会堵死队列。
FRAME_WATCHDOG_SEC = 180


def _kill_if_alive(proc: subprocess.Popen) -> None:
    """看门狗触发：强杀卡死的 ffmpeg。"""
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass


def iter_frames(
    meta: VideoMeta,
    *,
    fps: float = 2.0,
    scale_width: int = 0,
    start: float = 0.0,
    duration: float | None = None,
    max_frames: int = 0,
    crop_rect: tuple[int, int, int, int] | None = None,
) -> Iterator[Frame]:
    """按 fps 流式抽帧；可在 FFmpeg 内先裁剪 ROI，避免整帧经管道传给 Python。"""
    cmd, width, height = _build_command(
        meta, fps=fps, scale_width=scale_width, start=start, duration=duration,
        crop_rect=crop_rect,
    )
    frame_bytes = width * height * 3

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=frame_bytes * 2,
    )
    assert proc.stdout is not None and proc.stderr is not None

    errors: list[bytes] = []

    def _drain() -> None:
        for line in proc.stderr:  # type: ignore[union-attr]
            errors.append(line)
            del errors[:-20]  # 只保留最后 20 行

    drainer = threading.Thread(target=_drain, daemon=True)
    drainer.start()

    produced = 0
    # 看门狗：损坏或卡死的视频会让 ffmpeg 永久挂住，
    # 单 worker 架构下一个卡死的任务会把整个队列堵死，所以必须有硬超时。
    watchdog = threading.Timer(FRAME_WATCHDOG_SEC, _kill_if_alive, args=(proc,))
    watchdog.daemon = True
    watchdog.start()
    try:
        while True:
            if proc.poll() is not None and proc.stdout is not None:
                # ffmpeg 已退出（例如被看门狗杀掉），不再阻塞读管道
                break
            buf = _read_exact(proc.stdout, frame_bytes)
            if buf is None:
                break
            image = np.frombuffer(buf, dtype=np.uint8).reshape(height, width, 3)
            yield Frame(index=produced, timestamp=start + produced / fps, image=image)
            produced += 1
            if max_frames and produced >= max_frames:
                break
    finally:
        watchdog.cancel()
        if proc.poll() is None:
            proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=10)
        drainer.join(timeout=2)

    if produced == 0:
        tail = b"".join(errors).decode("utf-8", "replace").strip()
        raise SamplerError(f"未能解出任何帧: {tail or 'ffmpeg 无输出'}")
