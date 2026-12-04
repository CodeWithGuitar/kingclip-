"""音频处理：抽取音轨、与原声混合。

设计原则：**不内置任何音乐素材**。默认 BGM 就是版权雷，
所以只接受两条用户自备路径——上传音频文件，或从参考视频抽出音轨。

放在 core 层是因为 CLI 与 Web 都要用：restyle 要把参考原声铺到成片上。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from kingclip.video.probe import probe

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".m4v", ".webm"}


class BgmError(RuntimeError):
    """BGM 处理失败。"""


def _run(cmd: list[str], what: str) -> None:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
        )
    except FileNotFoundError as exc:
        raise BgmError(f"未找到 ffmpeg（{what}）") from exc
    except subprocess.TimeoutExpired as exc:
        raise BgmError(f"{what} 超时") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-3:]
        raise BgmError(f"{what} 失败: " + "; ".join(tail or ["未知错误"]))


def extract_audio(source: Path, out_path: Path) -> Path:
    """从参考视频（或音频文件）中抽出音轨，统一为 44.1kHz 立体声 AAC。"""
    if not source.exists():
        raise BgmError(f"参考文件不存在: {source.name}")
    suffix = source.suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
        try:
            meta = probe(source)
        except Exception as exc:
            raise BgmError(f"参考视频无法解析: {exc}") from exc
        if not meta.has_audio:
            raise BgmError("参考视频里没有音轨，换一个文件试试")
    elif suffix not in AUDIO_EXTENSIONS:
        raise BgmError(f"不支持的音频格式: {suffix}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-i", str(source.resolve()),
            "-vn", "-ac", "2", "-ar", "44100", "-c:a", "aac", "-b:a", "192k",
            str(out_path.resolve()),
        ],
        "提取音轨",
    )
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise BgmError("提取音轨后文件为空")
    return out_path


def mix_bgm(
    video: Path,
    bgm: Path,
    out_path: Path,
    *,
    game_volume: float = 0.35,
    bgm_volume: float = 0.60,
    has_game_audio: bool = True,
) -> Path:
    """把 BGM 循环铺满视频时长，与游戏原声混合。

    游戏原声默认压到 0.35：既保留技能的打击感，又不盖住 BGM。
    """
    for name, value in (("game_volume", game_volume), ("bgm_volume", bgm_volume)):
        if not 0.0 <= value <= 2.0:
            raise BgmError(f"{name} 超出范围（0~2）: {value}")
    if not video.exists():
        raise BgmError("待混音的视频不存在")
    if not bgm.exists():
        raise BgmError("BGM 文件不存在")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if has_game_audio:
        filter_complex = (
            f"[0:a]volume={game_volume:.2f}[game];"
            f"[1:a]aresample=44100,volume={bgm_volume:.2f}[bg];"
            "[game][bg]amix=inputs=2:duration=first:normalize=0[a]"
        )
        maps = ["-map", "0:v:0", "-map", "[a]"]
    else:
        filter_complex = f"[1:a]aresample=44100,volume={bgm_volume:.2f}[a]"
        maps = ["-map", "0:v:0", "-map", "[a]"]

    _run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-i", str(video.resolve()),
            "-stream_loop", "-1", "-i", str(bgm.resolve()),
            "-filter_complex", filter_complex,
            *maps,
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(out_path.resolve()),
        ],
        "混音",
    )
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise BgmError("混音后文件为空")
    return out_path
