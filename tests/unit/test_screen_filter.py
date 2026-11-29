"""复活界面过滤单元测试：纯逻辑，不读视频。"""

from __future__ import annotations

import numpy as np

from kingclip.screen_filter import (
    DEFAULT_MAX_COLORS,
    DEFAULT_MAX_GRAY,
    DEFAULT_MIN_COLORS,
    is_death_screen,
    looks_like_death,
    screen_features,
)


def test_screen_features_empty_image():
    assert screen_features(np.zeros((0, 0, 3), dtype=np.uint8)) == (0.0, 0)


def test_screen_features_flat_image():
    img = np.full((64, 64, 3), 42, dtype=np.uint8)
    gray, colors = screen_features(img)
    assert gray == 42.0
    assert colors == 1


def test_typical_death_screen():
    # 实测真实复活界面：灰度 41、量化颜色约 1600
    assert looks_like_death(41.7, 1528)
    assert looks_like_death(41.0, 1702)


def test_normal_game_screen():
    # 实测正常游戏：灰度 67、量化颜色 3300
    assert not looks_like_death(68.7, 3302)
    assert not looks_like_death(67.2, 3369)


def test_dark_game_screen_not_filtered():
    # 暗色地图：亮度低但颜色数多，不能误判
    assert not looks_like_death(45.0, 3000)


def test_synthetic_flat_background_not_filtered():
    # 合成素材纯色块：颜色数极少（<300），也不能误判
    assert not looks_like_death(38.6, 12)


def test_bright_low_color_screen_not_filtered():
    assert not looks_like_death(80.0, 1500)


def test_thresholds_are_customizable():
    assert not looks_like_death(60.0, 1500)
    assert looks_like_death(60.0, 1500, max_gray=70)
    assert not looks_like_death(60.0, 1500, min_colors=2000)


def test_is_death_screen_uses_features():
    img = np.full((64, 64, 3), 42, dtype=np.uint8)
    # 灰度 42 但颜色数只有 1（低于下限）→ 不是死亡界面
    assert not is_death_screen(img)


def test_default_thresholds_order():
    assert DEFAULT_MIN_COLORS < DEFAULT_MAX_COLORS
    assert 0 < DEFAULT_MAX_GRAY < 255
