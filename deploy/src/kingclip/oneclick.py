"""一键精剪：给参考视频 + 原始素材，一步出片。

为什么需要这个模块：
参考风格分析（refstyle）只解决"看懂参考视频"，但用户要的是"照着它剪"。
之前必须先跑自动粗剪 → 进精剪 → 传参考视频 → 分析 → 手动套用 → 导出，
这条链路太长，不叫"一键"。

这里把整条链路收成一次调用：

1. 分析参考视频：切点、节奏、BPM、调色、转场类型
2. 在原始素材里找高光窗口（沿用现有识别引擎）
3. 按参考视频的节奏形状切片（不是按参考时长硬套）
4. 把识别出的滤镜与转场套到每个片段
5. 渲染成片，混入参考视频的音轨

实现上刻意复用现有模块，不重新发明轮子：
- 找窗口：kingclip.pipeline.analyze + restyle.build_spans
- 节奏切片：restyle.slice_by_durations
- 渲染：kingclip.timeline.render_timeline（滤镜/转场在这里写入）

能力边界（必须让用户知道）：
参考视频里的粒子、光效、贴纸这类素材特效识别不了，也不会被模仿。
能学的是：节奏、镜头长度、整体调色、常见转场。
"""

from __future__ import annotations

import contextlib
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from kingclip.clip import ClipConfig
from kingclip.config import load_pipeline_config
from kingclip.pipeline import analyze
from kingclip.refstyle import (
    LOW_CONFIDENCE_THRESHOLD,
    RefStyleError,
    analyze_reference,
)
from kingclip.restyle import (
    RestyleError,
    Slice,
    build_spans,
    reference_durations,
    slice_by_durations,
)
from kingclip.timeline import TimelineClip, render_timeline

# 转场识别置信度低于此值就退化成硬切。
# 低置信度的转场硬套上去只会让成片看起来很怪。
TRANSITION_CONFIDENCE_THRESHOLD = 0.55


class OneClickError(RuntimeError):
    """一键精剪失败。"""


@dataclass
class OneClickResult:
    output: Path
    duration: float
    clip_count: int
    reference_summary: dict
    applied_look: str
    applied_transition: str
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "output": str(self.output),
            "duration": round(self.duration, 2),
            "clip_count": self.clip_count,
            "reference": self.reference_summary,
            "applied_look": self.applied_look,
            "applied_transition": self.applied_transition,
            "notes": self.notes,
        }


def _has_audio_stream(path: Path) -> bool:
    """探测文件里有没有音轨。"""
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "a",
        "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return bool((proc.stdout or "").strip())


def extract_reference_audio(reference: Path, out_audio: Path) -> Path | None:
    """把参考视频的音轨抽出来。失败返回 None（不致命，可以只出画面）。"""
    out_audio.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", str(reference),
        "-vn", "-ac", "2", "-ar", "44100",
        "-c:a", "aac", "-b:a", "192k",
        str(out_audio),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or not out_audio.exists() or out_audio.stat().st_size == 0:
        return None
    return out_audio



def mix_background_audio(video: Path, music: Path, output: Path, duration: float) -> bool:
    """把背景音乐铺满成片长度，同时保留适量游戏原声。"""
    if duration <= 0 or not _has_audio_stream(music):
        return False
    output.parent.mkdir(parents=True, exist_ok=True)
    duration_arg = f"{duration:.3f}"
    if _has_audio_stream(video):
        graph = (
            f"[0:a:0]volume=0.35,aresample=44100,apad,"
            f"atrim=duration={duration_arg},asetpts=PTS-STARTPTS[game];"
            f"[1:a:0]volume=0.60,aresample=44100,"
            f"atrim=duration={duration_arg},asetpts=PTS-STARTPTS[bgm];"
            "[game][bgm]amix=inputs=2:duration=first:dropout_transition=2[a]"
        )
    else:
        graph = (
            f"[1:a:0]volume=0.85,aresample=44100,"
            f"atrim=duration={duration_arg},asetpts=PTS-STARTPTS[a]"
        )
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", str(video),
        "-stream_loop", "-1", "-i", str(music),
        "-filter_complex", graph,
        "-map", "0:v:0", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-t", duration_arg, "-movflags", "+faststart",
        str(output),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=900)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0 and output.exists() and output.stat().st_size > 0


def _find_spans(
    source: Path,
    anchor: str,
    cfg,
    work: Path,
    *,
    kill_pre: float,
    kill_post: float,
) -> tuple[list, str]:
    """按用户选择的锚点找出高光窗口。

    两种锚点必须走完全不同的识别路径，不允许静默切换：
    - kills     → scan_kill_counter（右上角小剑旁的个人击杀计数）
    - broadcast → analyze（击杀播报文字）

    返回 (spans, 说明文字)。识别失败抛 OneClickError，原因必须能让用户看懂。
    """
    from kingclip.video.probe import probe

    if anchor not in ("kills", "broadcast"):
        raise OneClickError(f"未知的识别方式: {anchor}")

    meta = probe(source)

    if anchor == "kills":
        from kingclip.kill_counter import (
            KillCounterError,
            moments_to_events,
            scan_kill_counter,
        )

        try:
            scan = scan_kill_counter(meta)
        except KillCounterError as exc:
            raise OneClickError(f"{source.name} 个人击杀计数识别失败：{exc}") from exc
        events = moments_to_events(scan.moments)
        if not events:
            raise OneClickError(
                f"{source.name} 的个人击杀计数全程没有变化，没有可剪的高光。"
                f"（读取率 {scan.read_ratio:.0%}）"
                "请确认录屏右上角小剑旁的数字清晰可见；"
                "如果这段是观战或回放画面，请改用「击杀播报文字」。"
            )
        detail = (
            f"个人击杀计数：{len(events)} 个时刻"
            f"（计数 {scan.moments[0].count}→{scan.moments[-1].count}，"
            f"读取率 {scan.read_ratio:.0%}）"
        )
        spans = build_spans(
            source, meta.duration_sec, events,
            pre=kill_pre, post=kill_post, merge_overlaps=False,
        )
        changes = ", ".join(f"{moment.timestamp:.2f}s" for moment in scan.moments[:20])
        if len(scan.moments) > 20:
            changes += f" 等（共 {len(scan.moments)} 次）"
        windows = ", ".join(f"{span.start:.2f}-{span.end:.2f}s" for span in spans[:20])
        if len(spans) > 20:
            windows += f" 等（共 {len(spans)} 段）"
        detail = (
            f"个人击杀计数：{len(events)} 次变化"
            f"（计数 {scan.moments[0].count}→{scan.moments[-1].count}，"
            f"OCR读取率 {scan.read_ratio:.0%}，采样 {scan.frames} 帧）；"
            f"变化时刻：{changes}；实际剪辑窗口：{windows}"
        )
        return spans, detail

    # broadcast：击杀播报文字
    try:
        result = analyze(source, cfg, output_dir=work / "analyze" / source.stem)
    except Exception as exc:  # noqa: BLE001 - 统一成可读错误
        raise OneClickError(f"{source.name} 击杀播报识别失败：{exc}") from exc
    if not result.events:
        raise OneClickError(
            f"{source.name} 没有识别到任何击杀播报。"
            "请确认录屏中播报文字清晰可见；如果播报被遮挡或画质太低，"
            "可以改用「个人击杀计数」。"
        )
    detail = f"击杀播报文字：{len(result.events)} 个事件"
    return build_spans(source, meta.duration_sec, result.events, pre=kill_pre, post=kill_post), detail


def _slices_for_anchor(spans, anchor: str, durations: list[float]) -> list[Slice]:
    """击杀计数必须保留每个真实事件窗口；播报模式才按参考镜头时长重切。"""
    if anchor == "kills":
        return [
            Slice(video=span.video, start=float(span.start), duration=float(span.duration))
            for span in spans
            if span.duration > 0
        ]
    if anchor == "broadcast":
        return slice_by_durations(spans, durations)
    raise OneClickError(f"未知的识别方式: {anchor}")


def _plan_transitions(style, output_clip_count: int) -> list[str]:
    """把参考视频每个切点的转场，按相对位置映射到输出片段之间。

    为什么不能全片统一用"出现最多的那个"：
    参考视频的转场分布本身就是风格的一部分。全片用同一个转场，
    等于抹掉了参考视频的节奏特征。

    映射方式：参考第 i 个切点 → 输出第 round(i / (n-1) * (m-1)) 个切点。
    置信度低于阈值的识别退化成硬切，不硬套错误效果。
    """
    from kingclip.looks import TRANSITIONS_BY_ID

    guesses = [g for g in style.transitions if g.xfade]
    if not guesses or output_clip_count < 2:
        return ["none"] * max(0, output_clip_count - 1)

    ref_boundaries = len(guesses)
    out_boundaries = output_clip_count - 1
    plan: list[str] = []
    for out_index in range(out_boundaries):
        # 把输出的切点位置换算回参考时间轴上的位置
        if out_boundaries == 1:
            ref_index = 0
        else:
            ratio = out_index / (out_boundaries - 1)
            ref_index = round(ratio * (ref_boundaries - 1))
        ref_index = max(0, min(ref_boundaries - 1, ref_index))
        guess = guesses[ref_index]
        if guess.confidence < TRANSITION_CONFIDENCE_THRESHOLD:
            plan.append("none")
            continue
        # 只接受预设库里真实存在的转场
        candidate = guess.xfade
        if candidate in {t.xfade for t in TRANSITIONS_BY_ID.values()}:
            plan.append(candidate)
        else:
            plan.append("none")
    return plan


def _dominant_transition(applied: list[str]) -> str:
    """出现最多的转场 id，用于结果摘要。"""
    if not applied:
        return "none"
    counts: dict[str, int] = {}
    for item in applied:
        counts[item] = counts.get(item, 0) + 1
    return max(counts, key=lambda k: counts[k])


def _describe_transitions(applied: list[str]) -> str:
    """把实际套用的转场分布写成人能看懂的一句话。"""
    from kingclip.looks import TRANSITIONS_BY_ID

    if not applied:
        return "成片只有一段，没有转场。"
    counts: dict[str, int] = {}
    for item in applied:
        counts[item] = counts.get(item, 0) + 1
    parts = []
    for key, count in sorted(counts.items(), key=lambda kv: -kv[1]):
        if key == "none":
            parts.append(f"硬切×{count}")
            continue
        label = next(
            (t.label for t in TRANSITIONS_BY_ID.values() if t.xfade == key), key
        )
        parts.append(f"{label}×{count}")
    return "实际转场分布：" + "、".join(parts)


def one_click_refine(
    sources: list[str | Path],
    reference: str | Path,
    out_dir: str | Path,
    *,
    anchor: str = "kills",
    kill_pre: float = 3.0,
    kill_post: float = 3.0,
    config_path: str | None = None,
    music_mode: str = "reference",
    music_path: str | Path | None = None,
    use_reference_audio: bool | None = None,
    stage_callback: Callable[[str, str], None] | None = None,
) -> OneClickResult:
    """一键精剪：参考视频决定风格，原始素材决定内容。

    out_dir 是工作目录，产物与中间文件都放这里。
    stage_callback 用来把真实阶段回报给调用方（后台任务用来更新进度）。
    """
    def report(stage: str, message: str = "") -> None:
        if stage_callback is not None:
            # 回调失败不能影响主流程
            with contextlib.suppress(Exception):
                stage_callback(stage, message)

    source_paths = [Path(p) for p in sources]
    reference_path = Path(reference)
    if not source_paths:
        raise OneClickError("没有原始素材")
    for path in source_paths:
        if not path.is_file():
            raise OneClickError(f"原始素材不存在: {path.name}")
    if not reference_path.is_file():
        raise OneClickError("参考视频不存在")

    work = Path(out_dir)
    work.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []

    # 1) 读参考风格
    try:
        style = analyze_reference(reference_path)
    except RefStyleError as exc:
        raise OneClickError(f"参考视频分析失败: {exc}") from exc
    notes.extend(style.notes)

    # 2) 按用户选择的锚点找高光窗口（两种方式走不同识别路径）
    report("recognize", f"正在用「{'个人击杀计数' if anchor == 'kills' else '击杀播报文字'}」识别素材")
    cfg = load_pipeline_config(config_path)
    spans = []
    anchor_details: list[str] = []
    failures: list[str] = []
    for source in source_paths:
        try:
            found, detail = _find_spans(
                source, anchor, cfg, work, kill_pre=kill_pre, kill_post=kill_post
            )
        except OneClickError as exc:
            failures.append(str(exc))
            continue
        spans.extend(found)
        anchor_details.append(f"{source.name}：{detail}")

    if not spans:
        raise OneClickError(
            "没有识别到任何高光片段。\n"
            + "\n".join(failures)
            + "\n请确认录屏里有清晰可见的击杀计数或播报文字，或者换一种识别方式再试。"
        )
    if failures:
        notes.append("部分素材未识别成功：" + "；".join(failures))
    notes.append("识别方式：" + "；".join(anchor_details))

    # 3) 选段：击杀计数模式严格保留每次计数变化对应的前后窗口。
    # 参考视频只决定视觉风格/转场，不允许再把击杀窗口切碎或重新排序。
    report("select", "正在按个人击杀窗口整理片段" if anchor == "kills" else "正在按参考节奏选择片段")
    profile = style.profile
    if profile is None:
        raise OneClickError("参考视频分析结果不完整")
    durations = reference_durations(profile, skip_tail=True) if anchor == "broadcast" else []
    if anchor == "broadcast" and not durations:
        raise OneClickError("参考视频太短，提取不到可复用的镜头节奏")
    try:
        slices = _slices_for_anchor(spans, anchor, durations)
    except RestyleError as exc:
        raise OneClickError(f"按参考节奏切片失败: {exc}") from exc
    if not slices:
        raise OneClickError("没有可用的击杀窗口，请检查个人击杀计数是否真正发生变化")
    if anchor == "kills":
        notes.append(
            f"个人击杀计数模式：保留 {len(slices)} 个独立片段窗口，"
            f"每个窗口按前 {kill_pre:g} 秒、后 {kill_post:g} 秒截取；"
            "未使用参考视频镜头时长重新切分。"
        )

    # 4) 套用识别出的滤镜与转场
    # 滤镜：置信度不够就退回原片，不硬套一个可能错的。
    # 另外必须显式排除 "original"：即使它带着高置信度，
    # 也不该进入套滤镜的分支（那是「没识别出滤镜」，不是「识别出原片滤镜」）。
    look_id = "original"
    if (
        style.look
        and style.look.look_id != "original"
        and style.look.confidence >= LOW_CONFIDENCE_THRESHOLD
    ):
        look_id = style.look.look_id
    else:
        notes.append(
            "参考视频的调色识别置信度不足"
            f"（{style.look.confidence:.0%}），本次使用原片色调；"
            "你可以在精剪里手动选择滤镜。"
            if style.look else "未能识别参考视频的调色，本次使用原片色调。"
        )

    # 转场：按参考时间轴上的相对位置逐个映射，而不是全片统一用出现最多的那个。
    # 低置信度的识别退化成硬切，避免硬套错误效果。
    transition_plan = _plan_transitions(style, len(slices))
    applied_transitions: list[str] = []
    clips: list[TimelineClip] = []
    for index, item in enumerate(slices):
        trans_id = transition_plan[index] if index < len(transition_plan) else "none"
        applied_transitions.append(trans_id)
        clips.append(
            TimelineClip(
                clip_id=f"oc{index:03d}",
                video=str(item.video),
                start=float(item.start),
                end=float(item.start + item.duration),
                speed=float(getattr(item, "speed", 1.0) or 1.0),
                look=look_id,
                # 最后一段没有下一段，不给转场
                transition=trans_id if index < len(slices) - 1 else "none",
            )
        )
    notes.append(_describe_transitions(applied_transitions))

    # 5) 渲染
    report("render", "正在渲染成片")
    clip_cfg = ClipConfig(
        preset=cfg.clip.preset,
        crf=cfg.clip.crf,
        max_bitrate=cfg.clip.max_bitrate,
        subtitle=cfg.clip.subtitle,
    )
    final = work / "oneclick_final.mp4"
    try:
        rendered = render_timeline(
            clips,
            final,
            config=clip_cfg,
            work_dir=work / "timeline",
            width=1280,
            height=720,
        )
    except Exception as exc:  # noqa: BLE001
        raise OneClickError(f"渲染失败: {exc}") from exc

    # 6) 按用户选择混入背景音乐：参考视频 / 自定义文件 / 不添加。
    if use_reference_audio is not None:
        # 向后兼容旧调用方；新界面统一传 music_mode。
        music_mode = "reference" if use_reference_audio else "none"
    if music_mode not in ("reference", "custom", "none"):
        raise OneClickError("未知的背景音乐选择")
    if music_mode == "custom" and music_path is None:
        raise OneClickError("你选择了自定义音乐，但没有上传音乐文件")

    audio: Path | None = None
    music_label = ""
    if music_mode == "reference":
        report("mix", "正在提取参考视频音乐")
        audio = extract_reference_audio(reference_path, work / "reference_audio.m4a")
        music_label = "参考视频音乐"
        if audio is None:
            notes.append("参考视频没有可用音轨，成片保留游戏原声。")
    elif music_mode == "custom":
        audio = Path(music_path).resolve()
        music_label = "自定义音乐"
        if not audio.is_file() or not _has_audio_stream(audio):
            raise OneClickError("自定义音乐文件无法读取，请换一个 MP3、M4A 或 WAV 文件。")
    else:
        notes.append("按你的选择，本次不添加背景音乐。")

    if audio is not None:
        report("mix", f"正在混入{music_label}")
        mixed = work / "oneclick_mixed.mp4"
        if mix_background_audio(final, audio, mixed, rendered.duration):
            final = mixed
            notes.append(f"已混入{music_label}。")
        elif music_mode == "custom":
            raise OneClickError("自定义音乐混入失败，请换一个音频文件后重试。")
        else:
            notes.append("参考视频音乐混入失败，成片保留游戏原声。")

    if not _has_audio_stream(final):
        # 没有音轨的 MP4 在部分手机播放器上会出问题。
        # 补一条静音轨，保证文件结构完整；并在 notes 里说明。
        silent = work / "oneclick_silent.mp4"
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-i", str(final),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-map", "0:v", "-map", "1:a",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
            "-shortest", "-movflags", "+faststart",
            str(silent),
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=600)
        if proc.returncode == 0 and silent.exists() and silent.stat().st_size > 0:
            final = silent
            notes.append("成片没有可用音轨，已补一条静音轨以保证播放兼容。")
        else:
            notes.append("成片没有音轨，且补静音轨失败。")

    summary = {
        "source": style.source,
        "duration": style.duration,
        "shot_count": style.shot_count,
        "avg_shot": style.avg_shot,
        "bpm": style.bpm,
        "beat_aligned_ratio": style.beat_aligned_ratio,
        "look": style.look.label if style.look else None,
        "look_confidence": style.look.confidence if style.look else None,
    }

    return OneClickResult(
        output=final,
        duration=rendered.duration,
        clip_count=rendered.clip_count,
        reference_summary=summary,
        applied_look=look_id,
        applied_transition=_dominant_transition(applied_transitions),
        notes=notes,
    )


__all__ = [
    "OneClickError",
    "OneClickResult",
    "extract_reference_audio",
    "one_click_refine",
]
