"""关键词匹配单元测试（不加载 OCR，毫秒级）。"""

from __future__ import annotations

import pytest

from kingclip.config import KeywordsConfig, load_keywords, load_pipeline_config


@pytest.fixture(scope="module")
def matcher():
    return load_keywords(load_pipeline_config())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("二连击破", "double_kill"),
        ("三连决胜", "triple_kill"),
        ("四连超凡", "quadra_kill"),
        ("五连绝世", "penta_kill"),
        ("一血", "first_blood"),
        ("团灭", "team_wipe"),
    ],
)
def test_exact_keywords(matcher, text, expected):
    match = matcher.match([text])
    assert match is not None, text
    assert match.event_type == expected
    assert match.score == 1.0


def test_fuzzy_tolerates_single_ocr_error(matcher):
    # "破" 被识别成 "玻"，1 字之差
    match = matcher.match(["二连击玻"])
    assert match is not None
    assert match.event_type == "double_kill"
    assert match.score >= 0.75


def test_fuzzy_rejects_unrelated_text(matcher):
    for text in ("全军出击", "欢迎来到王者荣耀", "敌方水晶", "第一波兵线"):
        assert matcher.match([text]) is None, text


def test_short_words_are_exact_only(matcher):
    # "一血" 只有 2 字，模糊匹配极易误报，错一个字就不该匹配
    assert matcher.match(["一血"]) is not None
    assert matcher.match(["一皿"]) is None
    # 播报旁有其它文字时仍应命中（OCR 常附带无关字符）
    assert matcher.match(["一血！"]) is not None


def test_multiple_boxes_are_joined(matcher):
    # OCR 把一行字拆成两个框
    match = matcher.match(["二连", "击破"])
    assert match is not None
    assert match.event_type == "double_kill"


def test_longer_alias_wins(matcher):
    match = matcher.match(["二连击破"])
    assert match is not None
    assert match.canonical == "二连击破"


def test_empty_input(matcher):
    assert matcher.match([]) is None
    assert matcher.match([""]) is None


def test_fullwidth_normalization():
    cfg = KeywordsConfig(
        events={"double_kill": {"label": "二连击破", "tier": 2, "aliases": ["二连击破"]}}
    )
    from kingclip.detect.keywords import KeywordMatcher

    m = KeywordMatcher(cfg)
    assert m.match(["二连击破"]) is not None
    assert m.match([" 二连 击破 "]) is not None
