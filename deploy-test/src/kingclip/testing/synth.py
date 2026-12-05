"""合成测试视频生成器。

用途：在没有真实录屏样本时，生成「时间轴完全已知」的测试视频，
用于验证抽帧、ROI、OCR、去重、级联抑制的端到端行为。

注意：合成样本只能验证**逻辑正确性**，不能代表真实录屏的识别准确率。
真实准确率必须在真人录屏 + 人工标注上测。

另有 `build_speed_reference()` 生成带明确慢动作段的参考视频，
用于验证慢动作检测与复制的逻辑（同样不代表真实素材效果）。
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
]


@dataclass
class SynthEvent:
    start: float
    end: float
    text: str
    event_type: str


# 默认时间轴：覆盖正常播报、连杀级联、团灭、一血、OCR 错字容错
DEFAULT_TIMELINE = [
    SynthEvent(6.0, 9.0, "二连击破", "double_kill"),
    SynthEvent(9.5, 12.0, "三连决胜", "triple_kill"),
    SynthEvent(20.0, 23.0, "团灭", "team_wipe"),
    SynthEvent(30.0, 32.5, "一血", "first_blood"),
    SynthEvent(34.0, 36.5, "二连击玻", "double_kill"),  # 故意错一个字
]


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    raise FileNotFoundError("找不到可用的中文字体（msyh/simhei/simsun）")


def _background(width: int, height: int) -> np.ndarray:
    """低局部对比的暗色背景，模拟游戏画面，避免门控误判。"""
    ys = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    xs = np.linspace(0, 1, width, dtype=np.float32)[None, :]
    base = 26 + 18 * ys + 8 * xs
    canvas = np.repeat(base[:, :, None], 3, axis=2).astype(np.uint8)
    rng = np.random.default_rng(7)
    noise = rng.normal(0, 2.2, (height, width, 1)).astype(np.float32)
    canvas = np.clip(canvas.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    return canvas


def _active(timeline: list[SynthEvent], t: float) -> SynthEvent | None:
    for event in timeline:
        if event.start <= t < event.end:
            return event
    return None


def build_video(
    out_path: str | Path,
    *,
    width: int = 1280,
    height: int = 720,
    fps: int = 30,
    duration: float = 40.0,
    timeline: list[SynthEvent] | None = None,
    crf: int = 22,
) -> dict:
    """生成 MP4（H.264 + 静音 AAC）并返回真值时间轴。"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    events = timeline if timeline is not None else DEFAULT_TIMELINE
    total_frames = int(round(duration * fps))

    bg_image = Image.fromarray(_background(width, height))
    # 位置与字号按真实 1080p 素材实测校准：
    # 播报文字中心在 y≈0.23H，字高约 0.042H（早期写成 0.165H 是错的，
    # 会让 ROI 估计与测试夹具一起偏，自洽但不真实）
    font = _load_font(max(18, int(height * 0.06)))

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-shortest", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    cx, cy = width / 2, height * 0.23
    try:
        for index in range(total_frames):
            t = index / fps
            event = _active(events, t)
            frame = bg_image.copy()
            if event is not None:
                drawer = ImageDraw.Draw(frame)
                drawer.text(
                    (cx, cy),
                    event.text,
                    font=font,
                    fill=(255, 214, 92),
                    anchor="mm",
                    stroke_width=max(2, font.size // 16),
                    stroke_fill=(20, 10, 0),
                )
            proc.stdin.write(np.asarray(frame, dtype=np.uint8).tobytes())
    finally:
        proc.stdin.close()
        proc.wait()

    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 生成合成视频失败，returncode={proc.returncode}")

    truth = {
        "video": str(out),
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "events": [
            {"start": e.start, "end": e.end, "text": e.text, "event_type": e.event_type}
            for e in events
        ],
    }
    (out.parent / f"{out.stem}.truth.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return truth


def build_speed_reference(
    out_path: str | Path,
    *,
    width: int = 640,
    height: int = 360,
    # 12fps 与检测器的默认采样率一致，否则「每 2 帧重复」会被跨帧采样抹平
    fps: int = 12,
    normal_sec: float = 4.0,
    slow_sec: float = 4.0,
    tail_sec: float = 4.0,
    factor: int = 2,
    crf: int = 20,
) -> dict:
    """生成带明确慢动作段的合成参考视频（时间轴完全已知）。

    慢动作的实现是「每 factor 帧复用同一位置」——这正是慢放靠重复帧拉长动作的
    本质。合成帧差为 0 或很小，检测算法应当能稳定找到这段。
    真值写进 `<stem>.truth.json`，包含 slow_segments 的起止与倍率。
    """
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    n1 = int(round(normal_sec * fps))
    n2 = int(round((normal_sec + slow_sec) * fps))
    total = n2 + int(round(tail_sec * fps))

    bg = Image.fromarray(_background(width, height))
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    if proc.stdin is None:
        raise RuntimeError("ffmpeg 管道不可用")
    try:
        for idx in range(total):
            if idx < n1:
                eff = idx
            elif idx < n2:
                eff = n1 + (idx - n1) // factor
            else:
                eff = n2 + (idx - n2)
            x = 20 + int(eff * 5) % (width - 100)
            frame = bg.copy()
            draw = ImageDraw.Draw(frame)
            y = height // 2
            draw.rectangle([x, y - 25, x + 60, y + 25], fill=(235, 70, 70))
            proc.stdin.write(np.asarray(frame, dtype=np.uint8).tobytes())
    finally:
        proc.stdin.close()
        proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 生成慢动作参考失败，returncode={proc.returncode}")

    truth = {
        "video": str(out),
        "width": width,
        "height": height,
        "fps": fps,
        "duration": round(total / fps, 3),
        "slow_segments": [
            {"start": round(normal_sec, 3),
             "end": round(normal_sec + slow_sec, 3),
             "factor": float(factor)}
        ],
    }
    (out.parent / f"{out.stem}.truth.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return truth
