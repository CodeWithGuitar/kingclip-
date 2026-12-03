"""配置模型与加载。所有可调参数走 YAML，不写死在代码里。"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "configs" / "default.yaml"


class RoiRect(BaseModel):
    """归一化 ROI 矩形（0~1），与分辨率解耦。"""

    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(gt=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _inside_frame(self) -> RoiRect:
        if self.x + self.w > 1.0001 or self.y + self.h > 1.0001:
            raise ValueError("ROI 超出画面范围")
        return self

    def to_pixels(self, width: int, height: int) -> tuple[int, int, int, int]:
        """返回 (x1, y1, x2, y2)，已裁剪到画面内。"""
        x1 = max(0, min(width - 1, int(round(self.x * width))))
        y1 = max(0, min(height - 1, int(round(self.y * height))))
        x2 = max(x1 + 1, min(width, int(round((self.x + self.w) * width))))
        y2 = max(y1 + 1, min(height, int(round((self.y + self.h) * height))))
        return x1, y1, x2, y2


class RoiProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    aspect: list[float] = Field(default_factory=lambda: [16.0, 9.0])
    aspect_tolerance: float = 0.08
    roi: RoiRect

    @property
    def aspect_ratio(self) -> float:
        return self.aspect[0] / self.aspect[1]


class RoiProfileFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    profiles: list[RoiProfile]


class KeywordSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    tier: int = 0
    aliases: list[str]


class KeywordsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    fuzzy_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    min_fuzzy_len: int = Field(default=4, ge=1)
    always_exact: list[str] = Field(default_factory=list)
    anchors: list[str] = Field(default_factory=list)
    events: dict[str, KeywordSpec]

    @model_validator(mode="after")
    def _non_empty(self) -> KeywordsConfig:
        if not self.events:
            raise ValueError("keywords.yaml 中 events 不能为空")
        return self


class VideoConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scale_width: int = Field(default=0, ge=0)
    max_duration_sec: float = Field(default=0.0, ge=0.0)


class OcrConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit_side_len: int = Field(default=320, ge=32)
    limit_type: str = "max"
    use_cls: bool = False
    # 关闭检测层，整块当成一行文字识别。比分这种"已知是一行"的小 ROI
    # 用它可以省掉检测开销（实测 67ms → 20ms 量级）。
    use_det: bool = True
    intra_op_num_threads: int = Field(default=0, ge=0)
    min_confidence: float = Field(default=0.45, ge=0.0, le=1.0)


class GateConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 默认关闭：真实游戏 ROI 背景是活的游戏画面，局部对比度很高，
    # 该门控几乎会放行全部帧，起不到过滤作用。开启前必须用真实样本校准阈值。
    enabled: bool = False
    min_text_ratio: float = Field(default=0.002, ge=0.0, le=1.0)
    blur_kernel: int = Field(default=5, ge=3)


class DedupeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merge_window_sec: float = Field(default=2.5, gt=0.0)
    cascade_window_sec: float = Field(default=8.0, gt=0.0)
    suppress_lower_tiers: bool = True


class SubtitleConfig(BaseModel):
    """片段字幕。字体必须可商用，默认给出 Windows 常见字体仅为本地预览，
    正式出片前应换成思源黑体等 OFL 字体，详见 docs/LICENSES.md。"""

    model_config = ConfigDict(extra="forbid")

    # 默认关闭：用户看的是操作本身，屏幕上盖一行"二连击破"只会挡住画面。
    # 识别在后台跑就够了，不需要向观众展示。
    enabled: bool = False
    font_name: str = "Microsoft YaHei"
    font_size_ratio: float = Field(default=0.05, gt=0.0, le=0.2)
    outline: float = Field(default=2.5, ge=0.0)
    margin_v_ratio: float = Field(default=0.18, ge=0.0, le=0.5)
    start: float = Field(default=0.25, ge=0.0)
    duration: float = Field(default=2.0, gt=0.0)


class ClipConfig(BaseModel):
    """片段裁剪参数；播报锚点单独向前补偿其显示滞后。"""

    model_config = ConfigDict(extra="forbid")

    default_pre: float = Field(default=3.0, ge=0.0)
    default_post: float = Field(default=3.0, ge=0.0)
    per_event_pre: dict[str, float] = Field(default_factory=dict)
    per_event_post: dict[str, float] = Field(default_factory=dict)
    merge_overlap: bool = True
    merge_gap_sec: float = Field(default=2.0, ge=0.0)
    broadcast_lag_sec: float = Field(default=1.5, ge=0.0, le=5.0)
    max_total_sec: float = Field(default=0.0, ge=0.0)
    min_segment_sec: float = Field(default=1.0, gt=0.0)
    crf: int = Field(default=23, ge=0, le=51)
    preset: str = "veryfast"
    audio_bitrate: str = "128k"
    # 码率上限。1080p60 游戏画面难压，只靠 CRF 会到 15~20Mbps，
    # 5 分钟集锦就 700MB+，没法分享。留空表示不限制。
    max_bitrate: str = "8M"
    subtitle: SubtitleConfig = Field(default_factory=SubtitleConfig)

    def pre_for(self, event_type: str) -> float:
        return self.per_event_pre.get(event_type, self.default_pre)

    def post_for(self, event_type: str) -> float:
        return self.per_event_post.get(event_type, self.default_post)


class PipelineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fps: float = Field(default=2.0, gt=0.0, le=30.0)
    max_frames: int = Field(default=0, ge=0)
    save_screenshot: bool = True
    screenshot_mode: str = "roi"
    video: VideoConfig = Field(default_factory=VideoConfig)
    ocr: OcrConfig = Field(default_factory=OcrConfig)
    gate: GateConfig = Field(default_factory=GateConfig)
    dedupe: DedupeConfig = Field(default_factory=DedupeConfig)
    clip: ClipConfig = Field(default_factory=ClipConfig)
    keywords_file: str = "configs/keywords.yaml"
    roi_profile: str = "default_16x9"
    roi_file: str = "configs/roi/profiles.yaml"

    @model_validator(mode="after")
    def _check_mode(self) -> PipelineConfig:
        if self.screenshot_mode not in ("roi", "frame"):
            raise ValueError("screenshot_mode 只能是 roi 或 frame")
        return self


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"配置文件不存在: {path}")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"配置文件格式错误（应为映射）: {path}")
    return data


def resolve_path(value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else PROJECT_ROOT / p


def load_pipeline_config(path: str | Path | None = None) -> PipelineConfig:
    cfg_path = Path(path) if path else DEFAULT_CONFIG
    return PipelineConfig(**_read_yaml(cfg_path))


def load_keywords_config(
    config: PipelineConfig | None = None, path: str | Path | None = None
) -> KeywordsConfig:
    """加载关键词表本身（评估模块需要 tier / 事件类型，不只是匹配器）。"""
    target = Path(path) if path else resolve_path((config or load_pipeline_config()).keywords_file)
    return KeywordsConfig(**_read_yaml(target))


def load_keywords(config: PipelineConfig | None = None, path: str | Path | None = None):
    from kingclip.detect.keywords import KeywordMatcher

    return KeywordMatcher(load_keywords_config(config, path))


def load_roi_profiles(config: PipelineConfig | None = None) -> list[RoiProfile]:
    cfg = config or load_pipeline_config()
    data = _read_yaml(resolve_path(cfg.roi_file))
    return RoiProfileFile(**data).profiles
