"""pytest 共享夹具。集成测试用「时间轴已知」的合成视频，避免依赖真实样本。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kingclip.testing.synth import FONT_CANDIDATES, SynthEvent, build_video

TIMELINE = [
    SynthEvent(3.0, 5.5, "二连击破", "double_kill"),
    SynthEvent(6.0, 8.0, "三连决胜", "triple_kill"),   # 与上一段相距 3s，应被级联合并
    SynthEvent(12.0, 14.0, "团灭", "team_wipe"),
    SynthEvent(17.0, 18.5, "一血", "first_blood"),
]


def has_chinese_font() -> bool:
    return any(Path(p).exists() for p in FONT_CANDIDATES)


requires_font = pytest.mark.skipif(not has_chinese_font(), reason="缺少中文字体，跳过渲染相关测试")


@pytest.fixture(scope="session")
def synth_video(tmp_path_factory) -> tuple[Path, dict]:
    """生成 20 秒 720p 合成录屏，返回 (视频路径, 真值)。"""
    if not has_chinese_font():
        pytest.skip("缺少中文字体，无法生成合成样本")
    out_dir = tmp_path_factory.mktemp("synth")
    video = out_dir / "synth_20s.mp4"
    truth = build_video(video, width=1280, height=720, fps=30, duration=20.0, timeline=TIMELINE)
    assert video.exists() and video.stat().st_size > 10_000
    return video, json.loads(json.dumps(truth))
