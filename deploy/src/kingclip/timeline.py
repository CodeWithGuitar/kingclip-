"""时间轴渲染：把精剪草稿渲染成真实成片（含滤镜与转场）。

为什么需要单独一个模块：
自动粗剪走的是「按锚点切 → stream copy 拼接」，追求速度。
精剪是另一条路径：用户改了裁切点、顺序、速度、滤镜、转场，
必须重新编码，而且相邻片段之间可能要做 xfade 转场。

实现策略（刻意保守）：
1. 每个片段单独编码，滤镜在这一步写入（同一批参数，便于后续拼接）。
2. 如果所有转场都是 none，走 concat demuxer + stream copy，最快且无损。
3. 只要有一个转场不是 none，改走 filter_complex + xfade 链，重编码一次。
   xfade 需要两个输入都是确定帧率的解码流，所以先统一 fps 与像素格式。

关于转场时长的取舍：
xfade 会让总时长缩短（每处转场吃掉 duration 秒）。这是物理事实，
不是 bug——真实剪辑软件也是这样。所以返回值里会给出实际时长。
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from kingclip.clip import ClipConfig, ClipError, ClipPlan, concat_segments, cut_segment
from kingclip.looks import transition_name


@dataclass
class TimelineClip:
    """精剪草稿里的一个片段。时间都是相对原片的秒数。"""

    clip_id: str
    video: str
    start: float
    end: float
    speed: float = 1.0
    look: str = "original"
    transition: str = "none"
    label: str = ""
    source_events: list[dict] = field(default_factory=list)


@dataclass
class RenderResult:
    output: Path
    duration: float
    clip_count: int
    used_transition: bool


def _probe_fps(video: str) -> float:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", video,
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60
    )
    raw = (proc.stdout or "").strip()
    try:
        if "/" in raw:
            num, den = raw.split("/")[:2]
            value = float(num) / float(den or 1)
        else:
            value = float(raw)
    except (ValueError, ZeroDivisionError):
        return 30.0
    return value if 1.0 <= value <= 240.0 else 30.0


def _concat_with_transitions(
    segments: list[Path],
    transitions: list[str],
    out_path: Path,
    *,
    fps: float,
    width: int,
    height: int,
) -> Path:
    """用 xfade 链拼接。transitions[i] 是第 i 段与第 i+1 段之间的转场 id。"""
    inputs: list[str] = []
    for seg in segments:
        inputs.extend(["-i", str(seg)])

    # 每段统一 fps / 像素格式 / SAR，否则 xfade 会拒绝参数不一致的输入
    chains: list[str] = []
    for index in range(len(segments)):
        chains.append(
            f"[{index}:v]fps={fps:.6f},scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v{index}]"
        )

    # 依次叠加 xfade。累计时长要扣掉已经消耗的转场时间。
    current = "v0"
    elapsed = 0.0
    for index in range(len(segments) - 1):
        trans = transition_name(transitions[index])
        seg_duration = _duration(segments[index])
        elapsed += seg_duration
        next_label = f"x{index + 1}"
        if trans:
            offset = max(0.0, elapsed - _transition_duration(trans))
            chains.append(
                f"[{current}][v{index + 1}]xfade=transition={trans}:"
                f"duration={_transition_duration(trans):.3f}:offset={offset:.3f}[{next_label}]"
            )
            elapsed = offset
        else:
            chains.append(f"[{current}][v{index + 1}]concat=n=2:v=1:a=0[{next_label}]")
        current = next_label

    filter_complex = ";".join(chains)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", f"[{current}]",
        # 用 clip.py 的编码器降级链：云端沙箱可能没有 libx264
        *_timeline_encoder_args(),
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800
    )
    if proc.returncode != 0:
        raise ClipError(f"转场渲染失败: {(proc.stderr or '').strip()[:300]}")
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise ClipError("转场渲染后文件为空")
    return out_path


def _duration(path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", str(path),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60
    )
    try:
        return max(0.0, float((proc.stdout or "").strip()))
    except ValueError:
        return 0.0


def _transition_duration(xfade_name: str) -> float:
    """xfade 的 duration 必须小于两个输入中较短的那个，0.5 秒在短视频里也安全。"""
    return 0.5 if xfade_name else 0.0


def _timeline_encoder_args() -> list[str]:
    """时间轴渲染用的编码器参数，走与 clip.py 相同的降级链。"""
    from kingclip.clip import _encoder_args

    class _Cfg:
        preset = "medium"
        crf = 20
        max_bitrate = "8M"

    return _encoder_args(_Cfg())


def render_timeline(
    clips: list[TimelineClip],
    out_path: Path,
    *,
    config: ClipConfig,
    work_dir: Path,
    width: int = 1280,
    height: int = 720,
    fps: float = 30.0,
) -> RenderResult:
    """把精剪草稿渲染成成片。"""
    if not clips:
        raise ClipError("草稿里没有片段，无法渲染")

    work_dir = Path(work_dir)
    seg_dir = work_dir / "timeline"
    seg_dir.mkdir(parents=True, exist_ok=True)

    segments: list[Path] = []
    transitions: list[str] = []
    for index, clip in enumerate(clips):
        if clip.end <= clip.start:
            raise ClipError(f"片段 {clip.clip_id} 的出点必须晚于入点")
        plan = ClipPlan(
            event_type="edit",
            event_time=clip.start,
            start=clip.start,
            end=clip.end,
            label=clip.label,
            source_events=list(clip.source_events),
        )
        seg_path = seg_dir / f"seg_{index:03d}.mp4"
        cut_segment(
            clip.video,
            plan,
            seg_path,
            config,
            speed=max(1.0, min(2.0, clip.speed)),
            look=clip.look,
        )
        segments.append(seg_path)
        transitions.append(clip.transition)

    used_transition = any(transition_name(t) for t in transitions[:-1])
    if len(segments) == 1:
        # 单片段：直接从临时路径搬到目标路径，避免多一次转码
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if segments[0].resolve() != out_path.resolve():
            out_path.write_bytes(segments[0].read_bytes())
    elif used_transition:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        _concat_with_transitions(
            segments, transitions, out_path, fps=fps, width=width, height=height
        )
    else:
        concat_segments(segments, out_path)

    return RenderResult(
        output=out_path,
        duration=round(_duration(out_path), 3),
        clip_count=len(clips),
        used_transition=used_transition,
    )


__all__ = ["RenderResult", "TimelineClip", "render_timeline"]
