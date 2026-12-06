"""视频探测单元测试（需要 ffprobe，使用合成视频）。"""

from __future__ import annotations

import pytest

from kingclip.video.probe import ProbeError, ensure_ffmpeg, probe
from kingclip.video.sampler import iter_frames


def test_ffmpeg_available():
    ensure_ffmpeg()


def test_probe_reads_metadata(synth_video):
    video, _truth = synth_video
    meta = probe(video)
    assert meta.width == 1280
    assert meta.height == 720
    assert meta.codec == "h264"
    assert meta.fps == pytest.approx(30.0, abs=0.01)
    assert meta.duration_sec == pytest.approx(20.0, abs=0.3)
    assert meta.has_audio is True
    assert meta.rotation == 0
    assert meta.display_size == (1280, 720)


def test_probe_reads_metadata_from_unicode_windows_path(synth_video, tmp_path):
    video, _truth = synth_video
    localized = tmp_path / "KingClip测试" / "用户录屏.mp4"
    localized.parent.mkdir()
    localized.write_bytes(video.read_bytes())

    meta = probe(localized)
    assert meta.codec == "h264"
    assert meta.has_audio is True


def test_probe_missing_file(tmp_path):
    with pytest.raises(ProbeError):
        probe(tmp_path / "nope.mp4")


def test_probe_empty_file(tmp_path):
    bad = tmp_path / "empty.mp4"
    bad.write_bytes(b"")
    with pytest.raises(ProbeError):
        probe(bad)


def test_probe_non_video_file(tmp_path):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video at all" * 100)
    with pytest.raises(ProbeError):
        probe(junk)


def test_iter_frames_can_crop_inside_ffmpeg_before_python_pipe(synth_video):
    video, _truth = synth_video
    meta = probe(video)
    frame = next(iter_frames(
        meta, fps=1.0, max_frames=1, crop_rect=(965, 85, 25, 28)
    ))
    assert frame.image.shape == (28, 25, 3)
