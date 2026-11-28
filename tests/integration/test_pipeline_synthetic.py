"""端到端集成测试：真实解码 + 真实 OCR + 真实去重。

合成视频时间轴（见 conftest）：
  3.0–5.5s  二连击破
  6.0–8.0s  三连决胜  → 应被级联合并，起点回溯到 3.0s
 12.0–14.0s 团灭
 17.0–18.5s 一血
"""

from __future__ import annotations

import json

import pytest

from kingclip.config import load_pipeline_config
from kingclip.pipeline import analyze

pytestmark = pytest.mark.slow

TOLERANCE = 0.7  # 2 FPS 抽帧的时间量化误差为 0.5s


@pytest.fixture(scope="module")
def result(synth_video, tmp_path_factory):
    video, _truth = synth_video
    out = tmp_path_factory.mktemp("out")
    return analyze(video, load_pipeline_config(), output_dir=out)


def test_no_frame_errors(result):
    assert result.errors == []


def test_detects_expected_event_count(result):
    assert len(result.events) == 3, [e.as_dict() for e in result.events]


def test_event_types_and_timestamps(result):
    got = [(e.event_type, round(e.timestamp, 1)) for e in result.events]
    assert got == [
        ("triple_kill", 3.0),
        ("team_wipe", 12.0),
        ("first_blood", 17.0),
    ]


def test_cascade_merged_double_into_triple(result):
    triple = next(e for e in result.events if e.event_type == "triple_kill")
    assert triple.merged_count > 1
    assert "double_kill" in triple.merged_from


def test_confidence_is_reasonable(result):
    for event in result.events:
        assert 0.5 <= event.confidence <= 1.0, event.as_dict()


def test_timestamps_within_sampling_tolerance(result):
    for event, expected in zip(result.events, (3.0, 12.0, 17.0), strict=True):
        assert abs(event.timestamp - expected) <= TOLERANCE


def test_events_json_written_and_valid(result):
    path = result.output_dir / "events.json"
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema_version"] == "1.0"
    assert data["video"]["width"] == 1280
    assert isinstance(data["events"], list) and len(data["events"]) == 3
    required = {"timestamp", "event_type", "confidence", "screenshot_path", "needs_review"}
    assert required.issubset(data["events"][0].keys())


def test_metrics_written(result):
    path = result.output_dir / "metrics.json"
    assert path.exists()
    metrics = json.loads(path.read_text(encoding="utf-8"))
    assert metrics["frames_sampled"] == 40  # 20s @ 2fps
    assert metrics["peak_memory_mb"] > 0
    assert metrics["elapsed_sec"] > 0


def test_screenshots_saved_for_each_event(result):
    for event in result.events:
        assert event.screenshot_path is not None
        from pathlib import Path

        assert Path(event.screenshot_path).exists()
        assert Path(event.screenshot_path).stat().st_size > 500


def test_orphan_screenshots_cleaned(result):
    shots = list((result.output_dir / "screenshots").glob("*.jpg"))
    assert len(shots) == len(result.events)


def test_fps_override_changes_sample_count(synth_video, tmp_path_factory):
    video, _ = synth_video
    cfg = load_pipeline_config()
    cfg = cfg.model_copy(update={"fps": 1.0})
    out = tmp_path_factory.mktemp("out_1fps")
    res = analyze(video, cfg, output_dir=out)
    assert res.metrics.frames_sampled == 20
    # 1 FPS 下仍应识别出全部三类事件
    assert {e.event_type for e in res.events} == {"triple_kill", "team_wipe", "first_blood"}
