"""文字门控单元测试。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from kingclip.ocr.gate import has_text, text_ratio
from kingclip.testing.synth import FONT_CANDIDATES, _load_font

pytestmark = pytest.mark.skipif(
    not any(Path(p).exists() for p in FONT_CANDIDATES),
    reason="缺少中文字体",
)


def _blank(width: int = 560, height: int = 130) -> np.ndarray:
    arr = np.full((height, width, 3), 30, dtype=np.uint8)
    return arr


def _with_text(text: str = "二连击破") -> np.ndarray:
    img = Image.new("RGB", (560, 130), (28, 32, 40))
    draw = ImageDraw.Draw(img)
    font = _load_font(60)
    draw.text((280, 65), text, font=font, fill=(255, 214, 92), anchor="mm",
              stroke_width=3, stroke_fill=(10, 5, 0))
    return np.asarray(img).copy()


def test_blank_has_no_text():
    ratio = text_ratio(_blank())
    assert ratio < 0.001
    assert has_text(_blank(), 0.002) == (False, ratio)


def test_text_region_detected():
    ok, ratio = has_text(_with_text(), 0.002)
    assert ok is True
    assert ratio > 0.002


def test_text_ratio_higher_than_blank():
    assert text_ratio(_with_text()) > text_ratio(_blank()) * 10


def test_empty_array_is_safe():
    assert text_ratio(np.zeros((0, 0, 3), dtype=np.uint8)) == 0.0
