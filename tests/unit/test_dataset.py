"""数据集审计单元测试：纯逻辑，不读视频。"""

from __future__ import annotations

import csv

from kingclip.dataset import (
    SampleInfo,
    audit,
    load_all_annotations,
    write_skeleton,
)
from kingclip.evaluate import GroundTruthEvent


def sample(
    name: str, width: int = 1920, height: int = 1080, fps: float = 60.0, duration: float = 20.0
) -> SampleInfo:
    return SampleInfo(name=name, width=width, height=height, fps=fps, duration=duration)


def gt(video: str, start: float, end: float, etype: str = "double_kill") -> GroundTruthEvent:
    return GroundTruthEvent(video=video, start=start, end=end, event_type=etype)


# ---------- 一致性检查 ----------


def test_annotation_for_missing_video_is_error():
    report = audit([sample("a.mp4")], [gt("a.mp4", 1, 2), gt("ghost.mp4", 1, 2)])
    assert any(i.level == "error" and "不存在" in i.message for i in report.issues)


def test_unannotated_sample_is_warning():
    report = audit([sample("a.mp4"), sample("b.mp4")], [gt("a.mp4", 1, 2)])
    assert any(i.level == "warning" and i.video == "b.mp4" for i in report.issues)


def test_out_of_range_annotation_is_error():
    report = audit([sample("a.mp4", duration=10.0)], [gt("a.mp4", 8, 30)])
    assert any(i.level == "error" and "超出视频时长" in i.message for i in report.issues)


def test_start_beyond_duration_is_error():
    report = audit([sample("a.mp4", duration=10.0)], [gt("a.mp4", 15, 18)])
    assert any(i.level == "error" and "起点超过" in i.message for i in report.issues)


def test_reversed_interval_is_error():
    report = audit([sample("a.mp4")], [gt("a.mp4", 5, 3)])
    assert any(i.level == "error" and "非法" in i.message for i in report.issues)


def test_zero_length_interval_is_error():
    report = audit([sample("a.mp4")], [gt("a.mp4", 5, 5)])
    assert any("非法" in i.message for i in report.errors)


def test_overlapping_same_type_is_warning():
    report = audit(
        [sample("a.mp4", duration=60.0)],
        [gt("a.mp4", 1, 5), gt("a.mp4", 4, 8)],
    )
    assert any(i.level == "warning" and "重叠" in i.message for i in report.issues)


def test_overlapping_different_types_is_fine():
    report = audit(
        [sample("a.mp4", duration=60.0)],
        [gt("a.mp4", 1, 5, "double_kill"), gt("a.mp4", 4, 8, "triple_kill")],
    )
    assert not any("重叠" in i.message for i in report.issues)


# ---------- 覆盖度与规模 ----------


def test_single_resolution_triggers_coverage_warning():
    samples = [sample("a.mp4"), sample("b.mp4"), sample("c.mp4")]
    report = audit(samples, [gt("a.mp4", 1, 2)])
    assert any("分辨率×帧率完全相同" in i.message for i in report.issues)


def test_mixed_resolution_no_coverage_warning():
    samples = [sample("a.mp4"), sample("b.mp4", width=1280, height=720, fps=30.0)]
    report = audit(samples, [gt("a.mp4", 1, 2)])
    assert not any("分辨率×帧率完全相同" in i.message for i in report.issues)


def test_below_targets_not_ready():
    report = audit([sample("a.mp4")], [gt("a.mp4", 1, 2)], min_videos=10, min_events=50)
    assert report.ready() is False
    assert any("样本数" in i.message for i in report.issues)
    assert any("标注事件数" in i.message for i in report.issues)


def test_enough_data_is_ready():
    samples = [sample(f"v{i}.mp4", width=1920 if i % 2 else 1280, height=1080 if i % 2 else 720)
               for i in range(12)]
    rows = [gt(f"v{i}.mp4", 1, 2) for i in range(12) for _ in range(5)]
    report = audit(samples, rows, min_videos=10, min_events=50)
    assert report.ready() is True
    assert len(report.errors) == 0


def test_coverage_counts_by_resolution_and_fps():
    samples = [
        sample("a.mp4", 1920, 1080, 60),
        sample("b.mp4", 1920, 1080, 60),
        sample("c.mp4", 1280, 720, 30),
    ]
    cov = audit(samples, []).coverage()
    assert cov["1920x1080@60"] == 2
    assert cov["1280x720@30"] == 1


def test_per_type_counts():
    rows = [
        gt("a.mp4", 1, 2, "double_kill"),
        gt("a.mp4", 3, 4, "double_kill"),
        gt("a.mp4", 5, 6, "team_wipe"),
    ]
    assert audit([sample("a.mp4")], rows).per_type() == {"double_kill": 2, "team_wipe": 1}


# ---------- 骨架生成与合并读取 ----------


def test_skeleton_only_lists_unannotated(tmp_path):
    samples = [sample("a.mp4"), sample("b.mp4")]
    out = tmp_path / "skeleton.csv"
    count = write_skeleton(out, samples, [gt("a.mp4", 1, 2)])
    assert count == 1
    text = out.read_text(encoding="utf-8-sig")
    assert "b.mp4" in text
    assert "a.mp4" not in text
    assert text.splitlines()[0] == "video,start,end,event_type"


def test_skeleton_is_valid_csv(tmp_path):
    out = tmp_path / "skeleton.csv"
    write_skeleton(out, [sample("a.mp4")], [])
    rows = list(csv.reader(out.open(encoding="utf-8-sig")))
    assert rows[0] == ["video", "start", "end", "event_type"]
    assert rows[1] == ["a.mp4", "", "", ""]


def test_load_all_annotations_merges_files(tmp_path):
    for idx, name in enumerate(["one.csv", "two.csv"]):
        (tmp_path / name).write_text(
            f"video,start,end,event_type\nv{idx}.mp4,1,2,double_kill\n", encoding="utf-8"
        )
    rows, issues = load_all_annotations(tmp_path)
    assert len(rows) == 2
    assert issues == []


def test_load_all_annotations_reports_broken_file(tmp_path):
    (tmp_path / "bad.csv").write_text("totally,wrong\n1,2\n", encoding="utf-8")
    rows, issues = load_all_annotations(tmp_path)
    assert rows == []
    assert any(i.level == "error" for i in issues)


def test_missing_directories_are_reported(tmp_path):
    rows, issues = load_all_annotations(tmp_path / "nope")
    assert rows == []
    assert issues and "不存在" in issues[0].message


def test_report_serialization():
    report = audit([sample("a.mp4")], [gt("a.mp4", 1, 2)])
    data = report.as_dict()
    assert data["videos"] == 1
    assert data["events"] == 1
    assert data["ready_for_baseline"] is False
    assert "targets" in data


def test_explicit_negative_video_counts_as_classified_sample():
    report = audit(
        [sample("positive.mp4"), sample("silent.mp4")],
        [gt("positive.mp4", 1, 2)],
        negative_videos=["silent.mp4"],
    )
    assert report.annotated_videos == {"positive.mp4", "silent.mp4"}
    assert report.negative_videos == {"silent.mp4"}
    assert not any(issue.video == "silent.mp4" for issue in report.warnings)


def test_negative_video_missing_from_sample_dir_is_error():
    report = audit(
        [sample("positive.mp4")],
        [gt("positive.mp4", 1, 2)],
        negative_videos=["ghost.mp4"],
    )
    assert any(issue.level == "error" and issue.video == "ghost.mp4" for issue in report.issues)


def test_video_cannot_be_positive_and_negative():
    report = audit(
        [sample("same.mp4")],
        [gt("same.mp4", 1, 2)],
        negative_videos=["same.mp4"],
    )
    assert any(issue.level == "error" and "不能同时" in issue.message for issue in report.issues)


def test_ready_requires_every_sample_to_be_classified():
    samples = [sample(f"v{i}.mp4", width=1920 if i % 2 else 1280) for i in range(10)]
    rows = [gt(f"v{i}.mp4", 1, 2) for i in range(10) for _ in range(5)]
    rows = rows[:-5]
    report = audit(samples, rows, min_videos=10, min_events=45)
    assert report.ready() is False
    assert any(issue.video == "v9.mp4" for issue in report.warnings)


def test_skeleton_does_not_include_confirmed_negative_videos(tmp_path):
    out = tmp_path / "skeleton.csv"
    count = write_skeleton(
        out,
        [sample("positive.mp4"), sample("silent.mp4"), sample("todo.mp4")],
        [gt("positive.mp4", 1, 2)],
        negative_videos=["silent.mp4"],
    )
    assert count == 1
    text = out.read_text(encoding="utf-8-sig")
    assert "todo.mp4" in text
    assert "silent.mp4" not in text
