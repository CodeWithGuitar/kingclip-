"""击杀播报关键词匹配：精确 + 字符级模糊容错。"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from kingclip.config import KeywordsConfig, KeywordSpec

_FULLWIDTH = {ord(c): ord(c) - 0xFEE0 for c in "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ"}
_DROP_CHARS = set(" \t\r\n·.,:;!?、。，：；！？\"'“”‘’()（）[]【】<>《》-—_/\\|")


def normalize(text: str) -> str:
    """统一全半角、去空白与标点，便于比对。"""
    cleaned = text.translate(_FULLWIDTH).lower()
    return "".join(ch for ch in cleaned if ch not in _DROP_CHARS)


@dataclass
class Match:
    event_type: str
    label: str
    tier: int
    score: float
    canonical: str
    matched_text: str


@dataclass
class _AliasRule:
    event_type: str
    spec: KeywordSpec
    alias: str
    exact_only: bool


class KeywordMatcher:
    def __init__(self, config: KeywordsConfig) -> None:
        self.config = config
        self.rules: list[_AliasRule] = []
        exact_set = {normalize(w) for w in config.always_exact}
        for event_type, spec in config.events.items():
            for alias in spec.aliases:
                norm = normalize(alias)
                if len(norm) < 2:
                    continue
                self.rules.append(
                    _AliasRule(
                        event_type=event_type,
                        spec=spec,
                        alias=norm,
                        exact_only=norm in exact_set,
                    )
                )
        # 长词优先，避免"二连"抢先于"二连击破"
        self.rules.sort(key=lambda r: len(r.alias), reverse=True)

    def _fuzzy(self, candidate: str, alias: str) -> float:
        if len(alias) > len(candidate):
            return 0.0
        best = 0.0
        for size in {len(alias), len(alias) + 1}:
            if size > len(candidate):
                continue
            for i in range(0, len(candidate) - size + 1):
                window = candidate[i : i + size]
                if self.config.anchors and not any(a in window for a in self.config.anchors):
                    continue
                ratio = SequenceMatcher(None, window, alias).ratio()
                if ratio > best:
                    best = ratio
        return best

    def match(self, texts: list[str]) -> Match | None:
        if not texts:
            return None
        candidate = normalize("".join(texts))
        if not candidate:
            return None
        return self.match_normalized(candidate, raw="".join(texts))

    def match_normalized(self, candidate: str, raw: str = "") -> Match | None:
        best: Match | None = None
        for rule in self.rules:
            if rule.alias in candidate:
                score = 1.0
            elif not rule.exact_only and len(rule.alias) >= self.config.min_fuzzy_len:
                score = self._fuzzy(candidate, rule.alias)
                if score < self.config.fuzzy_threshold:
                    continue
            else:
                continue

            if best is None or (score, len(rule.alias)) > (best.score, len(best.canonical)):
                best = Match(
                    event_type=rule.event_type,
                    label=rule.spec.label,
                    tier=rule.spec.tier,
                    score=round(score, 4),
                    canonical=rule.alias,
                    matched_text=raw or candidate,
                )
        return best
