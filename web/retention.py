"""媒体留存清理：成片保留 15 天。

这个模块是「真删除」，不是页面上写一句话。行为：

1. 扫描 media 表中 expires_at 已过期的记录，删除数据库行与磁盘文件。
2. 扫描 jobs 表中过期的任务，删除任务目录、成片、以及它引用的 uploads 原片。
3. 清理过期的 OAuth state 与会话。
4. 每次清理写一条审计日志到 work_root/logs/retention.log（JSON Lines）。

为什么原片跟着成片一起到期：
精剪页的「原片编辑」工作区需要读原始素材。如果原片先被删掉，
用户点精剪就会拿到一个空时间轴。所以两者必须同周期保留，
用户能操作的时间窗口才是一致的。

为什么不用操作系统的定时任务：
单机 demo 没有 cron 可用，用守护线程最省事。线程随进程退出，不残留。
time 注入是为了让测试能"拨快时钟"，不用真的等 15 天。
"""

from __future__ import annotations

import contextlib
import json
import logging
import shutil
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

from web.db import Database

RETENTION_DAYS = 15
logger = logging.getLogger(__name__)


class RetentionService:
    def __init__(
        self,
        db: Database,
        *,
        work_root: Path,
        retention_days: int = RETENTION_DAYS,
        interval_sec: float = 3600.0,
        clock: Callable[[], float] = time.time,
        upload_manager=None,
        upload_ttl_sec: int = 24 * 3600,
    ) -> None:
        self.db = db
        self.work_root = Path(work_root)
        self.retention_days = int(retention_days)
        self.interval_sec = float(interval_sec)
        self.clock = clock
        self.upload_manager = upload_manager
        self.upload_ttl_sec = int(upload_ttl_sec)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._log_path = self.work_root / "logs" / "retention.log"

    # ---------- 对外 ----------
    def expires_at_for(self, created_at: float | None = None) -> float:
        base = self.clock() if created_at is None else created_at
        return base + self.retention_days * 24 * 3600

    def sweep(self) -> dict:
        """执行一次清理，返回统计结果。可重复调用，幂等。"""
        now = self.clock()
        stats = {
            "media": 0, "jobs": 0, "sessions": 0, "oauth_states": 0,
            "upload_sessions": 0, "bytes_freed": 0,
        }

        stats["media"] = self._sweep_media(now, stats)
        if self.upload_manager is not None:
            stats["upload_sessions"] = self.upload_manager.sweep_expired(
                ttl_sec=self.upload_ttl_sec
            )
        stats["jobs"] = self._sweep_jobs(now, stats)
        stats["sessions"] = self._sweep_sessions(now)
        stats["oauth_states"] = self._sweep_oauth_states(now)

        if any(stats[k] for k in ("media", "jobs", "upload_sessions")):
            self._audit({"event": "sweep", "at": now, **stats})
        return stats

    def start_background(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="kingclip-retention", daemon=True
        )
        self._thread.start()

    def stop_background(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5.0)
            self._thread = None

    # ---------- 内部 ----------
    def _loop(self) -> None:
        # 启动后先跑一次，之后按间隔跑。异常不能让线程死掉。
        while not self._stop.is_set():
            try:
                self.sweep()
            except Exception:  # noqa: BLE001
                logger.exception("留存清理执行失败")
            if self._stop.wait(self.interval_sec):
                break

    def _sweep_media(self, now: float, stats: dict) -> int:
        rows = self.db.query(
            "SELECT id, path FROM media WHERE expires_at > 0 AND expires_at <= ?", (now,)
        )
        removed = 0
        for row in rows:
            raw = row["path"] or ""
            if raw:
                path = Path(raw)
                try:
                    resolved = path.resolve()
                    # 只删除工作根目录内的文件，绝不越界。
                    resolved.relative_to(self.work_root.resolve())
                    if resolved.is_file():
                        size = resolved.stat().st_size
                        resolved.unlink()
                        stats["bytes_freed"] += size
                        self._prune_empty_dirs(resolved.parent)
                except (OSError, ValueError):
                    logger.warning("媒体文件删除失败: %s", raw)
            self.db.execute("DELETE FROM media WHERE id=?", (row["id"],))
            removed += 1
        return removed

    def _sweep_jobs(self, now: float, stats: dict) -> int:
        rows = self.db.query(
            "SELECT id FROM jobs WHERE expires_at > 0 AND expires_at <= ?", (now,)
        )
        removed = 0
        jobs_root = (self.work_root / "jobs").resolve()
        uploads_root = (self.work_root / "uploads").resolve()
        for row in rows:
            job_id = row["id"]
            job_dir = jobs_root / job_id
            if job_dir.exists():
                stats["bytes_freed"] += self._dir_size(job_dir)
                shutil.rmtree(job_dir, ignore_errors=True)
            state_file = jobs_root / ".state" / f"{job_id}.json"
            if state_file.is_file():
                try:
                    state_file.unlink()
                except OSError:
                    logger.warning("任务状态文件删除失败: %s", state_file)
            # 上传的原片目录用同样的 id 前缀命名，一并清掉。
            for candidate in uploads_root.glob(f"{job_id}*"):
                if candidate.is_dir():
                    stats["bytes_freed"] += self._dir_size(candidate)
                    shutil.rmtree(candidate, ignore_errors=True)
            self.db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
            removed += 1
        removed += self._sweep_oneclick(now, uploads_root, stats)
        return removed

    def _sweep_oneclick(self, now: float, uploads_root: Path, stats: dict) -> int:
        """一键精剪任务与它的上传目录一起清掉。

        之前 oneclick 的 sweep_expired 没有任何生产调用方，产物会永久占磁盘。
        """
        # 一键精剪任务没有 expires_at 字段，按创建时间 + 保留期判断。
        # 表可能还没建（清理线程启动早于 OneClickManager），这不算错误。
        cutoff = now - RETENTION_DAYS * 24 * 3600
        try:
            rows = self.db.query(
                "SELECT id, work_dir FROM oneclick_jobs WHERE created_at <= ?", (cutoff,)
            )
        except sqlite3.OperationalError:
            return 0
        removed = 0
        for row in rows:
            work_dir = row["work_dir"]
            if work_dir:
                candidate = Path(work_dir)
                # 只删本应用工作区内的目录，杜绝路径穿越误删
                try:
                    candidate.resolve().relative_to(self.work_root.resolve())
                except (OSError, ValueError):
                    logger.warning("跳过清理越界目录: %s", work_dir)
                else:
                    if candidate.is_dir():
                        stats["bytes_freed"] += self._dir_size(candidate)
                        shutil.rmtree(candidate, ignore_errors=True)
            for upload in uploads_root.glob(f"{row['id']}*"):
                if upload.is_dir():
                    stats["bytes_freed"] += self._dir_size(upload)
                    shutil.rmtree(upload, ignore_errors=True)
            self.db.execute("DELETE FROM oneclick_jobs WHERE id=?", (row["id"],))
            removed += 1
        if removed:
            logger.info("清理 %d 个过期一键精剪任务", removed)
        return removed

    def _sweep_sessions(self, now: float) -> int:
        row = self.db.query_one("SELECT COUNT(*) AS c FROM sessions WHERE expires_at <= ?", (now,))
        count = int(row["c"]) if row is not None else 0
        if count:
            self.db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        return count

    def _sweep_oauth_states(self, now: float) -> int:
        row = self.db.query_one("SELECT COUNT(*) AS c FROM oauth_states WHERE expires_at <= ?", (now,))
        count = int(row["c"]) if row is not None else 0
        if count:
            self.db.execute("DELETE FROM oauth_states WHERE expires_at <= ?", (now,))
        return count

    def _audit(self, payload: dict) -> None:
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            with self._log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except OSError:
            logger.warning("审计日志写入失败", exc_info=True)

    @staticmethod
    def _dir_size(path: Path) -> int:
        total = 0
        try:
            for item in path.rglob("*"):
                if item.is_file():
                    with contextlib.suppress(OSError):
                        total += item.stat().st_size
        except OSError:
            pass
        return total

    def _prune_empty_dirs(self, path: Path) -> None:
        """删除后顺手清掉空目录，避免留下成千上万个空壳。"""
        try:
            root = self.work_root.resolve()
        except OSError:
            return
        current = path
        while True:
            try:
                resolved = current.resolve()
                if resolved == root or root not in resolved.parents:
                    break
                if any(resolved.iterdir()):
                    break
                resolved.rmdir()
            except (OSError, ValueError):
                break
            current = current.parent
