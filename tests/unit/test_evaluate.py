"""评估模块单元测试：标注读取、事件匹配、指标计算。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kingclip.config import load_keywords_config, load_pipeline_config
from kingclip.evaluate import (
    AnnotationError,
    EvalReport,
    GroundTruthEvent,
    evaluate,
    load_annotations,
)

KEYWORDS = load_keywords_config(load_pipeline_config())
DEDUPE = load_pipeline_config().dedupe


# ---------- 辅助 ----------


def write_gt(path: Path, rows: list[tuple[str, float, float, str]], bom: bool = False) -> Path:
    header = "video,start,end,event_type\n"
    body = "".join(f"{v},{s},{e},{t}\n" for v, s, e, t in rows)
    path.write_text(header + body, encoding="utf-8-sig" if bom else "utf-8")
    return path


def write_pred(root: Path, video: str, events: list[dict]) -> None:
    d = root / Path(video).stem
    d.mkdir(parents=True, exist_ok=True)
    (d / "events.json").write_text(
        json.dumps({"schema_version": "1.0", "events": events}, ensure_ascii=False),
        encoding="utf-8",
    )


def ev(ts: float, etype: str = "double_kill", conf: float = 0.9) -> dict:
    return {
        "timestamp": ts,
        "end_timestamp": ts,
        "event_type": etype,
        "label": etype,
        "tier": 0,
        "confidence": conf,
        "raw_text": etype,
        "frame_index": int(ts * 2),
        "screenshot_path": None,
    }


@pytest.fixture()
def workspace(tmp_path):
    (tmp_path / "pred").mkdir()
    return tmp_path


# ---------- 标注读取 ----------


def test_load_annotations_basic(tmp_path):
    path = write_gt(tmp_path / "a.csv", [("v1.mp4", 1.0, 3.0, "double_kill")])
    rows = load_annotations(path)
    assert len(rows) == 1
    assert rows[0] == GroundTruthEvent("v1.mp4", 1.0, 3.0, "double_kill")


def test_load_annotations_with_bom(tmp_path):
    path = write_gt(tmp_path / "b.csv", [("v1.mp4", 2.0, 4.0, "team_wipe")], bom=True)
    assert load_annotations(path)[0].event_type == "team_wipe"


def test_load_annotations_missing_column(tmp_path):
    path = tmp_path / "c.csv"
    path.write_text("video,start,event_type\nv,1,double_kill\n", encoding="utf-8")
    with pytest.raises(AnnotationError, match="缺少列"):
        load_annotations(path)


def test_load_annotations_bad_number(tmp_path):
    path = tmp_path / "d.csv"
    path.write_text("video,start,end,event_type\nv,abc,3,double_kill\n", encoding="utf-8")
    with pytest.raises(AnnotationError, match="不是数字"):
        load_annotations(path)


def test_load_annotations_end_before_start(tmp_path):
    path = tmp_path / "e.csv"
    path.write_text("video,start,end,event_type\nv,5,1,double_kill\n", encoding="utf-8")
    with pytest.raises(AnnotationError, match="end 早于 start"):
        load_annotations(path)


def test_load_annotations_missing_file(tmp_path):
    with pytest.raises(AnnotationError, match="不存在"):
        load_annotations(tmp_path / "nope.csv")


# ---------- 匹配 ----------


def test_exact_match_scores_tp(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "double_kill")])
    write_pred(workspace / "pred", "v1.mp4", [ev(10.4, "double_kill")])
    report = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    assert (report.tp, report.fn, report.fp, report.dup) == (1, 0, 0, 0)
    assert report.precision == 1.0 and report.recall == 1.0 and report.f1 == 1.0


def test_prediction_outside_tolerance_is_miss(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "double_kill")])
    write_pred(workspace / "pred", "v1.mp4", [ev(20.0, "double_kill")])
    report = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    assert (report.tp, report.fn, report.fp) == (0, 1, 1)
    assert report.miss_rate == 1.0


def test_tolerance_boundary_is_inclusive(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "double_kill")])
    write_pred(workspace / "pred", "v1.mp4", [ev(13.0, "double_kill")])
    report = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    assert report.tp == 1


def test_wrong_event_type_counts_as_miss_and_false_positive(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "penta_kill")])
    write_pred(workspace / "pred", "v1.mp4", [ev(10.0, "double_kill")])
    report = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    assert (report.tp, report.fn, report.fp) == (0, 1, 1)
    assert report.per_type()["penta_kill"]["fn"] == 1
    assert report.per_type()["double_kill"]["fp"] == 1


def test_duplicate_predictions_counted_separately(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "double_kill")])
    write_pred(
        workspace / "pred",
        "v1.mp4",
        [ev(10.0, "double_kill"), ev(11.5, "double_kill"), ev(12.0, "double_kill")],
    )
    report = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    assert report.tp == 1
    assert report.dup == 2
    assert report.fp == 0
    assert report.duplicate_rate == pytest.approx(2 / 3, abs=1e-4)


def test_unrelated_prediction_is_false_positive(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "double_kill")])
    write_pred(workspace / "pred", "v1.mp4", [ev(10.0, "double_kill"), ev(40.0, "team_wipe")])
    report = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    assert report.tp == 1 and report.fp == 1
    assert report.precision == 0.5


# ---------- 级联折叠 ----------


def test_collapse_merges_cascade_annotations(workspace):
    # 标注按"看到的每一条播报"记录：二连 3s、三连 6s
    ann = write_gt(
        workspace / "a.csv",
        [("v1.mp4", 3.0, 5.0, "double_kill"), ("v1.mp4", 6.0, 8.0, "triple_kill")],
    )
    write_pred(workspace / "pred", "v1.mp4", [ev(3.0, "triple_kill")])
    report = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    # 折叠后只剩 1 条 triple_kill，且被命中
    assert (report.tp, report.fn) == (1, 0)


def test_without_collapse_counts_each_banner(workspace):
    ann = write_gt(
        workspace / "a.csv",
        [("v1.mp4", 3.0, 5.0, "double_kill"), ("v1.mp4", 6.0, 8.0, "triple_kill")],
    )
    write_pred(workspace / "pred", "v1.mp4", [ev(3.0, "triple_kill")])
    report = evaluate(
        ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0, collapse_gt=False
    )
    assert report.tp == 1
    assert report.fn == 1  # 二连那条没有对应预测


# ---------- 边界与异常 ----------


def test_missing_predictions_marks_video(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "double_kill")])
    report = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    assert report.videos[0].missing_prediction is True
    assert report.fn == 1


def test_unknown_event_type_rejected(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "no_such_event")])
    with pytest.raises(AnnotationError, match="未知事件类型"):
        evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE)


def test_invalid_tolerance_rejected(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "double_kill")])
    with pytest.raises(ValueError, match="tolerance"):
        evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=0)


def test_multiple_videos_scored_separately(workspace):
    ann = write_gt(
        workspace / "a.csv",
        [("v1.mp4", 5.0, 7.0, "double_kill"), ("v2.mp4", 5.0, 7.0, "team_wipe")],
    )
    write_pred(workspace / "pred", "v1.mp4", [ev(5.0, "double_kill")])
    write_pred(workspace / "pred", "v2.mp4", [])
    report = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    assert len(report.videos) == 2
    assert report.tp == 1 and report.fn == 1


def test_report_serialization(workspace):
    ann = write_gt(workspace / "a.csv", [("v1.mp4", 10.0, 12.0, "double_kill")])
    write_pred(workspace / "pred", "v1.mp4", [ev(10.0, "double_kill")])
    report: EvalReport = evaluate(ann, workspace / "pred", KEYWORDS, DEDUPE, tolerance=3.0)
    data = report.to_dict()
    assert data["summary"]["f1"] == 1.0
    assert data["videos"][0]["matches"][0]["offset_sec"] == 0.0
    assert "Precision" in report.to_markdown()
    json.dumps(data)  # 必须可序列化


def test_negative_videos_are_scored_for_false_positives(workspace):
    ann = write_gt(workspace / "a.csv", [("positive.mp4", 10.0, 12.0, "double_kill")])
    write_pred(workspace / "pred", "positive.mp4", [ev(10.0, "double_kill")])
    write_pred(workspace / "pred", "negative.mp4", [ev(40.0, "team_wipe")])

    report = evaluate(
        ann, workspace / "pred", KEYWORDS, DEDUPE,
        tolerance=3.0, negative_videos=["negative.mp4"],
    )

    assert (report.tp, report.fn, report.fp, report.dup) == (1, 0, 1, 0)
    assert report.negative_videos == 1
    assert report.videos[1].false_positives[0].event_type == "team_wipe"


def test_empty_prediction_file_is_present_for_negative_video(workspace):
    ann = workspace / "empty.csv"
    ann.write_text("video,start,end,event_type\\n", encoding="utf-8")
    write_pred(workspace / "pred", "silent.mp4", [])

    report = evaluate(
        ann, workspace / "pred", KEYWORDS, DEDUPE,
        negative_videos=["silent.mp4"],
    )

    assert report.negative_videos == 1
    assert report.videos[0].missing_prediction is False
    assert report.fp == 0


def test_negative_only_evaluation_is_supported(workspace):
    ann = workspace / "empty.csv"
    ann.write_text("video,start,end,event_type\\n", encoding="utf-8")
    write_pred(workspace / "pred", "silent.mp4", [ev(6.0, "double_kill")])

    report = evaluate(
        ann, workspace / "pred", KEYWORDS, DEDUPE,
        negative_videos=["silent.mp4"],
    )

    assert (report.tp, report.fn, report.fp, report.dup) == (0, 0, 1, 0)
    assert report.precision == 0.0
    assert report.negative_videos == 1


def test_negative_video_cannot_also_have_event_annotations(workspace):
    ann = write_gt(workspace / "a.csv", [("same.mp4", 10.0, 12.0, "double_kill")])
    with pytest.raises(AnnotationError, match="不能同时"):
        evaluate(
            ann, workspace / "pred", KEYWORDS, DEDUPE,
            negative_videos=["same.mp4"],
        )


def test_load_negative_videos_ignores_comments_and_blank_lines(tmp_path):
    from kingclip.evaluate import load_negative_videos

    path = tmp_path / "negatives.txt"
    path.write_text("# verified empty clips\\n\\nsilent_a.mp4\\nsilent_b.mp4\\n", encoding="utf-8")
    assert load_negative_videos(path) == ["silent_a.mp4", "silent_b.mp4"]


def test_load_negative_videos_rejects_paths_and_duplicates(tmp_path):
    from kingclip.evaluate import load_negative_videos

    path = tmp_path / "negatives.txt"
    path.write_text("folder/video.mp4\\n", encoding="utf-8")
    with pytest.raises(AnnotationError, match="只能写视频文件名"):
        load_negative_videos(path)

    path.write_text("same.mp4\\nsame.mp4\\n", encoding="utf-8")
    with pytest.raises(AnnotationError, match="重复"):
        load_negative_videos(path)
