"""素材优先选段的单元测试：不碰 ffmpeg、不碰视频文件。

质量分是启发式，测试只能保证「排序规则可解释、可复现」，不能保证「和人的主观判断一致」。
所以这里断言的是规则本身，而不是"某一段一定更好看"。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kingclip.detect.dedupe import Event
from kingclip.motion import HighlightWindow, MotionPoint
from kingclip.restyle import SourceSpan
from kingclip.select import (
    Candidate,
    dropped_seconds,
    plan_budget,
    plan_slices,
    score_candidates,
    select_best,
)

V = Path("a.mp4")


def cand(
    start: float,
    duration: float,
    *,
    peak: float = 10.0,
    mean: float = 5.0,
    tier: int = 2,
    types: tuple[str, ...] = ("double_kill",),
    kills: int = 1,
) -> Candidate:
    return Candidate(
        span=SourceSpan(V, start, round(start + duration, 3)),
        event_types=types,
        tier=tier,
        peak=peak,
        mean=mean,
        kill_count=kills,
    )


# ---------- 打分 ----------


def test_quality_is_normalized_between_zero_and_one():
    scored = score_candidates([cand(0, 3, peak=40), cand(5, 3, peak=5), cand(10, 3, peak=20)])
    assert all(0.0 <= c.quality <= 1.0 for c in scored)


def test_higher_peak_wins_when_other_things_equal():
    scored = score_candidates([cand(0, 3, peak=30), cand(10, 3, peak=10)])
    assert scored[0].quality > scored[1].quality


def test_higher_tier_wins_when_motion_equal():
    scored = score_candidates([cand(0, 3, tier=5), cand(10, 3, tier=2)])
    assert scored[0].quality > scored[1].quality


def test_identical_candidates_get_same_score():
    scored = score_candidates([cand(0, 3), cand(10, 3)])
    assert scored[0].quality == scored[1].quality


def test_single_candidate_does_not_divide_by_zero():
    scored = score_candidates([cand(0, 3)])
    assert 0.0 <= scored[0].quality <= 1.0


def test_empty_input_scores_nothing():
    assert score_candidates([]) == []


# ---------- 预算内择优 ----------


def test_selection_respects_budget():
    candidates = [cand(i * 5, 3) for i in range(5)]
    chosen = select_best(candidates, max_total=7.0)
    assert sum(c.duration for c in chosen) <= 7.0 + 1e-6


def test_selection_prefers_higher_quality():
    low = cand(0, 3, peak=5, mean=2, tier=2)
    high = cand(10, 3, peak=40, mean=30, tier=5)
    chosen = select_best([low, high], max_total=3.5)
    assert [c.span.start for c in chosen] == [10.0]


def test_selection_returns_chronological_order():
    a = cand(20, 3, peak=30)
    b = cand(0, 3, peak=30)
    chosen = select_best([a, b], max_total=10.0)
    assert [c.span.start for c in chosen] == [0.0, 20.0]


def test_unlimited_budget_keeps_everything():
    candidates = [cand(i * 5, 3) for i in range(4)]
    chosen = select_best(candidates, max_total=0.0)
    assert len(chosen) == 4


def test_short_candidates_are_dropped():
    chosen = select_best([cand(0, 0.6), cand(10, 3)], max_total=60.0)
    assert [c.span.start for c in chosen] == [10.0]


def test_skips_candidate_that_does_not_fit_instead_of_truncating():
    """预算装不下就跳过，让更短的补位——截断会把这一波击杀的收尾砍掉。"""
    big = cand(0, 6, peak=50, mean=50, tier=5)
    small = cand(10, 2, peak=5, mean=5, tier=2)
    chosen = select_best([big, small], max_total=3.0)
    assert [c.span.start for c in chosen] == [10.0]


def test_empty_budget_returns_nothing_instead_of_best_effort():
    assert select_best([cand(0, 5)], max_total=1.0) == []


def test_no_candidates_returns_empty():
    assert select_best([], max_total=60.0) == []


def test_all_too_short_returns_empty():
    assert select_best([cand(0, 0.3), cand(5, 0.4)], max_total=60.0) == []


# ---------- 丢弃统计 ----------


def test_dropped_seconds_counts_unselected_material():
    candidates = [cand(0, 3, peak=50), cand(10, 2, peak=5)]
    chosen = select_best(candidates, max_total=3.5)
    assert dropped_seconds(candidates, chosen) == pytest.approx(2.0)


def test_dropped_seconds_zero_when_everything_selected():
    candidates = [cand(0, 3), cand(6, 2)]
    chosen = select_best(candidates, max_total=60.0)
    assert dropped_seconds(candidates, chosen) == 0.0


# ---------- 时长预算 ----------


def test_budget_music_is_smaller_than_material():
    b = plan_budget(19.7, music=10.0)
    assert b.target == pytest.approx(10.0)
    assert b.reason == "music"
    assert "参考音乐" in b.label


def test_budget_material_is_smaller_than_music():
    b = plan_budget(8.0, music=30.0)
    assert b.target == pytest.approx(8.0)
    assert b.reason == "material"
    assert "素材" in b.label


def test_budget_user_cap_wins():
    b = plan_budget(19.7, music=30.0, user_max=6.0)
    assert b.target == pytest.approx(6.0)
    assert b.reason == "user"
    assert "上限" in b.label


def test_budget_without_music_uses_material():
    b = plan_budget(12.0)
    assert b.target == pytest.approx(12.0)
    assert b.reason == "material"


def test_budget_without_material_is_empty():
    b = plan_budget(0.0, music=30.0)
    assert b.target == 0.0
    assert b.reason == "empty"


def test_budget_never_exceeds_any_constraint():
    b = plan_budget(19.7, music=10.0, user_max=6.0)
    assert b.target <= 19.7 and b.target <= 10.0 and b.target <= 6.0


# ---------- 按预算补足 ----------


PATTERN = [2.0, 1.0, 0.5, 1.5, 1.0, 0.75, 1.25]


def test_plan_slices_reaches_target_when_material_is_plentiful():
    candidates = [cand(i * 4.0, 3.8, peak=10 + i) for i in range(6)]
    _chosen, slices = plan_slices(candidates, pattern=PATTERN, target=10.0)
    produced = sum(s.duration for s in slices)
    assert produced >= 10.0 * 0.9, f"只产出 {produced:.2f}s，没补到 10s"


def test_plan_slices_never_exceeds_target():
    candidates = [cand(i * 4.0, 3.8, peak=10 + i) for i in range(6)]
    _chosen, slices = plan_slices(candidates, pattern=PATTERN, target=10.0)
    assert sum(s.duration for s in slices) <= 10.0 + 0.05


def test_plan_slices_stops_when_material_runs_out():
    candidates = [cand(0, 2.0), cand(10, 2.0)]
    _chosen, slices = plan_slices(candidates, pattern=PATTERN, target=60.0)
    assert 0 < sum(s.duration for s in slices) <= 4.1


def test_plan_slices_empty_candidates():
    assert plan_slices([], pattern=PATTERN, target=10.0) == ([], [])


def test_plan_slices_target_zero_keeps_everything():
    candidates = [cand(0, 3.0), cand(10, 3.0)]
    chosen, slices = plan_slices(candidates, pattern=PATTERN, target=0.0)
    assert len(chosen) == 2
    assert sum(s.duration for s in slices) > 0


def test_plan_slices_uses_best_candidate_first():
    low = cand(0, 3.0, peak=5, mean=2, tier=2)
    high = cand(10, 3.0, peak=50, mean=40, tier=5)
    chosen, _slices = plan_slices([low, high], pattern=PATTERN, target=3.2)
    assert [c.span.start for c in chosen] == [10.0]


# ---------- build_candidates 参数透传 ----------


def test_build_candidates_passes_trim_ratio(monkeypatch):
    """收边参数必须真的传到窗口函数，否则 CLI/调用方改了也没用。"""
    from kingclip import select as sel

    seen: dict = {}

    def fake_curve(meta, *, sample_fps=6.0):
        return [MotionPoint(0.0, 0.5), MotionPoint(0.2, 0.9)]

    def fake_expand(points, anchors, **kwargs):
        seen.update(kwargs)
        return [HighlightWindow(0.0, 1.0, 0.5, 0.9)]

    monkeypatch.setattr(sel, "motion_curve", fake_curve)
    monkeypatch.setattr(sel, "expand_around_anchors", fake_expand)
    monkeypatch.setattr(sel, "scan_death_frames", lambda meta, **kw: [])

    class Meta:
        path = str(V)

    events = [Event(0.1, "kill", "击杀", 1, 0.9, "3vs0", 3)]
    result = sel.build_candidates(Meta(), events, trim_ratio=0.75)
    assert len(result) == 1
    assert seen["trim_ratio"] == 0.75
    assert seen["pre_max"] == 6.0
    assert seen["post_max"] == 4.0


# ---------- 击杀密度优先 + 均衡取样 ----------


def test_kill_count_dominates_score():
    """动作量高但没击杀的窗口，分数必须低于杀得更多的窗口。"""
    few = [cand(0, 3.0, peak=100, mean=90, tier=1, kills=1)]
    many = [cand(10, 3.0, peak=10, mean=5, tier=1, kills=4)]
    scored = score_candidates(few + many)
    assert scored[1].quality > scored[0].quality


def test_density_breaks_tie_between_same_kill_count():
    """同样 2 杀，2.7s 窗口必须胜过 14s 窗口。"""
    # 动作量相同，只比密度；否则大动作量会盖过密度项，测不到本项作用
    long_win = [cand(0, 14.0, peak=50, mean=30, kills=2)]
    short_win = [cand(20, 2.7, peak=50, mean=30, kills=2)]
    scored = score_candidates(long_win + short_win)
    assert scored[1].quality > scored[0].quality


def test_kill_total_still_matters_over_density():
    """3 杀 / 9s 仍应胜过 2 杀 / 2s：总量是主项，密度不能翻盘。"""
    many = [cand(0, 9.0, peak=1, mean=1, kills=3)]
    dense = [cand(20, 2.0, peak=1, mean=1, kills=2)]
    scored = score_candidates(many + dense)
    assert scored[0].quality > scored[1].quality


def test_score_candidates_serializes_kill_count():
    scored = score_candidates([cand(0, 3.0, kills=3)])
    assert scored[0].as_dict()["kill_count"] == 3


def test_select_best_is_purely_kill_driven():
    """击杀数绝对优先：低击杀的前段不保底，预算全给高击杀窗口。"""
    cands = [
        cand(0, 2.0, peak=1, mean=1, tier=1, kills=1),
        cand(3, 2.0, peak=1, mean=1, tier=1, kills=1),
        cand(20, 2.0, peak=100, mean=100, tier=5, kills=5),
        cand(23, 2.0, peak=100, mean=100, tier=5, kills=5),
        cand(26, 2.0, peak=100, mean=100, tier=5, kills=5),
    ]
    chosen = select_best(cands, max_total=6.5)
    assert all(c.kill_count >= 5 for c in chosen)
    assert all(c.span.start >= 20 for c in chosen)


def test_select_best_small_budget_falls_back_to_quality():
    """预算太小装不下保底时，退回纯质量排序，不硬塞。"""
    cands = [cand(0, 2.0, peak=1, kills=1), cand(20, 2.0, peak=100, kills=5)]
    chosen = select_best(cands, max_total=2.5)
    assert len(chosen) == 1
    assert chosen[0].span.start == 20.0


def test_select_best_unlimited_budget_keeps_all():
    cands = [cand(0, 2.0), cand(10, 2.0), cand(20, 2.0)]
    assert len(select_best(cands, max_total=0)) == 3
