"""字幕生成单元测试：ASS 结构、时间格式、转义、样式换算。"""

from __future__ import annotations

import pytest

from kingclip.subtitle import SubtitleEntry, SubtitleError, build_ass, event_title_entries


def ass_of(**kwargs) -> str:
    defaults = {"width": 1920, "height": 1080}
    defaults.update(kwargs)
    return build_ass([SubtitleEntry(0.25, 2.25, "二连击破")], **defaults)


def test_contains_required_sections():
    text = ass_of()
    for section in ("[Script Info]", "[V4+ Styles]", "[Events]"):
        assert section in text


def test_play_resolution_matches_video():
    text = ass_of(width=1280, height=720)
    assert "PlayResX: 1280" in text
    assert "PlayResY: 720" in text


def test_dialogue_line_present():
    text = ass_of()
    assert "Dialogue: 0,0:00:00.25,0:00:02.25,KingClip,,0,0,0,,二连击破" in text


def style_fields(text: str) -> list[str]:
    line = next(line for line in text.splitlines() if line.startswith("Style:"))
    return line.split(",")


def test_font_size_scales_with_height():
    # 字号 = 画面高度 × font_size_ratio(0.05)
    assert style_fields(ass_of(width=1280, height=720))[2] == "36"
    assert style_fields(ass_of(width=1920, height=1080))[2] == "54"


def test_margin_scales_with_height():
    # MarginV = 画面高度 × margin_v_ratio(0.18)
    assert style_fields(ass_of(height=1080))[21] == "194"
    assert style_fields(ass_of(height=720))[21] == "130"


def test_box_style_uses_border_style_3():
    assert style_fields(ass_of(box=True))[15] == "3"


def test_outline_style_uses_border_style_1():
    assert style_fields(ass_of(box=False))[15] == "1"


def test_font_name_passed_through():
    assert "Source Han Sans SC" in ass_of(font_name="Source Han Sans SC")


# ---------- 时间格式 ----------


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0.0, "0:00:00.00"),
        (0.25, "0:00:00.25"),
        (65.5, "0:01:05.50"),
        (3661.4, "1:01:01.40"),
        (-3.0, "0:00:00.00"),
    ],
)
def test_timestamp_format(seconds, expected):
    text = build_ass([SubtitleEntry(seconds, seconds + 1, "x")], width=1920, height=1080)
    assert expected in text


# ---------- 转义 ----------


def test_braces_are_replaced():
    text = build_ass([SubtitleEntry(0, 1, "五连{绝世}")], width=1920, height=1080)
    assert "{" not in text.split("[Events]")[1]
    assert "五连（绝世）" in text


def test_newline_becomes_ass_break():
    text = build_ass([SubtitleEntry(0, 1, "第一行\n第二行")], width=1920, height=1080)
    assert r"第一行\N第二行" in text


# ---------- 异常 ----------


def test_empty_entries_raises():
    with pytest.raises(SubtitleError, match="没有字幕条目"):
        build_ass([], width=1920, height=1080)


def test_invalid_size_raises():
    with pytest.raises(SubtitleError, match="尺寸无效"):
        build_ass([SubtitleEntry(0, 1, "x")], width=0, height=0)


def test_reversed_interval_raises():
    with pytest.raises(SubtitleError, match="区间非法"):
        SubtitleEntry(2.0, 1.0, "x")


def test_empty_text_raises():
    with pytest.raises(SubtitleError, match="不能为空"):
        SubtitleEntry(0, 1, "   ")


# ---------- 标题条目 ----------


def test_title_entry_defaults():
    entries = event_title_entries("二连击破")
    assert len(entries) == 1
    assert entries[0].start == pytest.approx(0.25)
    assert entries[0].end == pytest.approx(2.25)


def test_title_truncated_by_short_clip():
    entries = event_title_entries("三连决胜", start=0.25, duration=2.0, clip_length=1.2)
    assert entries[0].end == pytest.approx(1.15)


def test_title_dropped_when_clip_too_short():
    assert event_title_entries("团灭", start=0.25, duration=2.0, clip_length=0.3) == []


def test_blank_label_gives_no_entry():
    assert event_title_entries("   ") == []
