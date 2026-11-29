"""比分锚点误差评估的单元测试：纯逻辑，不读视频。"""

from __future__ import annotations

from kingclip.score_eval import compare_marks
from kingclip.scoreboard import KillMark


def mark(t: float) -> KillMark:
    return KillMark(t, "left", (3, 0))


def test_perfect_match_zero_error():
    marks = [mark(1.0), mark(5.0), mark(9.0)]
    report = compare_marks(marks, marks)
    assert len(report.matched) == 3
    assert report.mean_error == 0.0
    assert report.match_rate == 1.0
    assert not report.pred_only and not report.truth_only


def test_greedy_one_to_one_prevents_double_match():
    # 两个预测都靠近同一个真值，只能匹配一个
    report = compare_marks([mark(1.0), mark(1.1)], [mark(1.05)], tolerance=0.5)
    assert len(report.matched) == 1
    assert len(report.pred_only) == 1
    assert len(report.truth_only) == 0


def test_error_statistics():
    pred = [mark(1.0), mark(2.0), mark(3.0), mark(4.0)]
    truth = [mark(1.1), mark(2.2), mark(3.3), mark(4.4)]
    report = compare_marks(pred, truth)
    assert report.mean_error == 0.25
    assert report.median_error == 0.25
    assert report.max_error == 0.4
    assert report.p90_error >= 0.3


def test_unmatched_counts():
    report = compare_marks([mark(1.0), mark(20.0)], [mark(1.05), mark(30.0)])
    assert len(report.matched) == 1
    assert [m.timestamp for m in report.pred_only] == [20.0]
    assert [m.timestamp for m in report.truth_only] == [30.0]
    assert report.match_rate == 0.5


def test_tolerance_is_inclusive():
    report = compare_marks([mark(1.0)], [mark(1.75)], tolerance=0.75)
    assert len(report.matched) == 1
    report = compare_marks([mark(1.0)], [mark(1.76)], tolerance=0.75)
    assert len(report.matched) == 0


def test_empty_inputs_are_safe():
    report = compare_marks([], [])
    assert report.match_rate == 0.0
    assert report.mean_error == 0.0
    assert report.max_error == 0.0
    assert report.as_dict()["matched"] == 0


def test_as_dict_contains_worst_matches():
    report = compare_marks([mark(1.0)], [mark(1.2)])
    data = report.as_dict()
    assert data["matches"][0]["error"] == 0.2
    assert data["tolerance"] == 0.75
    assert data["pred_count"] == 1
