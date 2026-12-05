"""V0.2 片段裁剪：把事件时间点变成一段可播放的视频。

两个容易做错的地方
------------------
1. **前摇要比后摇长**。播报出现在击杀之后 1~2 秒，若前后对称取，片段会从
   "击杀已经打完"开始，看不到最精彩的部分。
2. **同一场战斗只能出一段**。级联抑制已经合并了连杀播报，但跨类型的相邻事件
   （如团灭紧跟五连）仍可能产生重叠片段，必须在规划阶段合并，否则用户会看到重复内容。
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from kingclip.config import ClipConfig
from kingclip.conform import VideoSpec, fit_filter
from kingclip.detect.dedupe import Event
from kingclip.looks import look_filters
from kingclip.subtitle import build_ass, event_title_entries
from kingclip.video.probe import VideoMeta, probe

# 片头片尾允许的时长误差（秒）。低于这个值说明裁剪点基本准确。
DURATION_TOLERANCE = 0.35
# 音视频时长差容忍度（秒），作为音画同步的近似指标
AV_SYNC_TOLERANCE = 0.10


class ClipError(RuntimeError):
    """片段裁剪失败。"""


@dataclass
class ClipPlan:
    event_type: str
    event_time: float
    start: float
    end: float
    label: str = ""
    merged_types: list[str] = field(default_factory=list)
    anchor_time: float | None = None
    source_events: list[dict] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return round(self.end - self.start, 3)

    def as_dict(self) -> dict:
        return {
            "event_type": self.event_type,
            "label": self.label,
            "event_time": round(self.event_time, 2),
            "anchor_time": round(self.anchor_time, 2) if self.anchor_time is not None else None,
            "start": round(self.start, 2),
            "end": round(self.end, 2),
            "duration": self.duration,
            "merged_types": self.merged_types,
            "source_events": self.source_events,
        }


@dataclass
class SegmentResult:
    plan: ClipPlan
    path: Path
    duration: float
    has_audio: bool
    source_duration: float

    @property
    def duration_error(self) -> float:
        return round(abs(self.duration - self.plan.duration), 3)


@dataclass
class ClipResult:
    plans: list[ClipPlan]
    segments: list[SegmentResult]
    output_path: Path | None
    total_duration: float

    def as_dict(self) -> dict:
        segments = []
        output_time = 0.0
        for idx, segment in enumerate(self.segments):
            item = {
                **segment.plan.as_dict(),
                "clip_id": f"segment_{idx:03d}",
                "output_start": round(output_time, 3),
                "output_end": round(output_time + segment.duration, 3),
                "path": str(segment.path),
                "measured_duration": round(segment.duration, 3),
                "duration_error": segment.duration_error,
                "has_audio": segment.has_audio,
                "av_offset": round(segment.duration - segment.source_duration, 3),
            }
            segments.append(item)
            output_time += segment.duration
        return {
            "plan_count": len(self.plans),
            "segment_count": len(self.segments),
            "output": str(self.output_path) if self.output_path else None,
            "total_duration": round(self.total_duration, 2),
            "segments": segments,
        }


def load_events(path: str | Path) -> list[Event]:
    """从 analyze 产出的 events.json 读取事件。"""
    target = Path(path)
    if not target.exists():
        raise ClipError(f"事件文件不存在: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ClipError(f"事件文件不是合法 JSON: {target}") from exc
    events = []
    for raw in data.get("events", []):
        events.append(
            Event(
                timestamp=float(raw["timestamp"]),
                event_type=raw["event_type"],
                label=raw.get("label", raw["event_type"]),
                tier=int(raw.get("tier", 0)),
                confidence=float(raw.get("confidence", 0.0)),
                raw_text=raw.get("raw_text", ""),
                frame_index=int(raw.get("frame_index", 0)),
                end_timestamp=float(raw.get("end_timestamp", raw["timestamp"])),
                screenshot_path=raw.get("screenshot_path"),
                needs_review=bool(raw.get("needs_review", False)),
                anchor_source=str(raw.get("anchor_source", "broadcast")),
                change_count=int(raw.get("change_count", 1)),
                uncertain_start=(
                    float(raw["uncertain_start"])
                    if raw.get("uncertain_start") is not None else None
                ),
                uncertain_end=(
                    float(raw["uncertain_end"])
                    if raw.get("uncertain_end") is not None else None
                ),
            )
        )
    return events


def plan_clips(
    events: list[Event], config: ClipConfig, video_duration: float
) -> list[ClipPlan]:
    """把事件时间点展开成片段区间，并合并重叠部分。纯函数。"""
    if video_duration <= 0:
        raise ClipError("视频时长无效，无法规划片段")
    if not events:
        return []

    plans: list[ClipPlan] = []
    for event_index, event in enumerate(events):
        pre = config.pre_for(event.event_type)
        post = config.post_for(event.event_type)
        lag = config.broadcast_lag_sec if event.anchor_source == "broadcast" else 0.0
        anchor_time = max(0.0, event.timestamp - lag)
        interval_start = event.uncertain_start
        interval_end = event.uncertain_end
        start = max(0.0, (interval_start if interval_start is not None else anchor_time) - pre)
        end = min(video_duration, (interval_end if interval_end is not None else event.timestamp) + post)
        if end - start < config.min_segment_sec:
            continue
        source_event = {
            "id": event_index,
            "event_type": event.event_type,
            "label": event.label or event.event_type,
            "timestamp": round(event.timestamp, 2),
            "anchor_time": round(anchor_time, 2),
            "anchor_source": event.anchor_source,
            "confidence": round(event.confidence, 4),
            "needs_review": event.needs_review or event.change_count > 1,
            "change_count": event.change_count,
            "uncertain_start": (
                round(interval_start, 2) if interval_start is not None else None
            ),
            "uncertain_end": round(interval_end, 2) if interval_end is not None else None,
            "raw_text": event.raw_text,
        }
        plans.append(
            ClipPlan(
                event_type=event.event_type,
                event_time=event.timestamp,
                start=start,
                end=end,
                label=event.label or event.event_type,
                merged_types=[event.event_type],
                anchor_time=anchor_time,
                source_events=[source_event],
            )
        )

    plans.sort(key=lambda p: p.start)

    if config.merge_overlap and plans:
        merged: list[ClipPlan] = [plans[0]]
        for plan in plans[1:]:
            last = merged[-1]
            if plan.start <= last.end + config.merge_gap_sec + 1e-6:
                last.end = max(last.end, plan.end)
                last.event_time = min(last.event_time, plan.event_time)
                last.anchor_time = min(
                    last.anchor_time if last.anchor_time is not None else last.event_time,
                    plan.anchor_time if plan.anchor_time is not None else plan.event_time,
                )
                last.source_events.extend(plan.source_events)
                if plan.event_type not in last.merged_types:
                    last.merged_types.append(plan.event_type)
                    last.event_type = "+".join(last.merged_types)
                    if plan.label and plan.label not in last.label:
                        last.label = f"{last.label} · {plan.label}" if last.label else plan.label
                continue
            merged.append(plan)
        plans = merged

    if config.max_total_sec > 0:
        kept: list[ClipPlan] = []
        total = 0.0
        for plan in plans:
            if total + plan.duration > config.max_total_sec + 1e-6:
                break
            kept.append(plan)
            total += plan.duration
        plans = kept

    return plans


def _run(cmd: list[str], cwd: Path | None = None) -> None:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1800,
            cwd=cwd,
        )
    except FileNotFoundError as exc:
        raise ClipError("未找到 ffmpeg，请确认已安装并在 PATH 中") from exc
    except subprocess.TimeoutExpired as exc:
        raise ClipError("ffmpeg 执行超时（视频可能损坏或过大）") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-3:]
        raise ClipError("ffmpeg 执行失败: " + "; ".join(tail or ["未知错误"]))


def _double_bitrate(value: str) -> str:
    """把 "8M" / "8000k" 这类写法翻倍，用作 bufsize。"""
    value = value.strip()
    if not value:
        return ""
    suffix = value[-1].upper()
    if suffix in ("K", "M"):
        try:
            return f"{int(float(value[:-1]) * 2)}{suffix}"
        except ValueError:
            return value
    return value


# 编码器降级链：优先 libx264（画质与体积最好），
# 云端沙箱的 ffmpeg 可能编译时没带 libx264，这时退到内置编码器，
# 否则整个剪辑链路会在「Encoder not found」上全线失败。
_ENCODER_FALLBACKS: tuple[tuple[str, ...], ...] = (
    ("-c:v", "libx264", "-preset", "{preset}", "-crf", "{crf}"),
    ("-c:v", "libopenh264", "-b:v", "{bitrate}"),
    ("-c:v", "mpeg4", "-q:v", "3"),
    ("-c:v", "libvpx-vp9", "-crf", "{crf}", "-b:v", "0"),
)
_available_encoder: str | None = None


def _pick_encoder() -> tuple[str, ...]:
    """探测本机 ffmpeg 支持哪个编码器，结果缓存。"""
    global _available_encoder
    if _available_encoder is not None:
        return _available_encoder

    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=60,
        )
        listing = proc.stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        listing = ""

    for template in _ENCODER_FALLBACKS:
        name = template[1]
        if name in listing:
            _available_encoder = name
            return name
    # 一个都没探测到：仍用 libx264，让报错明确
    _available_encoder = "libx264"
    return _available_encoder


def _encoder_args(config) -> list[str]:
    """按可用编码器生成参数。"""
    name = _pick_encoder()
    for template in _ENCODER_FALLBACKS:
        if template[1] != name:
            continue
        return [
            part.format(
                preset=getattr(config, "preset", "medium"),
                crf=getattr(config, "crf", 20),
                bitrate=getattr(config, "max_bitrate", "8M"),
            )
            for part in template
        ]
    return ["-c:v", name]


def cut_segment(
    video: str | Path,
    plan: ClipPlan,
    out_path: Path,
    config: ClipConfig,
    size: tuple[int, int] | None = None,
    target: VideoSpec | None = None,
    speed: float = 1.0,
    look: str = "",
) -> Path:
    """裁剪单个片段。重新编码以保证切点精确、且各片段参数一致（便于无损拼接）。

    target 不为空时，在同一次编码里完成规格归一（缩放 + 补边），避免二次转码。
    字幕通过独立的 .ass 文件挂载：FFmpeg 在 cwd 下按文件名查找，
    从而绕开 Windows 盘符在 filter 参数里的转义地狱。

    speed>1 时做慢动作：输入端只取 `duration/speed` 秒画面，再用 setpts 拉长到
    `duration` 秒输出，**成片时长不变**（音频用 atempo 同步放慢）。
    atempo 合法范围是 0.5~2.0，所以倍率上限夹在 2.0。

    look 是滤镜预设 id（见 kingclip.looks）。放在规格归一之前执行，
    这样滤镜作用在原始构图上，缩放不会把颗粒和色散糊掉。
    """
    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    video_abs = str(Path(video).resolve())
    speed = max(1.0, min(2.0, speed))

    filters: list[str] = []
    work_dir: Path | None = None
    if speed > 1.0:
        filters.append(f"setpts={speed:.3f}*PTS")

    look_chain = look_filters(look)
    if look_chain:
        filters.append(look_chain)

    final_size = size
    if target is not None:
        filters.append(fit_filter(target))
        final_size = (target.width, target.height)

    subtitle_cfg = config.subtitle
    if subtitle_cfg.enabled and plan.label:
        width, height = final_size or probe(video_abs).display_size
        entries = event_title_entries(
            plan.label,
            start=subtitle_cfg.start,
            duration=subtitle_cfg.duration,
            clip_length=plan.duration,
        )
        if entries:
            ass_path = out_path.with_suffix(".ass")
            ass_path.write_text(
                build_ass(
                    entries,
                    width=width,
                    height=height,
                    font_name=subtitle_cfg.font_name,
                    font_size_ratio=subtitle_cfg.font_size_ratio,
                    outline=subtitle_cfg.outline,
                    margin_v_ratio=subtitle_cfg.margin_v_ratio,
                ),
                encoding="utf-8",
            )
            filters.append(f"ass={ass_path.name}")
            work_dir = out_path.parent

    filter_args: list[str] = ["-vf", ",".join(filters)] if filters else []
    audio_args: list[str] = ["-af", f"atempo={1.0 / speed:.3f}"] if speed > 1.0 else []

    rate_args: list[str] = []
    if config.max_bitrate.strip():
        rate_args = [
            "-maxrate", config.max_bitrate.strip(),
            "-bufsize", _double_bitrate(config.max_bitrate),
        ]
    if speed > 1.0:
        # 慢动作：-t 放在 -i 前面是"输入读多少秒"；setpts 之后输出恢复到 plan.duration
        seek_args = [
            "-ss", f"{plan.start:.3f}",
            "-t", f"{plan.duration / speed:.3f}",
        ]
        out_args: list[str] = []
    else:
        # 输入端 seek + 重编码 = 精确切点；输出端 seek 会从关键帧开始，误差可达数秒
        seek_args = ["-ss", f"{plan.start:.3f}"]
        out_args = ["-t", f"{plan.duration:.3f}"]

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        *seek_args,
        "-i", video_abs,
        *out_args,
        "-map", "0:v:0", "-map", "0:a?",
        *filter_args,
        *audio_args,
        "-c:v", "libx264", "-preset", config.preset, "-crf", str(config.crf),
        *rate_args,
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", config.audio_bitrate, "-ac", "2",
        "-movflags", "+faststart", "-avoid_negative_ts", "make_zero",
        str(out_path),
    ]
    _run(cmd, cwd=work_dir)
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise ClipError(f"片段未生成: {out_path}")
    return out_path


def concat_segments(segments: list[Path], out_path: Path) -> Path:
    """按顺序拼接片段。片段由同一套编码参数产出，因此可用 stream copy。"""
    if not segments:
        raise ClipError("没有可拼接的片段")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    list_file = out_path.with_suffix(".concat.txt")
    lines = []
    for path in segments:
        # concat demuxer 的路径转义规则：单引号需写成 '\''
        safe = str(path.resolve()).replace("'", r"'\''")
        lines.append(f"file '{safe}'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-c", "copy", "-movflags", "+faststart", str(out_path),
    ]
    try:
        _run(cmd)
    finally:
        list_file.unlink(missing_ok=True)

    if not out_path.exists() or out_path.stat().st_size == 0:
        raise ClipError(f"拼接后文件为空: {out_path}")
    return out_path


def _audio_duration(path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=duration", "-of", "csv=p=0", str(path),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120
    )
    raw = (proc.stdout or "").strip().splitlines()
    for line in raw:
        try:
            return float(line)
        except ValueError:
            continue
    return 0.0


def render(
    video: str | Path,
    events: list[Event],
    config: ClipConfig,
    out_dir: str | Path,
    *,
    concat: bool = True,
    target: VideoSpec | None = None,
) -> ClipResult:
    """规划 → 裁剪 → 拼接 → 校验，返回完整结果。"""
    meta: VideoMeta = probe(Path(video))
    plans = plan_clips(events, config, meta.duration_sec)
    if not plans:
        raise ClipError("没有可裁剪的事件（事件为空，或都短于 min_segment_sec）")

    out_root = Path(out_dir)
    seg_dir = out_root / "segments"

    results: list[SegmentResult] = []
    for idx, plan in enumerate(plans):
        name = f"seg_{idx:03d}_{plan.event_type}_{int(plan.start):04d}s.mp4"
        path = cut_segment(
            video, plan, seg_dir / name, config, size=meta.display_size, target=target
        )
        seg_meta = probe(path)
        results.append(
            SegmentResult(
                plan=plan,
                path=path,
                duration=seg_meta.duration_sec,
                has_audio=seg_meta.has_audio,
                source_duration=_audio_duration(path) or seg_meta.duration_sec,
            )
        )

    output_path: Path | None = None
    if concat:
        output_path = concat_segments([s.path for s in results], out_root / "highlights.mp4")

    total = (
        probe(output_path).duration_sec
        if output_path
        else round(sum(s.duration for s in results), 3)
    )
    return ClipResult(
        plans=plans, segments=results, output_path=output_path, total_duration=total
    )


def verify(result: ClipResult) -> list[str]:
    """校验成片质量，返回问题列表（空表示通过）。"""
    problems: list[str] = []

    for seg in result.segments:
        if seg.duration_error > DURATION_TOLERANCE:
            problems.append(
                f"{seg.path.name}: 时长 {seg.duration:.2f}s 与规划 {seg.plan.duration:.2f}s "
                f"相差 {seg.duration_error:.2f}s（容差 {DURATION_TOLERANCE}s）"
            )
        if not seg.has_audio:
            problems.append(f"{seg.path.name}: 没有音频轨")
        elif abs(seg.duration - seg.source_duration) > AV_SYNC_TOLERANCE:
            problems.append(
                f"{seg.path.name}: 音画时长差 {seg.duration - seg.source_duration:+.2f}s"
                f"（容差 {AV_SYNC_TOLERANCE}s）"
            )

    if result.output_path:
        meta = probe(result.output_path)
        if meta.codec != "h264":
            problems.append(f"成片编码为 {meta.codec}，应为 h264")
        if meta.pix_fmt != "yuv420p":
            problems.append(f"成片像素格式为 {meta.pix_fmt}，兼容性差（应 yuv420p）")
        if not meta.has_audio:
            problems.append("成片没有音频轨")
        expected = sum(s.duration for s in result.segments)
        if abs(meta.duration_sec - expected) > DURATION_TOLERANCE * len(result.segments):
            problems.append(
                f"成片总时长 {meta.duration_sec:.2f}s 与片段之和 {expected:.2f}s 偏差过大"
            )
        if not re.search(r"\.mp4$", meta.path):
            problems.append("成片扩展名不是 .mp4")

    return problems
