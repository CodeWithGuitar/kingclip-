"""按参考节奏重组：切点检测、BPM 估计、切片与渲染的集成验证。

关键：用「已知答案」的合成参考视频来验证，而不是拿一段来路不明的视频说"看起来对"。
"""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from kingclip.config import ClipConfig, load_pipeline_config
from kingclip.pipeline import analyze
from kingclip.restyle import (
    RestyleError,
    build_spans,
    reference_durations,
    render_restyle,
    slice_by_durations,
    slice_by_rhythm,
    snap_durations,
    verify,
)
from kingclip.style import analyze_style, estimate_bpm_from_audio
from kingclip.video.probe import probe

pytestmark = pytest.mark.slow

# 8 个镜头，总长 10 秒；硬切清晰可辨
REF_SHOTS = [2.0, 1.0, 0.5, 1.5, 1.0, 0.8, 1.2, 2.0]
REF_BPM = 120


def _write_click_track(path: Path, duration: float, bpm: float, rate: int = 22050) -> Path:
    """生成节拍器音轨：每拍一个短促脉冲，用于验证 BPM 估计。"""
    total = int(duration * rate)
    data = np.zeros(total, dtype=np.float32)
    period = 60.0 / bpm
    click_len = int(0.03 * rate)
    envelope = np.exp(-np.linspace(0, 6, click_len)).astype(np.float32)
    t = 0.0
    while t < duration:
        idx = int(t * rate)
        end = min(total, idx + click_len)
        data[idx:end] += envelope[: end - idx] * 0.9
        t += period
    pcm = np.clip(data, -1, 1)
    pcm = (pcm * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        fh.writeframes(pcm.tobytes())
    return path


def build_reference(path: Path, shots: list[float], bpm: float, size=(640, 360), fps: int = 30) -> Path:
    """合成一段「每个镜头纯色 + 节拍器音轨」的参考视频。"""
    width, height = size
    total = sum(shots)
    colors = [
        (30, 40, 60), (120, 40, 40), (40, 120, 60), (140, 120, 40),
        (60, 40, 120), (40, 110, 120), (110, 60, 90), (90, 90, 90),
    ]

    wav = _write_click_track(path.with_suffix(".wav"), total, bpm)

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
        "-r", str(fps), "-i", "-",
        "-i", str(wav),
        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for idx, shot_len in enumerate(shots):
            frame = np.zeros((height, width, 3), dtype=np.uint8)
            frame[:, :] = colors[idx % len(colors)]
            count = int(round(shot_len * fps))
            for _ in range(count):
                proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
        proc.wait()
    assert proc.returncode == 0, "合成参考视频失败"
    return path


@pytest.fixture(scope="module")
def reference(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("ref") / "reference.mp4"
    return build_reference(out, REF_SHOTS, REF_BPM)


def test_probe_reference(reference):
    meta = probe(reference)
    assert meta.duration_sec == pytest.approx(sum(REF_SHOTS), abs=0.3)


def test_detects_known_cut_points(reference):
    profile = analyze_style(reference, sample_fps=10.0)
    expected = np.cumsum(REF_SHOTS)[:-1]  # 最后一个不算切点
    assert len(profile.cut_points) == len(expected), (
        f"切点数量不符：检测到 {profile.cut_points}，期望 {expected.tolist()}")
    for got, want in zip(profile.cut_points, expected, strict=False):
        assert abs(got - want) <= 0.35, f"切点偏移过大：{got} vs {want}"


def test_shot_durations_match_reference(reference):
    profile = analyze_style(reference, sample_fps=10.0)
    assert len(profile.shot_durations) == len(REF_SHOTS)
    for got, want in zip(profile.shot_durations, REF_SHOTS, strict=False):
        assert abs(got - want) <= 0.4, f"镜头时长不符：{got} vs {want}"


def test_bpm_matches_click_track(reference):
    profile = analyze_style(reference, sample_fps=10.0)
    assert profile.bpm == pytest.approx(REF_BPM, abs=6.0), f"BPM 估计偏差过大：{profile.bpm}"


def test_beats_are_detected(reference):
    profile = analyze_style(reference, sample_fps=10.0)
    assert len(profile.beat_times) >= 15  # 10 秒 @120BPM 约 21 拍
    gaps = np.diff(profile.beat_times)
    assert np.allclose(gaps, 0.5, atol=0.05)


def test_bpm_from_synthetic_track(tmp_path):
    wav = _write_click_track(tmp_path / "click.wav", 8.0, 90)
    import wave as _w

    with _w.open(str(wav), "rb") as fh:
        rate = fh.getframerate()
        raw = fh.readframes(fh.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    bpm, beats = estimate_bpm_from_audio(samples, rate)
    assert bpm == pytest.approx(90, abs=5)
    assert len(beats) >= 10


# ---------- 重组 ----------


DEMO_CUT = {"preset": "ultrafast", "crf": 30}


def test_restyle_produces_one_slice_per_shot(reference, synth_video, tmp_path):
    profile = analyze_style(reference, sample_fps=10.0)
    durations = reference_durations(profile, skip_tail=False)

    video, _truth = synth_video
    cfg = load_pipeline_config()
    result = analyze(video, cfg, output_dir=tmp_path / "analyze")
    spans = build_spans(video, result.meta.duration_sec, result.events, pre=3.0, post=2.0)
    assert spans, "合成素材应能识别出高光窗口"

    slices = slice_by_durations(spans, durations)
    assert len(slices) == len(durations)

    clip_cfg = ClipConfig(**DEMO_CUT, subtitle=cfg.clip.subtitle.model_copy(update={"enabled": False}))
    rendered = render_restyle(slices, clip_cfg, tmp_path / "out")

    assert rendered.output_path is not None and rendered.output_path.exists()
    assert rendered.total_duration == pytest.approx(sum(durations), abs=1.0)
    assert verify(rendered, sum(durations)) == []


def test_restyle_stops_when_material_runs_out(reference, synth_video, tmp_path):
    """素材比参考短时，宁可提前结束，也不重复使用同一段画面。"""
    profile = analyze_style(reference, sample_fps=10.0)
    durations = [d * 8 for d in reference_durations(profile, skip_tail=False)]  # 拉长 8 倍

    video, _truth = synth_video
    cfg = load_pipeline_config()
    result = analyze(video, cfg, output_dir=tmp_path / "analyze2")
    spans = build_spans(video, result.meta.duration_sec, result.events, pre=2.0, post=1.0)

    slices = slice_by_durations(spans, durations)
    assert len(slices) < len(durations)
    total = sum(s.duration for s in slices)
    span_total = sum(s.duration for s in spans)
    assert total <= span_total + 0.01


def test_restyle_with_bgm_from_reference(reference, synth_video, tmp_path):
    """成片必须真的带上参考音轨，否则用户要的「BGM 取自参考视频」就没实现。"""
    profile = analyze_style(reference, sample_fps=10.0)
    durations, alignment = snap_durations(
        reference_durations(profile, skip_tail=False), profile.beat_times
    )
    assert alignment > 0.5, f"参考切点本就踩在拍上，吸附率不应这么低：{alignment}"

    video, _truth = synth_video
    cfg = load_pipeline_config()
    analyzed = analyze(video, cfg, output_dir=tmp_path / "an")
    spans = build_spans(video, analyzed.meta.duration_sec, analyzed.events, pre=3.0, post=2.0)
    slices = slice_by_durations(spans, durations)

    from kingclip.audio import extract_audio

    bgm = extract_audio(reference, tmp_path / "bgm.m4a")
    clip_cfg = ClipConfig(**DEMO_CUT, subtitle=cfg.clip.subtitle.model_copy(update={"enabled": False}))
    rendered = render_restyle(slices, clip_cfg, tmp_path / "out", bgm=bgm)

    assert rendered.output_path is not None
    meta = probe(rendered.output_path)
    assert meta.has_audio is True
    assert meta.duration_sec == pytest.approx(sum(durations), abs=1.2)


def test_restyle_rejects_missing_bgm(reference, synth_video, tmp_path):
    profile = analyze_style(reference, sample_fps=10.0)
    durations = reference_durations(profile, skip_tail=False)
    video, _truth = synth_video
    cfg = load_pipeline_config()
    analyzed = analyze(video, cfg, output_dir=tmp_path / "an2")
    spans = build_spans(video, analyzed.meta.duration_sec, analyzed.events, pre=3.0, post=2.0)
    slices = slice_by_durations(spans, durations)
    with pytest.raises(RestyleError, match="BGM 文件不存在"):
        render_restyle(
            slices, ClipConfig(**DEMO_CUT), tmp_path / "o2",
            bgm=tmp_path / "nope.m4a",
        )


# ---------- 素材优先（shape 模式）----------


def test_candidates_carry_event_metadata(synth_video, tmp_path):
    """候选窗口必须知道自己包含哪些击杀——否则选段没法按档次排序。"""
    from kingclip.select import build_candidates

    video, _truth = synth_video
    cfg = load_pipeline_config()
    analyzed = analyze(video, cfg, output_dir=tmp_path / "an_meta")
    candidates = build_candidates(analyzed.meta, analyzed.events)

    assert candidates, "合成素材应能提出候选窗口"
    assert all(c.event_types for c in candidates)
    assert all(c.duration >= 1.0 for c in candidates)
    assert max(c.tier for c in candidates) >= 2  # 合成时间轴里有二连/三连
    assert all(0.0 <= c.quality <= 1.0 for c in candidates)


def test_shape_output_is_driven_by_material_not_reference_total(reference, synth_video, tmp_path):
    """核心承诺：成片多长由素材决定，参考只定节奏密度。

    注意：参考越密（镜头越短），切刀越多、跳掉的间隙也越多，总长会有 15% 左右的
    自然浮动——这是跳切本身的代价，不是"削足适履"。所以要断言的是
    「总长贴着素材走」，而不是「和参考总长相等」。
    """
    from kingclip.select import build_candidates, select_best

    profile = analyze_style(reference, sample_fps=10.0)
    pattern = reference_durations(profile, skip_tail=True)

    video, _truth = synth_video
    cfg = load_pipeline_config()
    analyzed = analyze(video, cfg, output_dir=tmp_path / "an_shape")
    spans = [c.span for c in select_best(build_candidates(analyzed.meta, analyzed.events))]
    assert spans
    material = sum(s.duration for s in spans)

    dense = sum(s.duration for s in slice_by_rhythm(spans, pattern))
    sparse = sum(s.duration for s in slice_by_rhythm(spans, pattern[:2]))

    for total, name in ((dense, "密节奏"), (sparse, "疏节奏")):
        assert total > material * 0.7, f"{name}成片 {total:.2f}s 只用了 {material:.2f}s 素材的七成"
        assert total <= material + 0.5, f"{name}成片 {total:.2f}s 超过了素材总长"

    # 参考只有 3 秒时，成片也远长于 3 秒——说明没有被参考总长封顶
    assert sparse > sum(pattern[:2]) * 1.5
    assert abs(dense - sparse) < 2.0


def test_shape_render_matches_plan_and_keeps_audio(reference, synth_video, tmp_path):
    """跑一次真实渲染：时长与计划一致、有音轨、无字幕文件。"""
    from kingclip.select import build_candidates, select_best

    profile = analyze_style(reference, sample_fps=10.0)
    pattern = reference_durations(profile, skip_tail=True)

    video, _truth = synth_video
    cfg = load_pipeline_config()
    analyzed = analyze(video, cfg, output_dir=tmp_path / "an_render")
    spans = [c.span for c in select_best(build_candidates(analyzed.meta, analyzed.events))]
    slices = slice_by_rhythm(spans, pattern, beats=profile.beat_times)
    planned = sum(s.duration for s in slices)

    clip_cfg = ClipConfig(
        **DEMO_CUT, subtitle=cfg.clip.subtitle.model_copy(update={"enabled": False}),
    )
    rendered = render_restyle(slices, clip_cfg, tmp_path / "shape_out")

    assert rendered.output_path is not None
    meta = probe(rendered.output_path)
    assert meta.duration_sec == pytest.approx(planned, abs=0.8)
    assert meta.has_audio is True
    assert not list((tmp_path / "shape_out").rglob("*.ass")), "字幕应为关闭状态"


# ---------- 时长预算（收尾补齐）----------


def test_extend_tail_fills_budget_without_extra_cut(synth_video):
    """收尾补齐：延长最后一刀，而不是新增一刀（新增会多一个不在拍上的切点）。"""
    from kingclip.restyle import Slice, extend_tail

    video, _truth = synth_video
    slices = [Slice(video=video, start=2.0, duration=1.5), Slice(video=video, start=4.0, duration=1.0)]
    out = extend_tail(slices, 3.0)

    assert len(out) == 2, "不应新增切点"
    assert sum(s.duration for s in out) == pytest.approx(3.0, abs=0.01)
    assert out[-1].start == 4.0 and out[-1].duration == pytest.approx(1.5)


def test_extend_tail_noop_when_no_room_at_source_end(synth_video):
    """素材已经放到尾端就不硬撑——宁可短一点，也不要黑帧。"""
    from kingclip.restyle import Slice, extend_tail

    video, _truth = synth_video
    at_end = [Slice(video=video, start=18.5, duration=1.5)]  # 合成素材 20s
    out = extend_tail(at_end, 4.0)
    assert out == at_end


def test_extend_tail_noop_when_target_already_met(synth_video):
    from kingclip.restyle import Slice, extend_tail

    video, _truth = synth_video
    slices = [Slice(video=video, start=2.0, duration=2.0)]
    assert extend_tail(slices, 2.0) == slices


def test_budget_target_is_reached_on_real_material(synth_video, tmp_path):
    """目标 5 秒就该出 5 秒，误差不超过 0.3s。"""
    from kingclip.select import build_candidates, plan_budget, plan_slices

    video, _truth = synth_video
    cfg = load_pipeline_config()
    analyzed = analyze(video, cfg, output_dir=tmp_path / "an_budget")
    candidates = build_candidates(analyzed.meta, analyzed.events)
    assert candidates

    budget = plan_budget(sum(c.duration for c in candidates), music=5.0)
    assert budget.target == pytest.approx(5.0)

    _chosen, slices = plan_slices(
        candidates, pattern=[2.0, 1.0, 0.5, 1.5, 1.0], beats=[], target=budget.target
    )
    produced = sum(s.duration for s in slices)
    assert produced == pytest.approx(5.0, abs=0.3), f"产出 {produced:.2f}s，与目标 5s 相差过大"


# ---------- 时长预算（收尾补齐）----------


