"""一键精剪任务编排：上传 → 建任务 → 后台执行 → 轮询进度。

为什么必须拆成异步：
原来的 `/api/oneclick` 是「上传文件 + 分析参考 + 识别素材 + 渲染 + 混音」
全塞在一个同步 HTTP 请求里。手机上大文件上传本身就慢（线上约 1.2MB/s），
再叠加几分钟的剪辑，连接必然超时——用户看到的是「上传连接中断」，
实际可能文件已经传完、任务还没跑完。

拆开之后：
1. POST /api/oneclick 只负责收文件并立刻返回任务 ID（秒级响应）
2. 分析与渲染在后台线程执行
3. 前端轮询 /api/oneclick/{id} 拿真实阶段与进度
4. 任务持久化到 SQLite，刷新页面或重启服务后仍可查看

阶段划分刻意对齐用户认知，每一段都是真实状态而不是假百分比。
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from web.db import Database

logger = logging.getLogger(__name__)

# 阶段顺序即进度顺序。label 直接展示给用户。
STAGES: dict[str, str] = {
    "queued": "排队中",
    "uploaded": "上传完成",
    "reference": "正在分析参考风格",
    "recognize": "正在识别原始素材",
    "select": "正在选择片段",
    "render": "正在渲染",
    "mix": "正在混音",
    "verify": "正在校验成片",
    "done": "已完成",
    "failed": "失败",
}

# 各阶段完成后的累计进度（%）。只是给前端画条用，真实阶段以 stage 为准。
STAGE_PROGRESS: dict[str, float] = {
    "queued": 0.0,
    "uploaded": 10.0,
    "reference": 25.0,
    "recognize": 45.0,
    "select": 60.0,
    "render": 80.0,
    "mix": 90.0,
    "verify": 97.0,
    "done": 100.0,
    "failed": 0.0,
}

RETENTION_DAYS = 15


@dataclass
class OneClickJob:
    id: str
    user_id: str
    status: str = "queued"
    stage: str = "queued"
    progress: float = 0.0
    message: str = ""
    error: str = ""
    anchor: str = "kills"
    kill_pre: float = 3.0
    kill_post: float = 3.0
    videos: list[str] = field(default_factory=list)
    reference_name: str = ""
    music_mode: str = "reference"
    music_name: str = ""
    music_path: str = ""
    total_bytes: int = 0
    result: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    submission_key: str = ""
    work_dir: str = ""

    def snapshot(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "stage": self.stage,
            "stage_label": STAGES.get(self.stage, self.stage),
            "progress": round(self.progress, 1),
            "message": self.message,
            "error": self.error,
            "anchor": self.anchor,
            "kill_pre": self.kill_pre,
            "kill_post": self.kill_post,
            "videos": self.videos,
            "reference": self.reference_name,
            "music_mode": self.music_mode,
            "music_name": self.music_name,
            "total_bytes": self.total_bytes,
            "result": self.result,
            "created_at": round(self.created_at, 3),
            "updated_at": round(self.updated_at, 3),
        }


class OneClickError(RuntimeError):
    """一键精剪任务失败。message 可直接展示给用户。"""


class OneClickManager:
    def __init__(self, db: Database, work_root: Path, *, max_workers: int = 1) -> None:
        self.db = db
        self.work_root = Path(work_root)
        self.work_root.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, OneClickJob] = {}
        self._lock = threading.Lock()
        # 单 worker：OCR 与 FFmpeg 都是 CPU 密集，并发只会互相拖慢
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="oneclick")
        self._ensure_table()
        self._restore()

    # ---------- 表结构 ----------
    def _ensure_table(self) -> None:
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS oneclick_jobs (
                id            TEXT PRIMARY KEY,
                user_id       TEXT NOT NULL,
                status        TEXT NOT NULL DEFAULT 'queued',
                stage         TEXT NOT NULL DEFAULT 'queued',
                progress      REAL NOT NULL DEFAULT 0,
                message       TEXT NOT NULL DEFAULT '',
                error         TEXT NOT NULL DEFAULT '',
                anchor        TEXT NOT NULL DEFAULT 'kills',
                kill_pre      REAL NOT NULL DEFAULT 3.0,
                kill_post     REAL NOT NULL DEFAULT 3.0,
                videos        TEXT NOT NULL DEFAULT '[]',
                reference     TEXT NOT NULL DEFAULT '',
                music_mode    TEXT NOT NULL DEFAULT 'reference',
                music_name    TEXT NOT NULL DEFAULT '',
                music_path    TEXT NOT NULL DEFAULT '',
                total_bytes   INTEGER NOT NULL DEFAULT 0,
                result        TEXT NOT NULL DEFAULT '{}',
                work_dir      TEXT NOT NULL DEFAULT '',
                submission_key TEXT NOT NULL DEFAULT '',
                created_at    REAL NOT NULL,
                updated_at    REAL NOT NULL
            )
            """
        )
        # SQLite 的 CREATE TABLE IF NOT EXISTS 不会给旧表追加列；启动时做向前兼容迁移。
        columns = {str(row["name"]) for row in self.db.query("PRAGMA table_info(oneclick_jobs)")}
        migrations = {
            "music_mode": "TEXT NOT NULL DEFAULT 'reference'",
            "music_name": "TEXT NOT NULL DEFAULT ''",
            "music_path": "TEXT NOT NULL DEFAULT ''",
        }
        for column, definition in migrations.items():
            if column not in columns:
                self.db.execute(f"ALTER TABLE oneclick_jobs ADD COLUMN {column} {definition}")
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_oneclick_user ON oneclick_jobs(user_id, created_at DESC)"
        )

    # ---------- 持久化 ----------
    def _persist(self, job: OneClickJob) -> None:
        self.db.execute(
            "INSERT INTO oneclick_jobs(id,user_id,status,stage,progress,message,error,"
            "anchor,kill_pre,kill_post,videos,reference,music_mode,music_name,music_path,"
            "total_bytes,result,work_dir,submission_key,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET status=excluded.status, stage=excluded.stage, "
            "progress=excluded.progress, message=excluded.message, error=excluded.error, "
            "music_mode=excluded.music_mode, music_name=excluded.music_name, "
            "music_path=excluded.music_path, result=excluded.result, updated_at=excluded.updated_at",
            (
                job.id, job.user_id, job.status, job.stage, float(job.progress),
                job.message, job.error, job.anchor, job.kill_pre, job.kill_post,
                json.dumps(job.videos, ensure_ascii=False),
                job.reference_name, job.music_mode, job.music_name, job.music_path,
                int(job.total_bytes), json.dumps(job.result, ensure_ascii=False),
                job.work_dir, job.submission_key, job.created_at, job.updated_at,
            ),
        )

    def _row_to_job(self, row) -> OneClickJob:
        return OneClickJob(
            id=row["id"],
            user_id=row["user_id"],
            status=row["status"],
            stage=row["stage"],
            progress=float(row["progress"]),
            message=row["message"],
            error=row["error"],
            anchor=row["anchor"],
            kill_pre=float(row["kill_pre"]),
            kill_post=float(row["kill_post"]),
            videos=json.loads(row["videos"] or "[]"),
            reference_name=row["reference"],
            music_mode=str(row["music_mode"] or "reference"),
            music_name=str(row["music_name"] or ""),
            music_path=str(row["music_path"] or ""),
            total_bytes=int(row["total_bytes"]),
            result=json.loads(row["result"] or "{}"),
            created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]),
            submission_key=row["submission_key"],
            work_dir=row["work_dir"],
        )

    def _restore(self) -> None:
        """恢复历史任务。服务重启时未完成的任务标记为失败（不假装成功）。"""
        rows = self.db.query("SELECT * FROM oneclick_jobs ORDER BY created_at DESC LIMIT 200")
        for row in rows:
            job = self._row_to_job(row)
            if job.status not in ("done", "failed"):
                job.status = "failed"
                job.stage = "failed"
                job.message = "任务因服务重启而中断"
                job.error = "服务在任务完成前重启；请重新提交素材"
                job.updated_at = time.time()
                self._persist(job)
            self._jobs[job.id] = job

    # ---------- 对外 ----------
    def submit(
        self,
        *,
        user_id: str,
        video_paths: list[Path],
        reference_path: Path,
        anchor: str,
        kill_pre: float,
        kill_post: float,
        music_mode: str = "reference",
        music_path: Path | None = None,
        music_name: str = "",
        submission_key: str = "",
        total_bytes: int = 0,
        job_id: str | None = None,
    ) -> OneClickJob:
        if submission_key:
            existing = self.get_by_submission_key(user_id, submission_key)
            if existing is not None:
                return existing

        # 调用方可以指定 id，好让上传目录与任务 id 同前缀，
        # retention 的清理 glob 才能匹配到上传的原片。
        job_id = job_id or uuid.uuid4().hex[:12]
        work_dir = self.work_root / job_id
        work_dir.mkdir(parents=True, exist_ok=True)
        job = OneClickJob(
            id=job_id,
            user_id=user_id,
            stage="uploaded",
            status="running",
            progress=STAGE_PROGRESS["uploaded"],
            message="素材已上传，准备开始分析",
            anchor=anchor,
            kill_pre=kill_pre,
            kill_post=kill_post,
            videos=[p.name for p in video_paths],
            reference_name=reference_path.name,
            music_mode=music_mode,
            music_name=music_name or (music_path.name if music_path else ""),
            music_path=str(music_path) if music_path else "",
            total_bytes=total_bytes,
            submission_key=submission_key,
            work_dir=str(work_dir),
        )
        with self._lock:
            self._jobs[job_id] = job
            self._persist(job)
        self._pool.submit(self._run, job, video_paths, reference_path)
        return job

    def get(self, job_id: str) -> OneClickJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is not None:
            return job
        row = self.db.query_one("SELECT * FROM oneclick_jobs WHERE id=?", (job_id,))
        return self._row_to_job(row) if row is not None else None

    def get_by_submission_key(self, user_id: str, key: str) -> OneClickJob | None:
        row = self.db.query_one(
            "SELECT * FROM oneclick_jobs WHERE user_id=? AND submission_key=? LIMIT 1",
            (user_id, key),
        )
        return self._row_to_job(row) if row is not None else None

    def list_for_user(self, user_id: str, limit: int = 20) -> list[OneClickJob]:
        limit = max(1, min(int(limit), 100))
        rows = self.db.query(
            "SELECT * FROM oneclick_jobs WHERE user_id=? ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        )
        return [self._row_to_job(row) for row in rows]

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    # ---------- 执行 ----------
    def _update(self, job: OneClickJob, **kwargs) -> None:
        with self._lock:
            for key, value in kwargs.items():
                setattr(job, key, value)
            job.updated_at = time.time()
            try:
                self._persist(job)
            except Exception:  # noqa: BLE001 - 索引写失败不应中断任务
                logger.warning("无法保存一键精剪任务状态 %s", job.id, exc_info=True)

    def _stage(self, job: OneClickJob, stage: str, message: str = "") -> None:
        self._update(
            job,
            stage=stage,
            status="running",
            progress=STAGE_PROGRESS.get(stage, job.progress),
            message=message or STAGES.get(stage, ""),
        )

    def _fail(self, job: OneClickJob, message: str) -> None:
        self._update(
            job,
            status="failed",
            stage="failed",
            error=message,
            message="任务失败",
        )

    def _run(self, job: OneClickJob, video_paths: list[Path], reference_path: Path) -> None:
        from kingclip.oneclick import OneClickError as EngineError
        from kingclip.oneclick import one_click_refine

        try:
            work = Path(job.work_dir)

            def on_stage(stage: str, message: str = "") -> None:
                self._stage(job, stage, message)

            result = one_click_refine(
                video_paths,
                reference_path,
                work,
                anchor=job.anchor,
                kill_pre=job.kill_pre,
                kill_post=job.kill_post,
                music_mode=job.music_mode,
                music_path=Path(job.music_path) if job.music_path else None,
                stage_callback=on_stage,
            )
            self._stage(job, "verify", "正在校验成片")
            verification = self._verify(result)
            if not verification.ok:
                self._fail(job, "成片未通过校验：" + "；".join(verification.problems))
                return

            self._update(
                job,
                status="done",
                stage="done",
                progress=100.0,
                message="完成",
                result={
                    "output": result.output.name,
                    "duration_sec": round(result.duration, 2),
                    "clip_count": result.clip_count,
                    "reference": result.reference_summary,
                    "applied_look": result.applied_look,
                    "applied_transition": result.applied_transition,
                    "notes": result.notes,
                    "verification": verification.as_dict(),
                    "video_url": f"/api/oneclick/{job.id}/video",
                    "download_url": f"/api/oneclick/{job.id}/download",
                },
            )
        except EngineError as exc:
            self._fail(job, str(exc))
        except Exception as exc:  # noqa: BLE001 - 任何意外都要落到任务状态上
            logger.exception("一键精剪任务异常 %s", job.id)
            self._fail(job, f"未预期错误: {exc}")

    def _verify(self, result) -> dict:
        """成片必须通过实际检查，不能只判断「没抛异常」。"""
        from kingclip.quality import verify_output

        return verify_output(result.output, expected_duration=result.duration)

    # ---------- 清理 ----------
    def sweep_expired(self, *, days: int = RETENTION_DAYS) -> int:
        cutoff = time.time() - days * 24 * 3600
        rows = self.db.query(
            "SELECT id, work_dir FROM oneclick_jobs WHERE created_at <= ?", (cutoff,)
        )
        removed = 0
        for row in rows:
            work_dir = Path(row["work_dir"]) if row["work_dir"] else None
            if work_dir and work_dir.exists():
                try:
                    work_dir.resolve().relative_to(self.work_root.resolve())
                    shutil.rmtree(work_dir, ignore_errors=True)
                except (OSError, ValueError):
                    logger.warning("跳过清理越界目录: %s", work_dir)
            self.db.execute("DELETE FROM oneclick_jobs WHERE id=?", (row["id"],))
            with self._lock:
                self._jobs.pop(row["id"], None)
            removed += 1
        return removed


__all__ = [
    "STAGES",
    "STAGE_PROGRESS",
    "OneClickError",
    "OneClickJob",
    "OneClickManager",
]
