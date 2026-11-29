"""任务编排：上传落盘 → 识别 → 裁剪 → 拼接 → 混音 → 产出。

单 worker 串行执行。原因很实际：OCR 是 CPU 密集的，同时跑两个任务只会互相拖慢，
在二手轻薄本上还会把内存打满。demo 阶段排队比并发体验更好。
"""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from kingclip.clip import ClipError, concat_segments, render
from kingclip.config import load_pipeline_config
from kingclip.conform import VideoSpec, needs_conform, pick_target
from kingclip.pipeline import analyze
from web.bgm import BgmError, mix_bgm

MAX_VIDEOS = 8
MAX_TOTAL_DURATION = 30 * 60  # 30 分钟，防止一个任务把机器占死

STAGES = {
    "queued": "排队中",
    "analyzing": "识别精彩瞬间",
    "clipping": "裁剪片段",
    "concatenating": "拼接成片",
    "mixing": "处理背景音乐",
    "done": "完成",
    "failed": "失败",
}


class JobError(RuntimeError):
    """任务执行失败。"""


@dataclass
class JobClip:
    video: str
    event_type: str
    label: str
    timestamp: float
    confidence: float


@dataclass
class Job:
    id: str
    status: str = "queued"
    stage: str = "queued"
    progress: float = 0.0
    message: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    videos: list[str] = field(default_factory=list)
    clips: list[JobClip] = field(default_factory=list)
    output_path: Path | None = None
    duration_sec: float = 0.0
    bgm_source: str = ""
    work_dir: Path | None = None

    def snapshot(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "stage": self.stage,
            "stage_label": STAGES.get(self.stage, self.stage),
            "progress": round(self.progress, 1),
            "message": self.message,
            "error": self.error,
            "videos": self.videos,
            "clip_count": len(self.clips),
            "clips": [
                {
                    "video": c.video,
                    "event_type": c.event_type,
                    "label": c.label,
                    "timestamp": round(c.timestamp, 2),
                    "confidence": round(c.confidence, 3),
                }
                for c in self.clips
            ],
            "duration_sec": round(self.duration_sec, 2),
            "has_output": self.output_path is not None,
            "bgm_source": self.bgm_source,
        }


class JobManager:
    def __init__(self, work_root: Path, config_path: str | None = None) -> None:
        self.work_root = Path(work_root)
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.config_path = config_path
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kingclip-job")

    # ---------- 对外接口 ----------
    def submit(self, video_paths: list[Path], bgm_path: Path | None = None,
               bgm_source: str = "") -> Job:
        if not video_paths:
            raise JobError("没有收到视频文件")
        if len(video_paths) > MAX_VIDEOS:
            raise JobError(f"一次最多处理 {MAX_VIDEOS} 段视频")

        job_id = uuid.uuid4().hex[:12]
        work_dir = self.work_root / job_id
        work_dir.mkdir(parents=True, exist_ok=True)
        job = Job(
            id=job_id,
            videos=[p.name for p in video_paths],
            work_dir=work_dir,
            bgm_source=bgm_source,
        )
        with self._lock:
            self._jobs[job_id] = job
        self._pool.submit(self._run, job, video_paths, bgm_path)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    # ---------- 执行 ----------
    def _update(self, job: Job, **kwargs) -> None:
        with self._lock:
            for key, value in kwargs.items():
                setattr(job, key, value)
            job.updated_at = time.time()

    def _run(self, job: Job, video_paths: list[Path], bgm_path: Path | None) -> None:
        try:
            self._execute(job, video_paths, bgm_path)
            self._update(job, status="done", stage="done", progress=100.0, message="")
        except (JobError, ClipError, BgmError) as exc:
            self._fail(job, str(exc))
        except Exception as exc:  # 兜底：任何未预期异常都要落到任务状态上，而不是静默
            detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            self._fail(job, f"未预期错误: {detail}")

    def _fail(self, job: Job, message: str) -> None:
        self._update(job, status="failed", stage="failed", error=message,
                     message="任务失败", progress=100.0)

    def _execute(self, job: Job, video_paths: list[Path], bgm_path: Path | None) -> None:
        cfg = load_pipeline_config(self.config_path)
        work_dir = job.work_dir
        assert work_dir is not None

        # 1) 识别
        self._update(job, status="running", stage="analyzing", progress=3.0,
                     message=f"共 {len(video_paths)} 段视频")
        events_by_video = []
        total_duration = 0.0
        for idx, path in enumerate(video_paths):
            self._update(
                job,
                progress=3.0 + 45.0 * idx / len(video_paths),
                message=f"识别第 {idx + 1}/{len(video_paths)} 段：{path.name}",
            )
            result = analyze(path, cfg, output_dir=work_dir / "analyze" / path.stem)
            total_duration += result.meta.duration_sec
            if total_duration > MAX_TOTAL_DURATION:
                raise JobError(f"总时长超过 {MAX_TOTAL_DURATION // 60} 分钟，请分段处理")
            events_by_video.append((path, result))

        all_events = [e for _p, r in events_by_video for e in r.events]
        if not all_events:
            raise JobError("没有识别到精彩瞬间。可能这段录屏里没有击杀播报，或 ROI 需要重新校准")

        job_clips = [
            JobClip(
                video=path.name,
                event_type=event.event_type,
                label=event.label,
                timestamp=event.timestamp,
                confidence=event.confidence,
            )
            for path, result in events_by_video
            for event in result.events
        ]
        self._update(job, clips=job_clips)

        # 2) 裁剪。素材规格不一致时统一到代表规格（缩放+补边，不裁内容）
        specs = [
            VideoSpec(width, height, result.meta.fps)
            for _path, result in events_by_video
            for width, height in [result.meta.display_size]
        ]
        target = pick_target(specs) if needs_conform(specs) else None
        if target is not None:
            detail = "、".join(f"{w}×{h}" for w, h in sorted({(s.width, s.height) for s in specs}))
            self._update(
                job,
                message=f"统一规格：{detail} → {target.width}×{target.height}",
            )

        self._update(job, stage="clipping", progress=50.0, message="裁剪精彩片段")
        segments = []
        for idx, (path, result) in enumerate(events_by_video):
            if not result.events:
                continue
            self._update(
                job,
                progress=50.0 + 25.0 * idx / len(events_by_video),
                message=f"裁剪第 {idx + 1} 段：{path.name}",
            )
            rendered = render(
                path, result.events, cfg.clip,
                work_dir / "clips" / path.stem, concat=False, target=target,
            )
            segments.extend(s.path for s in rendered.segments)
        if not segments:
            raise JobError("没有生成任何片段")

        # 3) 拼接
        self._update(job, stage="concatenating", progress=78.0, message="拼接成片")
        if len(segments) == 1:
            final_video = segments[0]
        else:
            final_video = concat_segments(segments, work_dir / "highlights.mp4")

        # 4) 混音（可选）
        output = final_video
        if bgm_path is not None:
            self._update(job, stage="mixing", progress=88.0, message="混合背景音乐")
            output = mix_bgm(
                final_video, bgm_path, work_dir / "final.mp4",
                has_game_audio=True,
            )

        from kingclip.video.probe import probe

        meta = probe(output)
        self._update(job, output_path=output, duration_sec=meta.duration_sec)
