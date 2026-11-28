"""V0.1 主流水线：探测 → 抽帧 → ROI → 门控 → OCR → 匹配 → 去重 → 输出。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from kingclip import SCHEMA_VERSION
from kingclip.config import PipelineConfig, RoiProfile, load_roi_profiles
from kingclip.detect.dedupe import Detection, Event, dedupe
from kingclip.detect.keywords import KeywordMatcher
from kingclip.imaging.roi import crop_roi, imwrite_unicode, select_profile
from kingclip.metrics import RunMetrics
from kingclip.ocr.engine import RapidOcrEngine
from kingclip.ocr.gate import has_text
from kingclip.video.probe import VideoMeta, probe
from kingclip.video.sampler import iter_frames

MAX_FRAME_ERRORS = 50


@dataclass
class AnalyzeResult:
    meta: VideoMeta
    roi_profile: RoiProfile
    events: list[Event]
    metrics: RunMetrics
    errors: list[dict] = field(default_factory=list)
    output_dir: Path = Path(".")
    detections: list[Detection] = field(default_factory=list)

    def event_dicts(self) -> list[dict]:
        return [e.as_dict() for e in self.events]


def _prepare_output(output_dir: Path) -> Path:
    shots = output_dir / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    return shots


def _save_shot(
    image,
    shots_dir: Path,
    stem: str,
    frame_index: int,
    event_type: str,
) -> str:
    name = f"{stem}_{frame_index:06d}_{event_type}.jpg"
    path = shots_dir / name
    if not imwrite_unicode(path, image, quality=88):
        raise OSError(f"截图写入失败: {path}")
    return str(path)


def analyze(
    video_path: str | Path,
    config: PipelineConfig | None = None,
    output_dir: str | Path | None = None,
    matcher: KeywordMatcher | None = None,
    roi_profile: RoiProfile | None = None,
) -> AnalyzeResult:
    """分析一段录屏，返回结构化事件与运行指标。不写数据库、不发网络请求。"""
    cfg = config or PipelineConfig()
    entry_start = time.perf_counter()
    video = Path(video_path)
    meta = probe(video)

    profiles = load_roi_profiles(cfg)
    profile = roi_profile or select_profile(
        profiles, meta.aspect_ratio, cfg.roi_profile
    )
    if matcher is None:
        from kingclip.config import load_keywords

        matcher = load_keywords(cfg)

    out_dir = Path(output_dir) if output_dir else Path("out") / video.stem
    shots_dir = _prepare_output(out_dir)

    engine = RapidOcrEngine(cfg.ocr)
    engine.warmup()

    detections: list[Detection] = []
    errors: list[dict] = []
    metrics = RunMetrics(video_duration_sec=meta.duration_sec)
    metrics.started_at = entry_start

    gate_dropped = 0
    frame_errors = 0
    scan_start = time.perf_counter()

    try:
        for frame in iter_frames(
            meta,
            fps=cfg.fps,
            scale_width=cfg.video.scale_width,
            duration=cfg.video.max_duration_sec or None,
            max_frames=cfg.max_frames,
        ):
            metrics.frames_sampled += 1
            roi = crop_roi(frame.image, profile.roi)

            if cfg.gate.enabled:
                passed, _ratio = has_text(roi, cfg.gate.min_text_ratio, cfg.gate.blur_kernel)
                if not passed:
                    gate_dropped += 1
                    continue

            try:
                ocr = engine.recognize(roi)
            except Exception as exc:  # 单帧失败不应中断整段视频
                frame_errors += 1
                if len(errors) < MAX_FRAME_ERRORS:
                    errors.append(
                        {
                            "stage": "ocr",
                            "frame_index": frame.index,
                            "timestamp": round(frame.timestamp, 2),
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    )
                if frame_errors >= MAX_FRAME_ERRORS:
                    errors.append(
                        {"stage": "ocr", "fatal": True, "error": "连续单帧错误过多，已中止"}
                    )
                    break
                continue

            metrics.frames_ocred += 1
            metrics.ocr_ms_total += ocr.elapsed_ms

            kept = [i for i in ocr.items if i.score >= cfg.ocr.min_confidence]
            if not kept:
                continue
            match = matcher.match([i.text for i in kept]) if matcher else None
            if match is None:
                continue

            shot_path = None
            if cfg.save_screenshot:
                source = frame.image if cfg.screenshot_mode == "frame" else roi
                shot_path = _save_shot(source, shots_dir, video.stem, frame.index, match.event_type)

            detections.append(
                Detection(
                    timestamp=frame.timestamp,
                    event_type=match.event_type,
                    label=match.label,
                    tier=match.tier,
                    confidence=round(match.score * max(i.score for i in kept), 4),
                    raw_text=match.matched_text,
                    frame_index=frame.index,
                    screenshot_path=shot_path,
                )
            )
    finally:
        metrics.decode_ms_total = (time.perf_counter() - scan_start) * 1000
        metrics.frames_gated_out = gate_dropped

    events = dedupe(detections, cfg.dedupe)

    # 清理被合并/抑制事件的孤儿截图，避免 output 目录堆积误导人工复核
    if cfg.save_screenshot and shots_dir.exists():
        keep = {e.screenshot_path for e in events if e.screenshot_path}
        for path in shots_dir.glob("*.jpg"):
            if str(path) not in keep:
                path.unlink(missing_ok=True)

    result = AnalyzeResult(
        meta=meta,
        roi_profile=profile,
        events=events,
        metrics=metrics,
        errors=errors,
        output_dir=out_dir,
        detections=detections,
    )

    _write_outputs(result, cfg)
    return result


def _write_outputs(result: AnalyzeResult, cfg: PipelineConfig) -> None:
    result.output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "schema_version": SCHEMA_VERSION,
        "video": result.meta.as_dict(),
        "config": {
            "fps": cfg.fps,
            "roi_profile": result.roi_profile.name,
            "roi": result.roi_profile.roi.model_dump(),
            "gate_enabled": cfg.gate.enabled,
            "gate_min_text_ratio": cfg.gate.min_text_ratio,
            "ocr_limit_side_len": cfg.ocr.limit_side_len,
            "ocr_min_confidence": cfg.ocr.min_confidence,
            "dedupe": cfg.dedupe.model_dump(),
        },
        "roi_profile": {
            "name": result.roi_profile.name,
            "description": result.roi_profile.description,
        },
        "events": result.event_dicts(),
        "metrics": result.metrics.as_dict(),
        "errors": result.errors,
    }
    (result.output_dir / "events.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (result.output_dir / "metrics.json").write_text(
        json.dumps(report["metrics"], ensure_ascii=False, indent=2), encoding="utf-8"
    )
