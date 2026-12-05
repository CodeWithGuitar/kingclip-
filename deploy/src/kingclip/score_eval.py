"""比分锚点的时间戳误差评估。

**这不是"真人标注"的 P/R/F1。**
真值来自另一条独立信号路径（更高采样帧率 + 完整 OCR 检测层），
给出的是"两条独立路径之间的一致性误差"，不能当产品准确率，
也不能替代真人逐帧标注的验收基线。差异大的样本必须抽帧目视核对。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from kingclip.scoreboard import KillMark


@dataclass(frozen=True)
class MarkMatch:
    pred: KillMark
    truth: KillMark
    error: float

    def as_dict(self) -> dict:
        return {
            "timestamp": self.pred.timestamp,
            "truth_timestamp": self.truth.timestamp,
            "error": round(self.error, 3),
            "score": list(self.pred.score),
        }


@dataclass(frozen=True)
class ScoreEvalReport:
    matched: list[MarkMatch]
    pred_only: list[KillMark]
    truth_only: list[KillMark]
    tolerance: float

    @property
    def errors(self) -> list[float]:
        return [m.error for m in self.matched]

    @property
    def mean_error(self) -> float:
        return round(float(np.mean(self.errors)), 3) if self.errors else 0.0

    @property
    def median_error(self) -> float:
        return round(float(np.median(self.errors)), 3) if self.errors else 0.0

    @property
    def p90_error(self) -> float:
        return round(float(np.percentile(self.errors, 90)), 3) if self.errors else 0.0

    @property
    def max_error(self) -> float:
        return round(max(self.errors), 3) if self.errors else 0.0

    @property
    def match_rate(self) -> float:
        total = len(self.matched) + len(self.truth_only)
        return round(len(self.matched) / total, 3) if total else 0.0

    def as_dict(self) -> dict:
        return {
            "tolerance": self.tolerance,
            "truth_count": len(self.matched) + len(self.truth_only),
            "pred_count": len(self.matched) + len(self.pred_only),
            "matched": len(self.matched),
            "pred_only": len(self.pred_only),
            "truth_only": len(self.truth_only),
            "match_rate": self.match_rate,
            "mean_error": self.mean_error,
            "median_error": self.median_error,
            "p90_error": self.p90_error,
            "max_error": self.max_error,
            "matches": [m.as_dict() for m in self.matched],
            "pred_only_times": [m.timestamp for m in self.pred_only],
            "truth_only_times": [m.timestamp for m in self.truth_only],
        }


def compare_marks(
    pred: list[KillMark], truth: list[KillMark], *, tolerance: float = 0.75
) -> ScoreEvalReport:
    """按时间差贪心一对一匹配，返回误差统计。纯函数。

    tolerance 取 0.75s：2fps 采样本身有 ±0.25s 量化误差，6fps 真值也有 ±0.08s，
    再加团战里多个人头被均匀铺开，0.75s 足以容纳正常抖动而不至于错配。
    """
    pairs: list[tuple[float, int, int]] = []
    for i, p in enumerate(pred):
        for j, t in enumerate(truth):
            delta = abs(p.timestamp - t.timestamp)
            if delta <= tolerance:
                pairs.append((delta, i, j))
    pairs.sort(key=lambda item: item[0])

    matched: list[MarkMatch] = []
    used_pred: set[int] = set()
    used_truth: set[int] = set()
    for delta, i, j in pairs:
        if i in used_pred or j in used_truth:
            continue
        matched.append(MarkMatch(pred[i], truth[j], round(delta, 3)))
        used_pred.add(i)
        used_truth.add(j)

    return ScoreEvalReport(
        matched=matched,
        pred_only=[m for i, m in enumerate(pred) if i not in used_pred],
        truth_only=[m for j, m in enumerate(truth) if j not in used_truth],
        tolerance=tolerance,
    )
