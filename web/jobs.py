"""任务编排：上传落盘 → 识别 → 裁剪 → 拼接 → 混音 → 产出。

单 worker 串行执行。原因很实际：OCR 是 CPU 密集的，同时跑两个任务只会互相拖慢，
在二手轻薄本上还会把内存打满。demo 阶段排队比并发体验更好。
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from kingclip.clip import (
    ClipError,
    ClipPlan,
    concat_segments,
    cut_segment,
    plan_clips,
)
from kingclip.config import load_pipeline_config
from kingclip.conform import VideoSpec, needs_conform, pick_target
from kingclip.pipeline import analyze
from web.bgm import BgmError, mix_bgm

if TYPE_CHECKING:
    from web.db import Database

# 与 retention.RETENTION_DAYS 保持一致：成片保留 7 天。
RETENTION_DAYS = 7

MAX_VIDEOS = 8
MAX_TOTAL_DURATION = 30 * 60  # 30 分钟，防止一个任务把机器占死
logger = logging.getLogger(__name__)

# 两种通用锚点，都适用于个人横屏录屏。
ANCHORS = ("kills", "broadcast")
ANCHOR_LABELS = {
    "broadcast": "击杀播报文字",
    "kills": "个人击杀计数",
}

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
    clip_id: str
    video: str
    event_type: str
    label: str
    timestamp: float
    confidence: float
    start: float
    end: float
    output_start: float
    output_end: float
    needs_review: bool = False
    source_events: list[dict] = field(default_factory=list)


@dataclass
class JobSource:
    source_id: str
    filename: str
    duration_sec: float = 0.0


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
    source_paths: list[Path] = field(default_factory=list)
    sources: list[JobSource] = field(default_factory=list)
    clips: list[JobClip] = field(default_factory=list)
    output_path: Path | None = None
    duration_sec: float = 0.0
    bgm_source: str = ""
    work_dir: Path | None = None
    anchor: str = "kills"
    kill_pre: float = 3.0
    kill_post: float = 3.0
    submission_key: str = ""
    user_id: str = ""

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
            "sources": [
                {
                    "id": source.source_id,
                    "filename": source.filename,
                    "duration_sec": round(source.duration_sec, 2),
                }
                for source in self.sources
            ],
            "clip_count": len(self.clips),
            "anchor": self.anchor,
            "anchor_label": ANCHOR_LABELS.get(self.anchor, self.anchor),
            "kill_pre": self.kill_pre,
            "kill_post": self.kill_post,
            "clips": [
                {
                    "clip_id": c.clip_id,
                    "video": c.video,
                    "event_type": c.event_type,
                    "label": c.label,
                    "timestamp": round(c.timestamp, 2),
                    "confidence": round(c.confidence, 3),
                    "start": round(c.start, 2),
                    "end": round(c.end, 2),
                    "output_start": round(c.output_start, 2),
                    "output_end": round(c.output_end, 2),
                    "needs_review": c.needs_review,
                    "source_events": c.source_events,
                }
                for c in self.clips
            ],
            "duration_sec": round(self.duration_sec, 2),
            "has_output": self.output_path is not None,
            "bgm_source": self.bgm_source,
            "user_id": self.user_id,
            "created_at": round(self.created_at, 3),
            "updated_at": round(self.updated_at, 3),
        }


class JobManager:
    def __init__(self, work_root: Path, config_path: str | None = None,
                 db: Database | None = None) -> None:
        self.work_root = Path(work_root)
        self.work_root.mkdir(parents=True, exist_ok=True)
        self._state_dir = self.work_root / ".state"
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = config_path
        self.db = db
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kingclip-job")
        self._restore_jobs()

    # ---------- 对外接口 ----------
    def submit(self, video_paths: list[Path], bgm_path: Path | None = None,               bgm_source: str = "", anchor: str = "kills",
               kill_pre: float = 3.0, kill_post: float = 3.0,
               submission_key: str = "", user_id: str = "") -> Job:
        # 允许调用方传 str，内部统一成 Path，避免下游 p.name 崩在字符串上。
        video_paths = [Path(p) for p in video_paths]
        if not video_paths:
            raise JobError("没有收到视频文件")
        if len(video_paths) > MAX_VIDEOS:
            raise JobError(f"一次最多处理 {MAX_VIDEOS} 段视频")
        if anchor not in ANCHORS:
            raise JobError(f"未知的识别方式: {anchor}")
        if kill_pre < 0 or kill_post < 0:
            raise JobError("左右时长不能为负")

        job_id = uuid.uuid4().hex[:12]
        work_dir = self.work_root / job_id
        work_dir.mkdir(parents=True, exist_ok=True)
        job = Job(
            id=job_id,
            videos=[p.name for p in video_paths],
            source_paths=list(video_paths),
            sources=[
                JobSource(source_id=str(index), filename=path.name)
                for index, path in enumerate(video_paths)
            ],
            work_dir=work_dir,
            bgm_source=bgm_source,
            anchor=anchor,
            kill_pre=kill_pre,
            kill_post=kill_post,
            submission_key=submission_key,
            user_id=user_id,
        )
        try:
            with self._lock:
                self._jobs[job_id] = job
                self._persist_job(job)
        except OSError as exc:
            with self._lock:
                self._jobs.pop(job_id, None)
            shutil.rmtree(work_dir, ignore_errors=True)
            raise JobError(f"无法保存任务状态: {exc}") from exc
        self._pool.submit(self._run, job, video_paths, bgm_path)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def get_by_submission_key(self, submission_key: str, user_id: str = "") -> Job | None:
        """按提交标识找已有任务。

        user_id 必须一起比对：提交标识是客户端生成的，全局不唯一。
        只按 key 查会让用户 B 用相同 key 拿到用户 A 的任务快照
        （原片文件名、片段标签、user_id 都泄露）。
        """
        with self._lock:
            return next(
                (
                    job
                    for job in self._jobs.values()
                    if job.submission_key == submission_key
                    and (job.user_id or "") == (user_id or "")
                ),
                None,
            )

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    # ---------- 执行 ----------
    def _update(self, job: Job, **kwargs) -> None:
        with self._lock:
            for key, value in kwargs.items():
                setattr(job, key, value)
            job.updated_at = time.time()
            self._persist_job(job)

    def _persist_job(self, job: Job) -> None:
        payload = {
            **job.snapshot(),
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "work_dir": str(job.work_dir) if job.work_dir else None,
            "output_path": str(job.output_path) if job.output_path else None,
            "source_paths": [str(path) for path in job.source_paths],
            "submission_key": job.submission_key,
        }
        target = self._state_dir / f"{job.id}.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        temporary.replace(target)
        self._persist_job_row(job)

    def _persist_job_row(self, job: Job) -> None:
        """同步写一行到 jobs 表，供 /api/v1/jobs 列表查询。

        数据库写失败不能让任务本身失败（磁盘状态文件已经是权威副本），
        所以这里吞掉异常只记日志，避免因为列表索引坏了导致剪辑中断。
        """
        if self.db is None:
            return
        try:
            self.db.execute(
                "INSERT INTO jobs(id, user_id, project_id, status, stage, progress, "
                "anchor, message, error, created_at, updated_at, expires_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "status=excluded.status, stage=excluded.stage, progress=excluded.progress, "
                "anchor=excluded.anchor, message=excluded.message, error=excluded.error, "
                "updated_at=excluded.updated_at",
                (
                    job.id,
                    job.user_id or None,
                    None,
                    job.status,
                    job.stage,
                    float(job.progress),
                    job.anchor,
                    job.message,
                    job.error,
                    job.created_at,
                    job.updated_at,
                    job.created_at + RETENTION_DAYS * 24 * 3600,
                ),
            )
        except Exception:  # noqa: BLE001 - 索引写失败不应影响剪辑主流程
            logger.warning("无法写入任务索引 %s", job.id, exc_info=True)

    def list_jobs(self, user_id: str = "", limit: int = 50) -> list[Job]:
        """按用户列出任务，最近的在前，自动排除已过保留期的记录。

        数据库是权威来源；内存里没有的对象会现场从状态文件恢复，
        仍拿不到时用数据库快照兜底。任务不该因为「进程没把它读进内存」
        就从列表里消失——那样用户会以为自己的历史被删了。
        """
        limit = max(1, min(int(limit), 200))
        now = time.time()
        if self.db is not None:
            try:
                rows = self.db.query(
                    "SELECT id, status, stage, progress, anchor, message, error, "
                    "created_at, updated_at FROM jobs "
                    "WHERE COALESCE(user_id, '')=? AND (expires_at=0 OR expires_at>?) "
                    "ORDER BY created_at DESC LIMIT ?",
                    (user_id, now, limit),
                )
                result = []
                for row in rows:
                    job = self._jobs.get(row["id"]) or self._load_job_from_state(row["id"])
                    if job is None:
                        job = Job(
                            id=str(row["id"]),
                            status=str(row["status"]),
                            stage=str(row["stage"]),
                            progress=float(row["progress"]),
                            message=str(row["message"] or ""),
                            error=str(row["error"] or ""),
                            created_at=float(row["created_at"]),
                            updated_at=float(row["updated_at"]),
                            anchor=str(row["anchor"] or "kills"),
                            work_dir=self.work_root / str(row["id"]),
                            user_id=user_id,
                        )
                    result.append(job)
                return result
            except Exception:  # noqa: BLE001
                logger.warning("任务索引查询失败，退回内存列表", exc_info=True)
        with self._lock:
            jobs = [j for j in self._jobs.values() if (j.user_id or "") == user_id]
        jobs.sort(key=lambda j: j.created_at, reverse=True)
        return jobs[:limit]

    def _restore_jobs(self) -> None:
        for state_file in self._state_dir.glob("*.json"):
            self._load_job_from_state(state_file.stem)

    def _load_job_from_state(self, job_id: str) -> Job | None:
        """从状态文件恢复单个任务，失败返回 None 并记录原因。

        列表接口也会调用它：数据库里有记录、但进程内存里没有的任务，
        现场读一次状态文件就能补回来，不应该因为「没进内存」就从列表消失。
        """
        state_file = self._state_dir / f"{job_id}.json"
        if not state_file.is_file():
            return None
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if state_file.stem != job_id or len(job_id) != 12 or not job_id.isalnum():
                raise ValueError("invalid job id")
            work_dir = self.work_root / job_id
            output_path = Path(data["output_path"]) if data.get("output_path") else None
            if output_path is not None:
                output_path.resolve().relative_to(work_dir.resolve())
            # 源文件可能已被保留期清理，不影响「任务仍可展示」；
            # 只有越界路径才是真的异常（防止读到数据目录之外）。
            source_root = self.work_root.parent / "uploads"
            source_paths = []
            for raw_path in data.get("source_paths", []):
                source_path = Path(raw_path).resolve()
                source_path.relative_to(source_root.resolve())
                source_paths.append(source_path)
            job = Job(
                id=job_id,
                status=str(data["status"]),
                stage=str(data["stage"]),
                progress=float(data["progress"]),
                message=str(data.get("message", "")),
                error=str(data.get("error", "")),
                created_at=float(data.get("created_at", time.time())),
                updated_at=float(data.get("updated_at", time.time())),
                videos=list(data.get("videos", [])),
                source_paths=source_paths,
                sources=[
                    JobSource(
                        source_id=str(source["id"]),
                        filename=str(source["filename"]),
                        duration_sec=float(source.get("duration_sec", 0.0)),
                    )
                    for source in data.get("sources", [])
                ],
                clips=[JobClip(**clip) for clip in data.get("clips", [])],
                output_path=output_path,
                duration_sec=float(data.get("duration_sec", 0.0)),
                bgm_source=str(data.get("bgm_source", "")),
                work_dir=work_dir,
                anchor=str(data.get("anchor", "broadcast")),
                kill_pre=float(data.get("kill_pre", 3.0)),
                kill_post=float(data.get("kill_post", 3.0)),
                submission_key=str(data.get("submission_key", "")),
                user_id=str(data.get("user_id", "")),
            )
            if job.status not in ("done", "failed"):
                job.status = "failed"
                job.stage = "failed"
                job.message = "任务因服务重启而中断"
                job.error = "服务在任务完成前重启；请重新提交素材"
                job.updated_at = time.time()
            elif job.status == "done" and (
                job.output_path is None or not job.output_path.is_file()
            ):
                job.status = "failed"
                job.stage = "failed"
                job.message = "成片文件不可用"
                job.error = "任务记录已恢复，但成片文件不存在；请重新提交素材"
                job.updated_at = time.time()
            with self._lock:
                self._jobs[job_id] = job
                self._persist_job(job)
            return job
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            logger.warning("无法恢复任务状态 %s: %s", state_file.name, exc)
            return None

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
        with self._lock:
            job.status = "failed"
            job.stage = "failed"
            job.error = message
            job.message = "任务失败"
            job.updated_at = time.time()
            try:
                self._persist_job(job)
            except OSError:
                logger.exception("无法保存失败任务状态 %s", job.id)

    def _execute(self, job: Job, video_paths: list[Path], bgm_path: Path | None) -> None:
        cfg = load_pipeline_config(self.config_path)
        work_dir = job.work_dir
        assert work_dir is not None

        # 1) 找锚点：两种方式统一产出「每个视频 → 一组 ClipPlan」
        self._update(job, status="running", stage="analyzing", progress=3.0,
                     message=f"共 {len(video_paths)} 段视频 · "
                             f"{ANCHOR_LABELS.get(job.anchor, job.anchor)}")
        plans_by_video: list[tuple[Path, object, list[ClipPlan]]] = []
        total_duration = 0.0
        for idx, path in enumerate(video_paths):
            self._update(
                job,
                progress=3.0 + 45.0 * idx / len(video_paths),
                message=f"识别第 {idx + 1}/{len(video_paths)} 段：{path.name}",
            )
            plans, meta = self._plans_for(job, path, cfg, work_dir)
            total_duration += meta.duration_sec
            if total_duration > MAX_TOTAL_DURATION:
                raise JobError(f"总时长超过 {MAX_TOTAL_DURATION // 60} 分钟，请分段处理")
            plans_by_video.append((path, meta, plans))

        self._update(
            job,
            sources=[
                JobSource(
                    source_id=str(index),
                    filename=path.name,
                    duration_sec=meta.duration_sec,
                )
                for index, (path, meta, _plans) in enumerate(plans_by_video)
            ],
        )
        all_plans = [p for _path, _m, plans in plans_by_video for p in plans]
        if not all_plans:
            raise JobError(self._no_anchor_hint(job))

        job_clips = []
        output_time = 0.0
        for path, _meta, plans in plans_by_video:
            for plan_index, plan in enumerate(plans):
                job_clips.append(
                    JobClip(
                        clip_id=f"{path.stem}:{plan_index:03d}",
                        video=path.name,
                        event_type=plan.event_type,
                        label=plan.label,
                        timestamp=(
                            plan.anchor_time if plan.anchor_time is not None else plan.event_time
                        ),
                        confidence=max(
                            (float(source["confidence"]) for source in plan.source_events),
                            default=0.0,
                        ),
                        start=plan.start,
                        end=plan.end,
                        output_start=output_time,
                        output_end=output_time + plan.duration,
                        needs_review=any(
                            bool(source["needs_review"]) for source in plan.source_events
                        ),
                        source_events=plan.source_events,
                    )
                )
                output_time += plan.duration
        self._update(job, clips=job_clips)

        # 2) 裁剪。素材规格不一致时统一到代表规格（缩放+补边，不裁内容）
        specs = [
            VideoSpec(width, height, meta.fps)
            for _path, meta, _plans in plans_by_video
            for width, height in [meta.display_size]
        ]
        target = pick_target(specs) if needs_conform(specs) else None
        if target is not None:
            detail = "、".join(f"{w}×{h}" for w, h in sorted({(s.width, s.height) for s in specs}))
            self._update(job, message=f"统一规格：{detail} → {target.width}×{target.height}")

        self._update(job, stage="clipping", progress=50.0, message="裁剪精彩片段")
        segments = []
        for idx, (path, meta, plans) in enumerate(plans_by_video):
            if not plans:
                continue
            self._update(
                job,
                progress=50.0 + 25.0 * idx / len(plans_by_video),
                message=f"裁剪第 {idx + 1} 段：{path.name}",
            )
            seg_dir = work_dir / "clips" / path.stem
            for j, plan in enumerate(plans):
                name = f"seg_{j:03d}_{int(plan.start):05d}s.mp4"
                segments.append(
                    cut_segment(path, plan, seg_dir / name, cfg.clip,
                                size=meta.display_size, target=target)
                )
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

    # ---------- 锚点来源 ----------

    def _no_anchor_hint(self, job: Job) -> str:
        if job.anchor == "kills":
            return ("没有读到右上角的个人击杀计数变化。请确认横屏录屏中计数清晰可见，"
                    "且 HUD 未被遮挡。")
        return "没有识别到击杀播报。请确认素材中包含清晰可见的击杀播报，或重新校准播报区域。"

    def _plans_for(self, job: Job, path: Path, cfg, work_dir: Path):
        """按锚点类型产出一组 ClipPlan。"""
        from kingclip.video.probe import probe

        if job.anchor == "kills":
            from kingclip.kill_counter import (
                KillCounterError,
                moments_to_events,
                scan_kill_counter,
            )

            meta = probe(path)
            try:
                scan = scan_kill_counter(meta)
            except KillCounterError as exc:
                raise JobError(str(exc)) from exc
            clip_cfg = cfg.clip.model_copy(
                update={
                    "default_pre": job.kill_pre,
                    "default_post": job.kill_post,
                    "per_event_pre": {},
                    "per_event_post": {},
                    "broadcast_lag_sec": 0.0,
                    # 每次个人击杀数增长都是独立锚点，重叠窗口也分别保留。
                    "merge_overlap": False,
                    "merge_gap_sec": 0.0,
                }
            )
            plans = plan_clips(
                moments_to_events(scan.moments), clip_cfg, meta.duration_sec
            )
            self._update(
                job,
                message=f"{path.name}：检测到 "
                        f"{sum(m.change_count for m in scan.moments)} 次个人计数增长，"
                        f"{sum(m.change_count > 1 for m in scan.moments)} 段时间区间待复核"
                        f"（计数 {scan.moments[0].count}→{scan.moments[-1].count}，"
                        f"读取率 {scan.read_ratio:.0%}）",
            )
            return plans, meta

        # broadcast：播报文字
        result = analyze(path, cfg, output_dir=work_dir / "analyze" / path.stem)
        return plan_clips(result.events, cfg.clip, result.meta.duration_sec), result.meta
