"""锚点分流测试：证明 kills 与 broadcast 真的走了不同识别路径。

这是 P0 缺陷的回归测试：修复前 `one_click_refine()` 的 anchor 参数
从未被使用，两种选择都会走播报识别，等于用户的选择被静默忽略。

测试手法：用 monkeypatch 替换两条识别入口，各自抛业务异常并记录被调用情况，
再断言「只有该走的那条被调用」。fake 必须抛业务异常类型，
否则业务层的 except 捕获不到，测试会以假阳性通过。
"""

from __future__ import annotations

import shutil
import subprocess

import pytest

from kingclip.oneclick import OneClickError, _find_spans, one_click_refine

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="需要 ffmpeg")


@pytest.fixture()
def plain_video(tmp_path):
    """一段没有任何游戏 HUD 的视频。"""
    path = tmp_path / "plain.mp4"
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10:duration=3",
            "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
        timeout=120,
    )
    return path


@pytest.fixture()
def cfg():
    from kingclip.config import load_pipeline_config

    return load_pipeline_config()


def _patch_kills(monkeypatch, calls):
    """让 kills 路径被记录并抛业务异常。"""
    from kingclip.kill_counter import KillCounterError

    def fake_scan(meta, **kwargs):
        calls.append("scan_kill_counter")
        raise KillCounterError("测试：个人击杀计数读取率 0%")

    monkeypatch.setattr("kingclip.kill_counter.scan_kill_counter", fake_scan)


def _patch_broadcast(monkeypatch, calls):
    """让 broadcast 路径被记录并抛异常。

    pipeline 没有专门的异常类，业务层用 except Exception 兜底，
    所以这里抛 OSError 即可被捕获成 OneClickError。
    """
    def fake_analyze(*args, **kwargs):
        calls.append("analyze")
        raise OSError("测试：播报识别失败")

    # oneclick 是模块顶层 import analyze，必须打在 oneclick 模块上
    monkeypatch.setattr("kingclip.oneclick.analyze", fake_analyze)


def test_kills_anchor_calls_kill_counter(plain_video, tmp_path, monkeypatch, cfg):
    """anchor=kills 必须调用 scan_kill_counter，且不能碰 analyze。"""
    calls: list[str] = []
    _patch_kills(monkeypatch, calls)
    _patch_broadcast(monkeypatch, calls)

    with pytest.raises(OneClickError):
        _find_spans(plain_video, "kills", cfg, tmp_path, kill_pre=3.0, kill_post=3.0)

    assert calls == ["scan_kill_counter"], f"实际调用：{calls}"


def test_broadcast_anchor_calls_analyze(plain_video, tmp_path, monkeypatch, cfg):
    """anchor=broadcast 必须调用 analyze，且不能碰 scan_kill_counter。"""
    calls: list[str] = []
    _patch_kills(monkeypatch, calls)
    _patch_broadcast(monkeypatch, calls)

    with pytest.raises(OneClickError):
        _find_spans(plain_video, "broadcast", cfg, tmp_path, kill_pre=3.0, kill_post=3.0)

    assert calls == ["analyze"], f"实际调用：{calls}"


def test_unknown_anchor_rejected(plain_video, tmp_path, cfg):
    with pytest.raises(OneClickError, match="未知的识别方式"):
        _find_spans(plain_video, "score", cfg, tmp_path, kill_pre=3.0, kill_post=3.0)


def test_anchor_is_not_silently_switched(plain_video, tmp_path, monkeypatch, cfg):
    """用户选 kills 时绝不能静默回退到 broadcast。

    这是修复前最危险的失败模式：kills 识别不到，程序悄悄改用播报，
    生成一条「看似成功但内容不对」的成片。
    这里让 kills 抛错、broadcast 可用，验证实现不会回退。
    """
    calls: list[str] = []
    _patch_kills(monkeypatch, calls)

    def fake_analyze(*args, **kwargs):
        calls.append("analyze")
        raise AssertionError("kills 模式错误地回退到了 broadcast")

    # oneclick 是模块顶层 import analyze，必须打在 oneclick 模块上
    monkeypatch.setattr("kingclip.oneclick.analyze", fake_analyze)

    with pytest.raises(OneClickError):
        _find_spans(plain_video, "kills", cfg, tmp_path, kill_pre=3.0, kill_post=3.0)

    assert calls == ["scan_kill_counter"], f"实际调用：{calls}"


def test_kills_no_moment_gives_readable_reason(plain_video, tmp_path, monkeypatch, cfg):
    """计数可读但没有增长时，必须说清原因而不是返回空成片。"""
    from kingclip.kill_counter import KillCounterScan, KillRect

    def fake_scan(meta, **kwargs):
        # 计数全程可读（reads=frames）但没有任何增长
        return KillCounterScan(
            rect=KillRect(0.75, 0.12, 0.02, 0.04),
            moments=[],
            frames=100,
            reads=100,
        )

    monkeypatch.setattr("kingclip.kill_counter.scan_kill_counter", fake_scan)

    with pytest.raises(OneClickError) as exc:
        _find_spans(plain_video, "kills", cfg, tmp_path, kill_pre=3.0, kill_post=3.0)
    message = str(exc.value)
    assert "个人击杀计数" in message
    assert "观战" in message or "播报" in message  # 必须给出下一步建议


def test_broadcast_no_event_gives_readable_reason(plain_video, tmp_path, monkeypatch, cfg):
    """播报一个事件都没有时必须明确报错。"""
    from kingclip.video.probe import probe

    class FakeResult:
        events: list = []
        meta = probe(plain_video)

    def fake_analyze(*args, **kwargs):
        return FakeResult()

    # oneclick 是模块顶层 import analyze，必须打在 oneclick 模块上
    monkeypatch.setattr("kingclip.oneclick.analyze", fake_analyze)

    with pytest.raises(OneClickError) as exc:
        _find_spans(plain_video, "broadcast", cfg, tmp_path, kill_pre=3.0, kill_post=3.0)
    assert "播报" in str(exc.value)


def test_one_click_passes_anchor_through(plain_video, tmp_path, monkeypatch):
    """端到端：anchor 必须真的传到识别层。"""
    calls: list[str] = []
    _patch_kills(monkeypatch, calls)

    reference = tmp_path / "ref.mp4"
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10:duration=2",
            "-pix_fmt", "yuv420p", str(reference),
        ],
        check=True,
        timeout=120,
    )

    with pytest.raises(OneClickError):
        one_click_refine([plain_video], reference, tmp_path / "out", anchor="kills")

    assert calls == ["scan_kill_counter"], f"实际调用：{calls}"


def test_kills_slices_preserve_exact_event_windows():
    """击杀锚点不能再被参考视频镜头长度切碎或重新排序。"""
    from pathlib import Path

    from kingclip.oneclick import _slices_for_anchor
    from kingclip.restyle import SourceSpan

    spans = [
        SourceSpan(Path("a.mp4"), 17.0, 23.0),
        SourceSpan(Path("a.mp4"), 20.0, 26.0),
        SourceSpan(Path("b.mp4"), 5.0, 11.0),
    ]
    slices = _slices_for_anchor(spans, "kills", [1.0, 2.0, 3.0])

    assert [(item.video.name, item.start, item.end) for item in slices] == [
        ("a.mp4", 17.0, 23.0),
        ("a.mp4", 20.0, 26.0),
        ("b.mp4", 5.0, 11.0),
    ]


def test_broadcast_slices_can_still_follow_reference_durations():
    from pathlib import Path

    from kingclip.oneclick import _slices_for_anchor
    from kingclip.restyle import SourceSpan

    spans = [SourceSpan(Path("a.mp4"), 0.0, 12.0)]
    slices = _slices_for_anchor(spans, "broadcast", [2.0, 3.0])

    assert [item.duration for item in slices] == [2.0, 3.0]


def test_mix_background_audio_loops_music_to_full_video_duration(monkeypatch, tmp_path):
    from pathlib import Path
    from types import SimpleNamespace

    from kingclip import oneclick

    video = tmp_path / "video.mp4"
    music = tmp_path / "music.mp3"
    output = tmp_path / "mixed.mp4"
    video.write_bytes(b"video")
    music.write_bytes(b"audio")
    monkeypatch.setattr(
        oneclick, "_has_audio_stream", lambda path: Path(path) in (video, music)
    )

    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        Path(command[-1]).write_bytes(b"mixed")
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(oneclick.subprocess, "run", fake_run)
    assert oneclick.mix_background_audio(video, music, output, 12.5) is True
    command = captured["command"]
    assert command[command.index("-stream_loop") + 1] == "-1"
    assert command[command.index("-t") + 1] == "12.500"
    graph = command[command.index("-filter_complex") + 1]
    assert "[0:a:0]" in graph and "[1:a:0]" in graph
    assert "amix=" in graph



def test_build_spans_include_multi_kill_uncertainty_interval():
    from pathlib import Path

    from kingclip.detect.dedupe import Event
    from kingclip.restyle import build_spans

    event = Event(
        timestamp=10.0, event_type="kill", label="个人击杀计数变化 +2",
        tier=1, confidence=0.95, raw_text="K5 (+2)", frame_index=300,
        end_timestamp=10.25, needs_review=True, anchor_source="kills",
        change_count=2, uncertain_start=9.75, uncertain_end=10.0,
    )
    spans = build_spans(Path("game.mp4"), 30.0, [event], pre=3.0, post=3.0, merge_overlaps=False)
    assert len(spans) == 1
    assert (spans[0].start, spans[0].end) == (6.75, 13.0)
