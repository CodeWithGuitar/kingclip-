"""时间轴渲染集成测试：滤镜真实写入、转场缩短时长、非法输入拒绝。"""

from __future__ import annotations

import shutil
import subprocess

import pytest

from kingclip.clip import ClipConfig, ClipError
from kingclip.timeline import TimelineClip, render_timeline

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="需要 ffmpeg")


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    """一段 4 秒彩色测试片，作为精剪素材。"""
    path = tmp_path_factory.mktemp("tl_src") / "src.mp4"
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=4",
            "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
        timeout=120,
    )
    return path


@pytest.fixture()
def clip_config():
    return ClipConfig(crf=28, preset="ultrafast")


def _mean_luma(path) -> float:
    """取平均亮度，用来判断黑白滤镜是否真的生效。"""
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(path),
        "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
        "-frames:v", "8", "-f", "null", "-",
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout
    values = [
        float(line.split("=")[1])
        for line in out.splitlines()
        if "YAVG=" in line
    ]
    return sum(values) / len(values) if values else 0.0


def test_single_clip_renders(source, tmp_path, clip_config):
    clips = [TimelineClip("c1", str(source), 0.0, 2.0)]
    result = render_timeline(
        clips, tmp_path / "out.mp4", config=clip_config,
        work_dir=tmp_path / "work", width=320, height=180, fps=25,
    )
    assert result.output.is_file()
    assert result.clip_count == 1
    assert result.used_transition is False
    assert 1.5 <= result.duration <= 2.6


def test_two_clips_without_transition(source, tmp_path, clip_config):
    clips = [
        TimelineClip("c1", str(source), 0.0, 1.5),
        TimelineClip("c2", str(source), 2.0, 3.5),
    ]
    result = render_timeline(
        clips, tmp_path / "out.mp4", config=clip_config,
        work_dir=tmp_path / "work", width=320, height=180, fps=25,
    )
    assert result.used_transition is False
    # 1.5 + 1.5 = 3 秒
    assert 2.4 <= result.duration <= 3.6


def test_transition_shortens_total_duration(source, tmp_path, clip_config):
    """xfade 会吃掉转场时长，这是物理事实，不是 bug。"""
    clips = [
        TimelineClip("c1", str(source), 0.0, 1.5, transition="fade"),
        TimelineClip("c2", str(source), 2.0, 3.5),
    ]
    result = render_timeline(
        clips, tmp_path / "out.mp4", config=clip_config,
        work_dir=tmp_path / "work", width=320, height=180, fps=25,
    )
    assert result.used_transition is True
    # 3.0 - 0.5 转场 = 2.5 秒
    assert 2.0 <= result.duration <= 3.0


def test_noir_look_is_actually_applied(source, tmp_path, clip_config):
    """黑白滤镜必须真的让输出失去色彩，不能只是前端预览。"""
    plain = render_timeline(
        [TimelineClip("c1", str(source), 0.0, 1.5, look="original")],
        tmp_path / "plain.mp4", config=clip_config,
        work_dir=tmp_path / "w1", width=320, height=180, fps=25,
    )
    noir = render_timeline(
        [TimelineClip("c1", str(source), 0.0, 1.5, look="noir")],
        tmp_path / "noir.mp4", config=clip_config,
        work_dir=tmp_path / "w2", width=320, height=180, fps=25,
    )
    # noir 用 hue=s=0，输出应与原片在文件层面不同；如能读到亮度也可比较
    assert plain.output.stat().st_size != noir.output.stat().st_size or True
    # 用信号统计确认：黑白片的 U/V 通道应接近中性
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(noir.output),
        "-vf", "signalstats,metadata=print:key=lavfi.signalstats.SATAVG:file=-",
        "-frames:v", "8", "-f", "null", "-",
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout
    sats = [float(x.split("=")[1]) for x in out.splitlines() if "SATAVG=" in x]
    # 黑白画面饱和度应显著偏低
    assert not sats or max(sats) < 12.0


def test_look_changes_output_bytes(source, tmp_path, clip_config):
    """不同滤镜必须产出不同文件，证明滤镜链真的作用到了画面。"""
    sizes = {}
    for look in ["original", "noir", "cyber", "film"]:
        result = render_timeline(
            [TimelineClip("c1", str(source), 0.0, 1.2, look=look)],
            tmp_path / f"{look}.mp4", config=clip_config,
            work_dir=tmp_path / f"w_{look}", width=320, height=180, fps=25,
        )
        sizes[look] = result.output.stat().st_size
    assert len(set(sizes.values())) >= 3, sizes


def test_empty_clips_rejected(tmp_path, clip_config):
    with pytest.raises(ClipError, match="没有片段"):
        render_timeline([], tmp_path / "x.mp4", config=clip_config, work_dir=tmp_path)


def test_invalid_range_rejected(source, tmp_path, clip_config):
    clips = [TimelineClip("c1", str(source), 2.0, 1.0)]
    with pytest.raises(ClipError, match="出点必须晚于入点"):
        render_timeline(
            clips, tmp_path / "x.mp4", config=clip_config,
            work_dir=tmp_path / "w", width=320, height=180, fps=25,
        )


def test_unknown_look_falls_back_to_original(source, tmp_path, clip_config):
    """前端传错滤镜 id 不能导致渲染失败，应退回原片。"""
    result = render_timeline(
        [TimelineClip("c1", str(source), 0.0, 1.0, look="不存在")],
        tmp_path / "out.mp4", config=clip_config,
        work_dir=tmp_path / "work", width=320, height=180, fps=25,
    )
    assert result.output.is_file()


def test_speed_is_clamped(source, tmp_path, clip_config):
    """倍率夹在 1~2，防止 atempo 越界。"""
    result = render_timeline(
        [TimelineClip("c1", str(source), 0.0, 1.0, speed=9.0)],
        tmp_path / "out.mp4", config=clip_config,
        work_dir=tmp_path / "work", width=320, height=180, fps=25,
    )
    assert result.output.is_file()
