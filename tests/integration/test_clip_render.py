"""片段渲染集成测试：真实调用 FFmpeg 裁剪与拼接，并校验切点内容。

合成视频（conftest）时间轴：二连击破 3.0–5.5s、三连决胜 6.0–8.0s（级联折叠）、
团灭 12.0–14.0s、一血 17.0–18.5s。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from kingclip.clip import ClipError, plan_clips, render, verify
from kingclip.config import ClipConfig, SubtitleConfig, load_pipeline_config
from kingclip.pipeline import analyze
from kingclip.video.probe import probe

pytestmark = pytest.mark.slow

# 测试用快速编码参数：ultrafast + 高 CRF，只求跑通与切点准确，不追求画质
FAST = {
    "preset": "ultrafast",
    "crf": 30,
    "default_pre": 2.0,
    "default_post": 2.0,
}


@pytest.fixture(scope="module")
def detected(synth_video, tmp_path_factory):
    video, _truth = synth_video
    out = tmp_path_factory.mktemp("clip_analyze")
    result = analyze(video, load_pipeline_config(), output_dir=out)
    return video, result.events, result.meta.duration_sec


@pytest.fixture(scope="module")
def rendered(detected, tmp_path_factory):
    video, events, duration = detected
    cfg = ClipConfig(**FAST)
    out = tmp_path_factory.mktemp("clips")
    return render(video, events, cfg, out, concat=True)


def test_plan_count_matches_events(detected):
    _video, events, duration = detected
    plans = plan_clips(events, ClipConfig(**FAST), duration)
    assert len(plans) == len(events) == 3


def test_segments_created(rendered):
    assert len(rendered.segments) == 3
    for segment in rendered.segments:
        assert segment.path.exists()
        assert segment.path.stat().st_size > 1000


def test_boundaries_within_tolerance(rendered):
    for segment in rendered.segments:
        assert segment.duration_error <= 0.35, (
            f"{segment.path.name}: 规划 {segment.plan.duration:.2f}s "
            f"实测 {segment.duration:.2f}s"
        )


def test_every_segment_has_audio(rendered):
    assert all(s.has_audio for s in rendered.segments)


def test_verify_passes(rendered):
    assert verify(rendered) == []


def test_concat_output_properties(rendered):
    assert rendered.output_path is not None
    meta = probe(rendered.output_path)
    assert meta.codec == "h264"
    assert meta.pix_fmt == "yuv420p"
    assert meta.has_audio is True
    assert meta.duration_sec == pytest.approx(rendered.total_duration, abs=0.2)


def test_total_duration_is_sum_of_segments(rendered):
    expected = sum(s.duration for s in rendered.segments)
    assert rendered.total_duration == pytest.approx(expected, abs=0.5)


def test_no_concat_leaves_segments_only(detected, tmp_path_factory):
    video, events, _ = detected
    out = tmp_path_factory.mktemp("clips_noconcat")
    result = render(video, events, ClipConfig(**FAST), out, concat=False)
    assert result.output_path is None
    assert len(result.segments) == 3
    assert not (Path(out) / "highlights.mp4").exists()


def test_cut_position_matches_content(detected, tmp_path_factory):
    """切点准确性不能只看时长：切出来的片子里，事件应出现在预期位置。

    二连击破在源视频 3.0s。用 pre=1.0/post=1.5 裁出 2.0~4.5s，
    则该事件在片段内应落在 1.0s 附近。对片段重新跑识别来验证。
    """
    video, events, _ = detected
    target = [e for e in events if e.event_type == "triple_kill"]
    assert target, "合成样本应检出 triple_kill"

    cfg = ClipConfig(default_pre=1.0, default_post=1.5, preset="ultrafast", crf=30)
    out = tmp_path_factory.mktemp("clips_boundary")
    result = render(video, target, cfg, out, concat=False)

    segment = result.segments[0]
    assert segment.plan.start == pytest.approx(2.0, abs=0.01)

    recheck = analyze(segment.path, load_pipeline_config(), output_dir=out / "recheck")
    assert recheck.events, "片段内应仍能识别到事件"
    offset_in_clip = recheck.events[0].timestamp
    expected = target[0].timestamp - segment.plan.start
    assert abs(offset_in_clip - expected) <= 0.6, (
        f"片段内事件出现在 {offset_in_clip:.2f}s，预期约 {expected:.2f}s，切点可能偏移"
    )


def test_empty_events_raises(detected, tmp_path_factory):
    video, _events, _ = detected
    out = tmp_path_factory.mktemp("clips_empty")
    with pytest.raises(ClipError, match="没有可裁剪的事件"):
        render(video, [], ClipConfig(**FAST), out)


def _grab_frame(video: Path, timestamp: float, out_path: Path, crop: str | None = None) -> Path:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-ss", f"{timestamp:.2f}", "-i", str(video), "-frames:v", "1"]
    if crop:
        cmd += ["-vf", crop]
    cmd.append(str(out_path))
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    return out_path


def test_subtitle_glyphs_are_actually_rendered(detected, tmp_path_factory):
    """字幕不能只看"命令没报错"——字体缺失时 libass 会把中文渲染成方框，且不报错。

    做法：渲染带字幕的片段，截取画面底部（只含字幕、不含游戏内播报），
    再对这部分做 OCR。能读出文字，才说明字形真的画出来了。
    """
    video, events, _ = detected
    target = [e for e in events if e.event_type == "triple_kill"]
    assert target, "合成样本应检出 triple_kill"
    label = target[0].label
    assert label and label != "triple_kill", "事件应带中文标签"

    cfg = ClipConfig(
        default_pre=1.0, default_post=1.5, preset="ultrafast", crf=30,
        subtitle=SubtitleConfig(enabled=True),
    )
    out = tmp_path_factory.mktemp("clips_subtitle")
    result = render(video, target, cfg, out, concat=False)
    segment = result.segments[0]

    # 只截底部 30%：游戏内播报在画面上部，不会落进这个区域
    frame = _grab_frame(
        segment.path, 1.2, out / "subtitle_frame.png", crop="crop=iw:ih*0.30:0:ih*0.62"
    )
    assert frame.exists()

    from kingclip.config import OcrConfig
    from kingclip.imaging.roi import imread_unicode
    from kingclip.ocr.engine import RapidOcrEngine

    image = imread_unicode(frame)
    assert image is not None, "截图读取失败"
    engine = RapidOcrEngine(OcrConfig(limit_side_len=960))
    texts = engine.recognize(image).texts
    joined = "".join(texts)
    assert "决胜" in joined or "连" in joined, (
        f"字幕未渲染出来（可能是字体缺失导致方框）：OCR 读到 {texts!r}，期望包含 {label!r}"
    )


def test_subtitle_can_be_disabled(detected, tmp_path_factory):
    video, events, _ = detected
    target = [e for e in events if e.event_type == "triple_kill"]
    cfg = ClipConfig(
        default_pre=1.0, default_post=1.5, preset="ultrafast", crf=30,
        subtitle=SubtitleConfig(enabled=False),
    )
    out = tmp_path_factory.mktemp("clips_nosub")
    result = render(video, target, cfg, out, concat=False)
    segment = result.segments[0]
    assert not segment.path.with_suffix(".ass").exists()
