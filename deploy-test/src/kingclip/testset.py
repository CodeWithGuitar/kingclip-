"""合成参考视频测试集：每个场景的「真值」都已知，可以直接算准确率。

为什么用合成而不是网上找素材：
1. 王者荣耀素材有版权，素材站需登录或付费，且 4K 文件超出本机下载能力。
2. 更关键的是——真实参考视频的「真值」未知。你不知道它到底用了什么转场、
   什么滤镜，就没法判断系统猜得对不对。
3. 合成视频可以精确控制：切点位置、转场类型、滤镜、BPM 全部已知，
   于是能把「识别结果 vs 真值」直接比对，这才是可验证的测试。

覆盖的场景（对齐真实需求）：
- 节奏：快节奏 / 慢节奏 / 快慢交替
- 转场：单一转场 / 多种转场混合 / 硬切
- 调色：原片 / 高饱和 / 黑白 / 胶片 / 暖调 / 冷调
- 音轨：有音乐 / 无音轨
- 边界：极短视频 / 单镜头长视频

用法：
    python -m kingclip.testset build --out data/testset
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

from kingclip.looks import look_filters

FFMPEG = "ffmpeg"


@dataclass
class Scenario:
    """一个测试场景：怎么合成 + 期望系统识别出什么。"""

    id: str
    title: str
    purpose: str
    # 镜头时长序列（秒）。空表示单个镜头
    shot_durations: list[float] = field(default_factory=list)
    # 每个切点用的 xfade 转场名；空串表示硬切
    transitions: list[str] = field(default_factory=list)
    # 转场时长
    transition_duration: float = 0.5
    # 套用的滤镜 id（None 表示不套）
    look: str | None = None
    # 是否加音轨
    with_audio: bool = True
    bpm: float = 120.0
    width: int = 640
    height: int = 360
    fps: int = 25

    # 期望值（真值）
    expect_shot_count: int = 0
    expect_look: str = "original"
    expect_transitions: list[str] = field(default_factory=list)


def _base_clip(index: int, duration: float, width: int, height: int, fps: int) -> str:
    """生成一段区分度高的测试画面：不同镜头用不同色调和图案。

    仅在没有真实素材时使用。注意：lavfi 测试图案的色彩分布与真实游戏画面
    差别很大，用它测调色匹配会得出误导性的结论——特征域不一致。
    正式测试必须通过 source_videos 传入真实素材。
    """
    sources = [
        "testsrc2",
        "smptebars",
        "mandelbrot",
        "life",
        "cellauto",
        "gradients",
        "rgbtestsrc",
        "yuvtestsrc",
    ]
    source = sources[index % len(sources)]
    return (
        f"{source}=size={width}x{height}:rate={fps}:duration={duration}"
        if source not in ("mandelbrot", "life", "cellauto")
        else f"{source}=size={width}x{height}:rate={fps}"
    )


def _clip_from_source(
    source: Path, index: int, duration: float, width: int, height: int, fps: int, out: Path
) -> None:
    """从真实素材截一段出来。不同镜头取不同起始位置，保证切点处画面差异明显。"""
    probe_cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1", str(source),
    ]
    proc = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=60)
    try:
        total = float((proc.stdout or "0").strip())
    except ValueError:
        total = 0.0
    if total <= duration + 0.5:
        start = 0.0
    else:
        # 把素材按镜头序号错开，避免每个镜头都是同一段画面
        span = max(0.0, total - duration - 0.2)
        start = (index * span / max(1, 7)) % max(0.1, span)
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-i", str(source),
        "-t", f"{duration:.3f}",
        "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
               f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps={fps}",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
        "-an", str(out),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if result.returncode != 0:
        raise RuntimeError(f"从素材截取失败: {result.stderr[:300]}")


def build_scenario(
    scenario: Scenario,
    out_dir: Path,
    *,
    source_videos: list[Path] | None = None,
) -> Path:
    """按场景定义合成一个参考视频。返回文件路径。

    source_videos 传入真实素材时，画面源就是真实游戏画面，
    这样调色匹配的测试才有意义（特征域与真实参考视频一致）。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{scenario.id}.mp4"

    durations = scenario.shot_durations or [4.0]
    n = len(durations)

    # 1) 生成每个镜头
    parts: list[Path] = []
    for i, dur in enumerate(durations):
        part = out_dir / f"_{scenario.id}_part{i}.mp4"
        if source_videos:
            source = source_videos[i % len(source_videos)]
            _clip_from_source(
                source, i, dur, scenario.width, scenario.height, scenario.fps, part
            )
        else:
            src = _base_clip(i, dur, scenario.width, scenario.height, scenario.fps)
            cmd = [
                FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", src,
                "-t", f"{dur:.3f}",
                "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                str(part),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if proc.returncode != 0:
                raise RuntimeError(f"生成镜头 {i} 失败: {proc.stderr[:300]}")
        parts.append(part)

    # 2) 拼接（带转场或硬切）
    if n == 1:
        joined = parts[0]
    else:
        transitions = scenario.transitions or [""] * (n - 1)
        joined = _join_with_transitions(
            parts, transitions, scenario.transition_duration, out_dir, scenario
        )

    # 3) 套滤镜
    if scenario.look and scenario.look != "original":
        filters = look_filters(scenario.look)
        if filters:
            filtered = out_dir / f"_{scenario.id}_look.mp4"
            cmd = [
                FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(joined),
                "-vf", filters,
                "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                str(filtered),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if proc.returncode != 0:
                raise RuntimeError(f"套滤镜失败: {proc.stderr[:300]}")
            joined = filtered

    # 4) 加音轨
    if scenario.with_audio:
        final = target
        # 用 sine 合成音轨，便于验证「无音轨时是否正常降级」
        cmd = [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(joined),
            "-f", "lavfi", "-i",
            f"sine=frequency=440:duration={sum(durations):.2f}",
            "-filter_complex",
            "[1:a]atempo=1.0,volume=0.5[a]",
            "-map", "0:v", "-map", "[a]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
            "-shortest", "-movflags", "+faststart",
            str(final),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            # 音轨失败不致命，保留无声版本
            print(f"  警告：{scenario.id} 加音轨失败，保留无声版本")
            subprocess.run(["cp", str(joined), str(final)], check=False)
    else:
        final = target
        subprocess.run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(joined),
             "-c", "copy", "-movflags", "+faststart", str(final)],
            capture_output=True, timeout=300,
        )

    # 清理中间文件
    for part in parts:
        part.unlink(missing_ok=True)
    for name in out_dir.glob(f"_{scenario.id}_*.mp4"):
        name.unlink(missing_ok=True)

    return final


def _join_with_transitions(
    parts: list[Path],
    transitions: list[str],
    duration: float,
    out_dir: Path,
    scenario: Scenario,
) -> Path:
    """按给定转场序列拼接。空串表示硬切（concat）。"""
    has_xfade = any(t for t in transitions)
    if not has_xfade:
        # 全部硬切：concat demuxer
        lst = out_dir / f"_{scenario.id}_list.txt"
        lst.write_text(
            "\n".join(f"file '{p.as_posix()}'" for p in parts), encoding="utf-8"
        )
        out = out_dir / f"_{scenario.id}_joined.mp4"
        cmd = [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(lst),
            "-c", "copy", str(out),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        lst.unlink(missing_ok=True)
        if proc.returncode != 0:
            raise RuntimeError(f"concat 失败: {proc.stderr[:300]}")
        return out

    # 有转场：逐个 xfade 叠加
    inputs: list[str] = []
    for part in parts:
        inputs += ["-i", str(part)]

    chain: list[str] = []
    offset = 0.0
    prev = "[0:v]"
    for i in range(len(parts) - 1):
        trans = transitions[i] if i < len(transitions) else ""
        # 每个转场吃掉 duration 秒，所以后续偏移要累减
        offset += scenario.shot_durations[i] - duration
        label = f"[v{i}]"
        if not trans:
            # 硬切在 xfade 链里用极短时长近似
            chain.append(
                f"{prev}[{i + 1}:v]xfade=transition=fade:duration=0.04:"
                f"offset={max(0.0, offset):.3f}{label}"
            )
            offset -= 0.04
        else:
            chain.append(
                f"{prev}[{i + 1}:v]xfade=transition={trans}:duration={duration}:"
                f"offset={max(0.0, offset):.3f}{label}"
            )
        prev = label

    out = out_dir / f"_{scenario.id}_joined.mp4"
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        *inputs,
        "-filter_complex", ";".join(chain),
        "-map", prev,
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
        str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"xfade 拼接失败: {proc.stderr[:400]}")
    return out


SCENARIOS: list[Scenario] = [
    Scenario(
        id="fast_cuts",
        title="快节奏：短镜头密集切",
        purpose="检查镜头数量与快切是否被正确识别",
        shot_durations=[0.8, 0.6, 0.9, 0.7, 0.8, 0.6],
        transitions=["", "", "", "", ""],
        bpm=140.0,
        expect_shot_count=6,
        expect_look="original",
        expect_transitions=["cut"] * 5,
    ),
    Scenario(
        id="slow_shots",
        title="慢节奏：长镜头",
        purpose="检查是否避免无意义碎切",
        shot_durations=[5.0, 4.5, 5.0],
        transitions=["", ""],
        bpm=80.0,
        expect_shot_count=3,
        expect_look="original",
        expect_transitions=["cut"] * 2,
    ),
    Scenario(
        id="alternating",
        title="快慢交替",
        purpose="检查节奏比例是否保留（快-慢-快-慢）",
        shot_durations=[0.7, 4.0, 0.8, 3.5, 0.6, 4.2],
        transitions=["", "", "", "", ""],
        bpm=120.0,
        expect_shot_count=6,
        expect_look="original",
        expect_transitions=["cut"] * 5,
    ),
    Scenario(
        id="mixed_transitions",
        title="复杂转场：多种转场混合",
        purpose="检查是否能识别出不同的转场类型，而非统一成一种",
        shot_durations=[2.0, 2.0, 2.0, 2.0, 2.0],
        transitions=["fade", "wipeleft", "circlecrop", "dissolve"],
        transition_duration=0.5,
        bpm=120.0,
        expect_shot_count=5,
        expect_look="original",
        expect_transitions=["fade", "wipe", "shape", "dissolve"],
    ),
    Scenario(
        id="all_fades",
        title="单一转场：全部淡入淡出",
        purpose="检查单一转场场景的识别",
        shot_durations=[2.0, 2.0, 2.0],
        transitions=["fade", "fade"],
        transition_duration=0.6,
        bpm=120.0,
        expect_shot_count=3,
        expect_look="original",
        expect_transitions=["fade", "fade"],
    ),
    Scenario(
        id="high_saturation",
        title="高饱和色彩",
        purpose="检查高饱和风格的滤镜匹配",
        shot_durations=[2.5, 2.5, 2.5],
        transitions=["", ""],
        look="vivid",
        bpm=120.0,
        expect_shot_count=3,
        expect_look="vivid",
        expect_transitions=["cut"] * 2,
    ),
    Scenario(
        id="black_white",
        title="黑白风格",
        purpose="检查黑白是否被正确识别",
        shot_durations=[2.5, 2.5, 2.5],
        transitions=["", ""],
        look="noir",
        bpm=120.0,
        expect_shot_count=3,
        expect_look="noir",
        expect_transitions=["cut"] * 2,
    ),
    Scenario(
        id="film_look",
        title="胶片风格",
        purpose="检查胶片调色是否被识别",
        shot_durations=[2.5, 2.5, 2.5],
        transitions=["", ""],
        look="film",
        bpm=120.0,
        expect_shot_count=3,
        expect_look="film",
        expect_transitions=["cut"] * 2,
    ),
    Scenario(
        id="warm_tone",
        title="暖色调",
        purpose="检查色温方向是否正确",
        shot_durations=[2.5, 2.5],
        transitions=["", ""],
        look="warm",
        bpm=120.0,
        expect_shot_count=2,
        expect_look="warm",
        expect_transitions=["cut"],
    ),
    Scenario(
        id="cool_tone",
        title="冷色调",
        purpose="检查冷暖方向不会搞反",
        shot_durations=[2.5, 2.5],
        transitions=["", ""],
        look="cool",
        bpm=120.0,
        expect_shot_count=2,
        expect_look="cool",
        expect_transitions=["cut"],
    ),
    Scenario(
        id="no_audio",
        title="无背景音乐",
        purpose="检查没有音轨时是否正常降级",
        shot_durations=[2.0, 2.0, 2.0],
        transitions=["", ""],
        with_audio=False,
        expect_shot_count=3,
        expect_look="original",
        expect_transitions=["cut"] * 2,
    ),
    Scenario(
        id="single_shot",
        title="单镜头长视频",
        purpose="检查没有切点时的行为",
        shot_durations=[8.0],
        expect_shot_count=1,
        expect_look="original",
        expect_transitions=[],
    ),
    Scenario(
        id="very_short",
        title="极短视频",
        purpose="检查素材过短时的边界处理",
        shot_durations=[1.0],
        expect_shot_count=1,
        expect_look="original",
        expect_transitions=[],
    ),
]


def build_all(
    out_dir: str | Path,
    *,
    source_videos: list[str | Path] | None = None,
) -> dict:
    """生成全部场景，返回清单（供测试与复现使用）。"""
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    sources = [Path(p) for p in (source_videos or [])]
    manifest: dict[str, dict] = {}
    for scenario in SCENARIOS:
        print(f"生成 {scenario.id}：{scenario.title}")
        try:
            path = build_scenario(scenario, root, source_videos=sources or None)
        except Exception as exc:  # noqa: BLE001 - 单个场景失败不阻断其他
            print(f"  失败：{exc}")
            manifest[scenario.id] = {
                "error": str(exc),
                **{k: v for k, v in asdict(scenario).items()},
            }
            continue
        manifest[scenario.id] = {
            **asdict(scenario),
            "file": path.name,
            "size_bytes": path.stat().st_size,
        }
    (root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


__all__ = ["SCENARIOS", "Scenario", "build_all", "build_scenario"]
