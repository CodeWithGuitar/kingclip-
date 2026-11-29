"""向后兼容转发：音频处理已迁到 kingclip.audio（CLI 与 Web 共用）。"""

from kingclip.audio import (  # noqa: F401
    AUDIO_EXTENSIONS,
    VIDEO_EXTENSIONS,
    BgmError,
    extract_audio,
    mix_bgm,
)

__all__ = [
    "AUDIO_EXTENSIONS",
    "VIDEO_EXTENSIONS",
    "BgmError",
    "extract_audio",
    "mix_bgm",
]
