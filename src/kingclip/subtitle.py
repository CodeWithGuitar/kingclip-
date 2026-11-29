"""字幕生成（ASS 格式，交给 FFmpeg 的 libass 渲染）。

为什么用 ASS 而不是 drawtext
----------------------------
drawtext 的文本直接写在 filter 字符串里，中文标点、逗号、冒号都会和 filter 语法
打架，需要多层转义，极难维护。ASS 是独立文件，文本原样写入，样式（描边、位置、
行距）也有完整表达力。

字体是这里唯一的坑：libass 按字体名匹配，匹配不到不会报错，只会把中文渲染成
方框（豆腐块）。因此调用方必须做"渲染后回读"的验证，见 tests/integration。
"""

from __future__ import annotations

from dataclasses import dataclass


class SubtitleError(RuntimeError):
    """字幕生成失败。"""


@dataclass
class SubtitleEntry:
    start: float
    end: float
    text: str

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise SubtitleError(f"字幕区间非法: {self.start}~{self.end}")
        if not self.text.strip():
            raise SubtitleError("字幕文本不能为空")


def _ts(seconds: float) -> str:
    """ASS 时间格式 H:MM:SS.cc（厘秒）。"""
    if seconds < 0:
        seconds = 0.0
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def _escape(text: str) -> str:
    """ASS 里花括号是样式覆盖标记，换行用 \\N。"""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("{", "（").replace("}", "）")
    return cleaned.replace("\n", r"\N")


def build_ass(
    entries: list[SubtitleEntry],
    *,
    width: int,
    height: int,
    font_name: str = "Microsoft YaHei",
    font_size_ratio: float = 0.05,
    primary_colour: str = "&H00FFFFFF",
    outline_colour: str = "&H00000000",
    outline: float = 2.5,
    shadow: float = 0.0,
    margin_v_ratio: float = 0.18,
    bold: bool = True,
    box: bool = True,
    box_colour: str = "&H99000000",
    box_padding: int = 14,
) -> str:
    """生成 ASS 字幕文本。字号与边距都按画面高度比例换算，适配任意分辨率。

    box=True 时用不透明底衬（BorderStyle=3），保证在技能图标、亮色地面等
    复杂背景上依然可读；此时 outline 参数充当底衬内边距。
    """
    if not entries:
        raise SubtitleError("没有字幕条目")
    if width <= 0 or height <= 0:
        raise SubtitleError("画面尺寸无效")

    font_size = max(16, int(round(height * font_size_ratio)))
    margin_v = max(8, int(round(height * margin_v_ratio)))

    border_style = 3 if box else 1
    outline_value = box_padding if box else outline
    back_colour = box_colour if box else "&H80000000"
    style = (
        f"Style: KingClip,{font_name},{font_size},{primary_colour},&H000000FF,"
        f"{outline_colour},{back_colour},{-1 if bold else 0},0,0,0,100,100,0,0,"
        f"{border_style},{outline_value},{shadow},2,40,40,{margin_v},1"
    )

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        style,
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for entry in entries:
        lines.append(
            f"Dialogue: 0,{_ts(entry.start)},{_ts(entry.end)},KingClip,,0,0,0,,"
            f"{_escape(entry.text)}"
        )
    return "\n".join(lines) + "\n"


def event_title_entries(
    label: str, *, start: float = 0.25, duration: float = 2.0, clip_length: float = 0.0
) -> list[SubtitleEntry]:
    """片段开头的事件标题。时长不足时自动截断，避免字幕超出片段结尾。"""
    if not label.strip():
        return []
    end = start + duration
    if clip_length > 0:
        end = min(end, clip_length - 0.05)
    if end <= start:
        return []
    return [SubtitleEntry(start=start, end=end, text=label)]
