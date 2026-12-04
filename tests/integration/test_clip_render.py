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
    assert len(events) == 3
    assert len(plans) == 2
    assert sum(len(plan.source_events) for plan in plans) == len(events)


def test_segments_created(rendered):
    assert len(rendered.segments) == 2
    for segment in rendered.segments:
        assert segment.path.exists()
        assert segment.path.stat().st_size > 1000
    serialized = rendered.as_dict()["segments"]
    assert [segment["clip_id"] for segment in serialized] == ["segment_000", "segment_001"]
    assert [segment["output_start"] for segment in serialized] == [0.0, serialized[0]["output_end"]]
    assert sum(len(segment["source_events"]) for segment in serialized) == 3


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
    assert len(result.segments) == 2
    assert not (Path(out) / "highlights.mp4").exists()


def test_cut_position_matches_content(detected, tmp_path_factory):
    """切点准确性不能只看时长：切出来的片子里，事件应出现在预期位置。

    合成播报在源视频 3.0s。以 1.5s 滞后补偿、pre=1.0/post=1.5，
    预期裁出 0.5~4.5s；片段内仍应能重新识别播报。
    """
    video, events, _ = detected
    target = [e for e in events if e.event_type == "triple_kill"]
    assert target, "合成样本应检出 triple_kill"

    cfg = ClipConfig(default_pre=1.0, default_post=1.5, preset="ultrafast", crf=30)
    out = tmp_path_factory.mktemp("clips_boundary")
    result = render(video, target, cfg, out, concat=False)

    segment = result.segments[0]
    assert segment.plan.start == pytest.approx(0.5, abs=0.01)
    assert segment.plan.anchor_time == pytest.approx(1.5, abs=0.01)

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


# ---------- 多规格归一 ----------


def _make_variant(src: Path, out: Path, size: str) -> Path:
    """按指定尺寸生成一份不同规格的副本（模拟另一台手机的录屏）。"""
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
         "-vf", f"scale={size}", "-c:a", "copy", str(out)],
        check=True, capture_output=True, timeout=180,
    )
    return out


def test_pick_target_for_mixed_inputs(detected, tmp_path_factory):
    video, _events, _ = detected
    tmp = tmp_path_factory.mktemp("variant")
    variant = _make_variant(video, tmp / "four3.mp4", "960:720")  # 4:3

    from kingclip.conform import VideoSpec, pick_target
    from kingclip.video.probe import probe

    a = probe(video)
    b = probe(variant)
    assert a.display_size != b.display_size

    specs = [VideoSpec(*a.display_size, a.fps), VideoSpec(*b.display_size, b.fps)]
    target = pick_target(specs)
    # 数量并列时取面积大的，避免把大画面缩小
    assert target.width * target.height == max(s.width * s.height for s in specs)


def test_mixed_specs_are_conformed_and_concatenated(detected, tmp_path_factory):
    video, events, _ = detected
    tmp = tmp_path_factory.mktemp("conform")
    variant = _make_variant(video, tmp / "four3.mp4", "960:720")

    from kingclip.conform import VideoSpec, pick_target
    from kingclip.video.probe import probe

    target = pick_target(
        [
            VideoSpec(*probe(video).display_size, probe(video).fps),
            VideoSpec(*probe(variant).display_size, probe(variant).fps),
        ]
    )
    cfg = ClipConfig(default_pre=1.0, default_post=1.5, preset="ultrafast", crf=30,
                     subtitle=SubtitleConfig(enabled=False))

    segments = []
    for idx, source in enumerate((video, variant)):
        result = render(source, events[:1], cfg, tmp / f"out{idx}", concat=False, target=target)
        segments.append(result.segments[0])

    for segment in segments:
        meta = probe(segment.path)
        assert meta.display_size == (target.width, target.height), (
            f"{segment.path.name} 未被归一：{meta.display_size} != {target}")

    from kingclip.clip import concat_segments

    merged = concat_segments([s.path for s in segments], tmp / "merged.mp4")
    assert probe(merged).display_size == (target.width, target.height)


def test_conform_pads_instead_of_cropping(detected, tmp_path_factory):
    """4:3 素材转 16:9 必须补黑边，不能裁掉画面（裁切会切掉小地图和技能栏）。"""
    video, events, _ = detected
    tmp = tmp_path_factory.mktemp("letterbox")
    variant = _make_variant(video, tmp / "four3.mp4", "960:720")

    from kingclip.conform import VideoSpec

    target = VideoSpec(1280, 720, 30.0)
    cfg = ClipConfig(default_pre=1.0, default_post=1.5, preset="ultrafast", crf=30,
                     subtitle=SubtitleConfig(enabled=False))
    result = render(variant, events[:1], cfg, tmp / "out", concat=False, target=target)
    segment = result.segments[0]

    frame = _grab_frame(segment.path, 1.0, tmp / "letterbox.png")
    from kingclip.imaging.roi import imread_unicode

    image = imread_unicode(frame)
    assert image is not None
    left_bar = image[360, 20].mean()
    center = image[360, 640].mean()
    assert left_bar < 30, f"左侧未补黑边（亮度 {left_bar:.0f}），可能被裁切了"
    assert center > left_bar + 10, "画面中心应有内容"
