"""BGM 处理单元测试：只覆盖 ffmpeg 之前的参数校验，不真正跑转码。"""

from __future__ import annotations

import pytest
from web.bgm import BgmError, extract_audio, mix_bgm


def test_extract_missing_file_raises(tmp_path):
    with pytest.raises(BgmError, match="不存在"):
        extract_audio(tmp_path / "nope.mp4", tmp_path / "out.m4a")


def test_extract_unsupported_extension_raises(tmp_path):
    weird = tmp_path / "a.txt"
    weird.write_bytes(b"x")
    with pytest.raises(BgmError, match="不支持的音频格式"):
        extract_audio(weird, tmp_path / "out.m4a")


def test_mix_missing_video_raises(tmp_path):
    bgm = tmp_path / "b.m4a"
    bgm.write_bytes(b"x")
    with pytest.raises(BgmError, match="视频不存在"):
        mix_bgm(tmp_path / "nope.mp4", bgm, tmp_path / "out.mp4")


def test_mix_missing_bgm_raises(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    with pytest.raises(BgmError, match="BGM 文件不存在"):
        mix_bgm(video, tmp_path / "nope.m4a", tmp_path / "out.mp4")


@pytest.mark.parametrize("volume", [-0.1, 2.5, 99])
def test_mix_rejects_out_of_range_volume(tmp_path, volume):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    bgm = tmp_path / "b.m4a"
    bgm.write_bytes(b"x")
    with pytest.raises(BgmError, match="超出范围"):
        mix_bgm(video, bgm, tmp_path / "o.mp4", bgm_volume=volume)
