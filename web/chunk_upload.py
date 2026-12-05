"""分片上传：大文件拆成小块传，断线可续，不让用户压缩视频。

为什么必须做：
实测线上上传速度约 1.2MB/s，一个 500MB 的请求要 7 分钟。
单个 HTTP 请求挂 7 分钟，移动网络几乎必然中断，
而中断后整份文件要从头重传——这是「之前能传、现在传不了」的根本原因。

分片之后：
- 每片 5MB，3~4 秒传完，断了只丢一小片
- 已传的分片记录在磁盘，重连后从断点继续
- 全部传完才合并，合并时校验总大小

设计取舍（最小改动原则）：
- 不引入 tus 协议（要新依赖 + 服务端存储改造）
- 不做秒传/去重（需要对象存储）
- 只做「会话 + 分片 + 合并 + 过期清理」四件事
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# 分片大小：2MB。降低单次请求体积，兼容更严格的反向代理与移动网络；同时保留断点续传。原先"断一次丢很多"的问题。
CHUNK_SIZE = 2 * 1024 * 1024

# 上传会话过期时间：超过就清理，避免半成品占磁盘。
SESSION_TTL_SEC = 6 * 3600

# 单文件上限（字节）。与 app.py 的 MAX_FILE_MB 保持一致。
DEFAULT_MAX_FILE_BYTES = 2048 * 1024 * 1024

ALLOWED_SUFFIXES = {
    ".mp4", ".mov", ".mkv", ".avi", ".flv", ".m4v", ".webm",
    ".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus",
}


class ChunkUploadError(RuntimeError):
    """分片上传失败。message 可直接给用户看。"""


@dataclass
class UploadSession:
    id: str
    user_id: str
    filename: str
    total_size: int
    chunk_size: int = CHUNK_SIZE
    received: set[int] = field(default_factory=set)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    final_path: str = ""

    @property
    def total_chunks(self) -> int:
        if self.total_size <= 0:
            return 0
        return (self.total_size + self.chunk_size - 1) // self.chunk_size

    @property
    def received_bytes(self) -> int:
        return sum(
            min(self.chunk_size, self.total_size - index * self.chunk_size)
            for index in self.received
        )

    def snapshot(self) -> dict:
        return {
            "session_id": self.id,
            "filename": self.filename,
            "total_size": self.total_size,
            "chunk_size": self.chunk_size,
            "total_chunks": self.total_chunks,
            "received_chunks": sorted(self.received),
            "received_count": len(self.received),
            "received_bytes": self.received_bytes,
            "complete": len(self.received) >= self.total_chunks and self.total_chunks > 0,
        }


class ChunkUploadManager:
    """管理上传会话与分片落盘。

    目录结构：
        work_root/chunks/<session_id>/meta.json   会话元数据
        work_root/chunks/<session_id>/<index>     分片文件
        work_root/chunks/<session_id>/merged.<ext> 合并结果
    """

    def __init__(
        self,
        work_root: Path,
        *,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        max_total_bytes: int = 0,
    ) -> None:
        self.root = Path(work_root) / "chunks"
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_file_bytes = max_file_bytes
        # 单次任务（多个文件）的总量上限；0 表示不限制
        self.max_total_bytes = max_total_bytes
        self._sessions: dict[str, UploadSession] = {}
        self._lock = threading.Lock()

    # ---------- 会话 ----------
    def _session_dir(self, session_id: str) -> Path:
        if not session_id or "/" in session_id or "\\" in session_id or ".." in session_id:
            raise ChunkUploadError("上传会话标识不合法")
        return self.root / session_id

    def _meta_path(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "meta.json"

    def _save_meta(self, session: UploadSession) -> None:
        target = self._meta_path(session.id)
        target.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "id": session.id,
            "user_id": session.user_id,
            "filename": session.filename,
            "total_size": session.total_size,
            "chunk_size": session.chunk_size,
            "received": sorted(session.received),
            "created_at": session.created_at,
            "updated_at": session.updated_at,
            "final_path": session.final_path,
        }
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(target)

    def _load_meta(self, session_id: str) -> UploadSession | None:
        target = self._meta_path(session_id)
        if not target.is_file():
            return None
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return UploadSession(
            id=data["id"],
            user_id=data.get("user_id", ""),
            filename=data.get("filename", ""),
            total_size=int(data.get("total_size", 0)),
            chunk_size=int(data.get("chunk_size", CHUNK_SIZE)),
            received=set(int(i) for i in data.get("received", [])),
            created_at=float(data.get("created_at", time.time())),
            updated_at=float(data.get("updated_at", time.time())),
            final_path=data.get("final_path", ""),
        )

    def start(
        self,
        *,
        user_id: str,
        filename: str,
        total_size: int,
        chunk_size: int = CHUNK_SIZE,
    ) -> UploadSession:
        """创建上传会话。客户端据此决定切多少片。"""
        safe_name = _safe_filename(filename)
        if not safe_name:
            raise ChunkUploadError("文件名不合法或格式不支持")
        if total_size <= 0:
            raise ChunkUploadError("文件大小必须大于 0")
        if total_size > self.max_file_bytes:
            raise ChunkUploadError(
                f"文件 {total_size / 1048576:.0f}MB 超过上限 "
                f"{self.max_file_bytes / 1048576:.0f}MB"
            )
        if chunk_size <= 0 or chunk_size > 50 * 1024 * 1024:
            raise ChunkUploadError("分片大小必须在 1 字节到 50MB 之间")

        session_id = uuid.uuid4().hex[:16]
        session = UploadSession(
            id=session_id,
            user_id=user_id,
            filename=safe_name,
            total_size=total_size,
            chunk_size=chunk_size,
        )
        self._session_dir(session_id).mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._sessions[session_id] = session
        self._save_meta(session)
        return session

    def get(self, session_id: str, user_id: str) -> UploadSession:
        """取会话并校验归属。别人拿到 session_id 也用不了。"""
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            session = self._load_meta(session_id)
            if session is not None:
                with self._lock:
                    self._sessions[session_id] = session
        if session is None:
            raise ChunkUploadError("上传会话不存在或已过期，请重新上传")
        if session.user_id and session.user_id != user_id:
            # 不暴露会话是否存在
            raise ChunkUploadError("上传会话不存在或已过期，请重新上传")
        return session

    # ---------- 分片 ----------
    def put_chunk(
        self,
        *,
        session_id: str,
        user_id: str,
        index: int,
        data: bytes,
    ) -> dict:
        """收一个分片。重复传同一片是允许的（幂等），方便客户端重试。"""
        session = self.get(session_id, user_id)
        if index < 0 or index >= session.total_chunks:
            raise ChunkUploadError(
                f"分片序号 {index} 超出范围（0~{session.total_chunks - 1}）"
            )
        expected = min(session.chunk_size, session.total_size - index * session.chunk_size)
        if len(data) != expected:
            raise ChunkUploadError(
                f"分片 {index} 大小不符：收到 {len(data)} 字节，应为 {expected} 字节"
            )

        target = self._session_dir(session_id) / str(index)
        tmp = target.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(target)

        with self._lock:
            session.received.add(index)
            session.updated_at = time.time()
        self._save_meta(session)
        return session.snapshot()

    # ---------- 合并 ----------
    def complete(self, *, session_id: str, user_id: str) -> Path:
        """合并所有分片并校验总大小。返回合并后的文件路径。"""
        session = self.get(session_id, user_id)

        # 完成接口必须幂等：客户端可能收不到第一次响应而重试。
        # 合并成功后分片会被清理，因此先检查已生成的最终文件。
        if session.final_path:
            completed_path = Path(session.final_path)
            if completed_path.is_file() and completed_path.stat().st_size == session.total_size:
                return completed_path
            raise ChunkUploadError("上传文件已完成但结果文件不存在，请重新上传")

        missing = [
            i for i in range(session.total_chunks) if i not in session.received
        ]
        if missing:
            raise ChunkUploadError(
                f"还有 {len(missing)} 个分片未上传（缺 {missing[:5]}），请继续上传"
            )

        session_dir = self._session_dir(session_id)
        suffix = Path(session.filename).suffix
        merged = session_dir / f"merged{suffix}"

        # 先写到临时文件，校验通过再改名：避免留下半成品
        tmp = session_dir / "merging.tmp"
        written = 0
        with tmp.open("wb") as out:
            for index in range(session.total_chunks):
                part = session_dir / str(index)
                if not part.is_file():
                    tmp.unlink(missing_ok=True)
                    raise ChunkUploadError(f"分片 {index} 丢失，请重新上传该分片")
                with part.open("rb") as src:
                    while chunk := src.read(1024 * 1024):
                        out.write(chunk)
                        written += len(chunk)

        if written != session.total_size:
            tmp.unlink(missing_ok=True)
            raise ChunkUploadError(
                f"合并后大小不符：{written} 字节，应为 {session.total_size} 字节。"
                "文件可能在传输中损坏，请重新上传。"
            )
        tmp.replace(merged)

        # 合并成功后删掉分片，省磁盘
        for index in range(session.total_chunks):
            (session_dir / str(index)).unlink(missing_ok=True)

        with self._lock:
            session.final_path = str(merged)
            session.updated_at = time.time()
        self._save_meta(session)
        logger.info(
            "分片上传完成 session=%s size=%d chunks=%d",
            session_id, written, session.total_chunks,
        )
        return merged

    def merged_path(self, *, session_id: str, user_id: str) -> Path:
        session = self.get(session_id, user_id)
        if not session.final_path:
            raise ChunkUploadError("该会话还没有完成合并")
        path = Path(session.final_path)
        if not path.is_file():
            raise ChunkUploadError("上传的文件已被清理，请重新上传")
        return path

    # ---------- 清理 ----------
    def sweep_expired(self, *, ttl_sec: int = SESSION_TTL_SEC) -> int:
        """清理过期会话目录。"""
        cutoff = time.time() - ttl_sec
        removed = 0
        for entry in self.root.iterdir():
            if not entry.is_dir():
                continue
            meta = entry / "meta.json"
            stale = not meta.is_file()
            if not stale:
                try:
                    data = json.loads(meta.read_text(encoding="utf-8"))
                    stale = float(data.get("updated_at", 0)) < cutoff
                except (OSError, json.JSONDecodeError, ValueError):
                    stale = True
            if stale:
                shutil.rmtree(entry, ignore_errors=True)
                with self._lock:
                    self._sessions.pop(entry.name, None)
                removed += 1
        if removed:
            logger.info("清理 %d 个过期上传会话", removed)
        return removed


def _safe_filename(name: str) -> str:
    """净化文件名：只留文件名本身，扩展名必须在白名单里。"""
    if not name:
        return ""
    base = os.path.basename(name.replace("\\", "/")).strip()
    # 去掉路径分隔符与控制字符
    base = "".join(ch for ch in base if ch.isprintable() and ch not in '/\\:*?"<>|')
    if not base or base in {".", ".."}:
        return ""
    suffix = Path(base).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        return ""
    # 限制长度，避免文件系统报错
    stem = Path(base).stem[:120]
    return f"{stem}{suffix}"


__all__ = [
    "ALLOWED_SUFFIXES",
    "CHUNK_SIZE",
    "ChunkUploadError",
    "ChunkUploadManager",
    "UploadSession",
]
