"""ROI 坐标换算与配置选择单元测试。"""

from __future__ import annotations

import numpy as np
import pytest
from pydantic import ValidationError

from kingclip.config import RoiRect, load_pipeline_config, load_roi_profiles
from kingclip.imaging.roi import ProfileNotFound, crop_roi, select_profile


def test_to_pixels_16x9():
    rect = RoiRect(x=0.28, y=0.09, w=0.44, h=0.18)
    assert rect.to_pixels(1280, 720) == (358, 65, 922, 194)


def test_to_pixels_scales_with_resolution():
    rect = RoiRect(x=0.28, y=0.09, w=0.44, h=0.18)
    x1, y1, x2, y2 = rect.to_pixels(2560, 1440)
    assert (x1, y1, x2, y2) == (717, 130, 1843, 389)


def test_to_pixels_clamped_to_frame():
    rect = RoiRect(x=0.0, y=0.0, w=1.0, h=1.0)
    assert rect.to_pixels(640, 360) == (0, 0, 640, 360)


def test_roi_out_of_bounds_rejected():
    with pytest.raises(ValidationError):
        RoiRect(x=0.9, y=0.1, w=0.3, h=0.2)


def test_negative_values_rejected():
    with pytest.raises(ValidationError):
        RoiRect(x=-0.1, y=0.1, w=0.2, h=0.2)


def test_crop_returns_expected_shape():
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    roi = crop_roi(frame, RoiRect(x=0.28, y=0.09, w=0.44, h=0.18))
    assert roi.shape == (129, 564, 3)


@pytest.fixture(scope="module")
def profiles():
    return load_roi_profiles(load_pipeline_config())


def test_select_by_name(profiles):
    assert select_profile(profiles, 16 / 9, "phone_20x9").name == "phone_20x9"


def test_select_unknown_name_raises(profiles):
    with pytest.raises(ProfileNotFound):
        select_profile(profiles, 16 / 9, "not_exist")


def test_select_by_aspect(profiles):
    assert select_profile(profiles, 16 / 9).name == "default_16x9"


def test_fallback_when_no_aspect_matches(profiles):
    # 极端画幅（正方形）没有匹配项，应回退到第一个而不是抛错
    assert select_profile(profiles, 1.0).name == profiles[0].name
