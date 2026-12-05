"""Durable resumable media uploads.

The browser presents one ordinary upload experience. The filesystem is the
source of truth: parts become visible only after an atomic write, integrity
check and rename. Session state therefore survives process restarts and can
be shared by workers that use the same KINGCLIP_DATA_DIR.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


CHUNK_SIZE = _env_int("KINGCLIP_UPLOAD_CHUNK_MB", 8, 1, 16) * 1024 * 1024
SESSION_TTL_SEC = _env_int("KINGCLIP_UPLOAD_TTL_HOURS", 24, 1, 168) * 3600
DEFAULT_MAX_FILE_BYTES = 2048 * 1024 * 1024
MIN_CHUNK_SIZE = 256 * 1024
MAX_CHUNK_SIZE = 16 * 1024 * 1024
ALLOWED_SUFFIXES = {
    ".mp4", ".mov", ".mkv", ".avi", ".flv", ".m4v", ".webm",
    ".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus",
}


class ChunkUploadError(RuntimeError):
    """An upload failure that is safe to show to the user."""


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
    final_sha256: str = ""

    @property
    def total_chunks(self) -> int:
        return (
            (self.total_size + self.chunk_size - 1) // self.chunk_size
            if self.total_size > 0 else 0
        )

    @property
    def received_bytes(self) -> int:
        if self.final_path:
            return self.total_size
        return sum(
            min(self.chunk_size, self.total_size - index * self.chunk_size)
            for index in self.received
        )

    def snapshot(self) -> dict:
        complete = bool(self.final_path) or (
            self.total_chunks > 0 and len(self.received) == self.total_chunks
        )
        return {
            "session_id": self.id,
            "filename": self.filename,
            "total_size": self.total_size,
            "chunk_size": self.chunk_size,
            "total_chunks": self.total_chunks,
            "received_chunks": sorted(self.received),
            "received_count": self.total_chunks if self.final_path else len(self.received),
            "received_bytes": self.received_bytes,
            "complete": complete,
        }


class ChunkUploadManager:
    """Filesystem-backed sessions with atomic writes and restart-safe state."""

    def __init__(
        self,
        work_root: Path,
        *,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        max_total_bytes: int = 0,
    ) -> None:
        self.work_root = Path(work_root).resolve()
        self.root = self.work_root / "chunks"
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_file_bytes = int(max_file_bytes)
        self.max_total_bytes = int(max_total_bytes)

    def _session_dir(self, session_id: str) -> Path:
        # Also accept 16-char IDs produced by the previous uploader.
        if not re.fullmatch(r"[a-fA-F0-9]{16,32}", session_id or ""):
            raise ChunkUploadError("上传会话标识不合法")
        path = self.root / session_id
        try:
            path.resolve().relative_to(self.root.resolve())
        except ValueError as exc:
            raise ChunkUploadError("上传会话标识不合法") from exc
        return path

    def _save_meta(self, session: UploadSession) -> None:
        target = self._session_dir(session.id) / "meta.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 2,
            "id": session.id,
            "user_id": session.user_id,
            "filename": session.filename,
            "total_size": session.total_size,
            "chunk_size": session.chunk_size,
            "created_at": session.created_at,
            "updated_at": session.updated_at,
            "final_path": session.final_path,
            "final_sha256": session.final_sha256,
        }
        temporary = target.with_name(f".meta-{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def _load_meta(self, session_id: str) -> UploadSession | None:
        directory = self._session_dir(session_id)
        target = directory / "meta.json"
        if not target.is_file():
            return None
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if data.get("id") != session_id:
                return None
            filename = _safe_filename(str(data.get("filename") or ""))
            total_size = int(data.get("total_size", 0))
            chunk_size = int(data.get("chunk_size", CHUNK_SIZE))
            if (
                not filename
                or total_size <= 0
                or total_size > self.max_file_bytes
                or chunk_size < MIN_CHUNK_SIZE
                or chunk_size > MAX_CHUNK_SIZE
            ):
                return None
            final_path = str(data.get("final_path") or "")
            if final_path:
                Path(final_path).resolve().relative_to(directory.resolve())
            return UploadSession(
                id=session_id,
                user_id=str(data.get("user_id") or ""),
                filename=filename,
                total_size=total_size,
                chunk_size=chunk_size,
                created_at=float(data.get("created_at", time.time())),
                updated_at=float(data.get("updated_at", time.time())),
                final_path=final_path,
                final_sha256=str(data.get("final_sha256") or ""),
            )
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            return None

    def _expected_size(self, session: UploadSession, index: int) -> int:
        if index < 0 or index >= session.total_chunks:
            raise ChunkUploadError(
                f"分片序号 {index} 超出范围（0~{session.total_chunks - 1}）"
            )
        return min(session.chunk_size, session.total_size - index * session.chunk_size)

    def expected_chunk_size(self, session_id: str, user_id: str, index: int) -> int:
        return self._expected_size(self.get(session_id, user_id), index)

    def _chunk_path(self, session: UploadSession, index: int) -> Path:
        return self._session_dir(session.id) / f"{index:08d}.chunk"

    def _existing_chunk_path(self, session: UploadSession, index: int) -> Path:
        current = self._chunk_path(session, index)
        if current.is_file():
            return current
        # Preserve incomplete old sessions that used plain numeric filenames.
        legacy = self._session_dir(session.id) / str(index)
        return legacy if legacy.is_file() else current

    def _scan_received(self, session: UploadSession) -> set[int]:
        directory = self._session_dir(session.id)
        received: set[int] = set()
        for candidate in directory.iterdir():
            if not candidate.is_file():
                continue
            name = candidate.name
            raw = name[:-6] if name.endswith(".chunk") else name
            if not raw.isdigit():
                continue
            index = int(raw)
            if 0 <= index < session.total_chunks:
                try:
                    if candidate.stat().st_size == self._expected_size(session, index):
                        received.add(index)
                except OSError:
                    continue
        if session.final_path:
            final = Path(session.final_path)
            if final.is_file() and final.stat().st_size == session.total_size:
                return set(range(session.total_chunks))
        return received

    def start(
        self,
        *,
        user_id: str,
        filename: str,
        total_size: int,
        chunk_size: int = CHUNK_SIZE,
    ) -> UploadSession:
        safe_name = _safe_filename(filename)
        if not safe_name:
            raise ChunkUploadError("文件名不合法或格式不支持")
        if not user_id:
            raise ChunkUploadError("请先登录后再上传")
        if total_size <= 0:
            raise ChunkUploadError("文件大小必须大于 0")
        if total_size > self.max_file_bytes:
            raise ChunkUploadError("文件超出当前服务端可处理范围")
        if chunk_size < MIN_CHUNK_SIZE or chunk_size > MAX_CHUNK_SIZE:
            raise ChunkUploadError("无法处理该文件，请重新选择后再试")

        session_id = uuid.uuid4().hex
        session = UploadSession(
            id=session_id,
            user_id=user_id,
            filename=safe_name,
            total_size=int(total_size),
            chunk_size=int(chunk_size),
        )
        self._session_dir(session_id).mkdir(parents=True, exist_ok=False)
        self._save_meta(session)
        return session

    def get(self, session_id: str, user_id: str) -> UploadSession:
        session = self._load_meta(session_id)
        if session is None or not user_id or session.user_id != user_id:
            raise ChunkUploadError("上传记录不存在或已过期，请重新选择文件")
        if time.time() - session.updated_at > SESSION_TTL_SEC:
            raise ChunkUploadError("上传记录已过期，请重新选择文件")
        if session.final_path:
            final = Path(session.final_path)
            if not final.is_file() or final.stat().st_size != session.total_size:
                raise ChunkUploadError("上传文件暂时不可用，请重新选择文件")
        session.received = self._scan_received(session)
        return session

    def put_chunk(
        self,
        *,
        session_id: str,
        user_id: str,
        index: int,
        data: bytes,
        expected_sha256: str = "",
    ) -> dict:
        session = self.get(session_id, user_id)
        if session.final_path:
            raise ChunkUploadError("文件已经上传完成")
        expected_size = self._expected_size(session, index)
        if len(data) != expected_size:
            raise ChunkUploadError("文件没有完整送达，请重试")
        digest = hashlib.sha256(data).hexdigest()
        if expected_sha256 and digest.lower() != expected_sha256.strip().lower():
            raise ChunkUploadError("文件校验未通过，请重试")

        target = self._chunk_path(session, index)
        temporary = target.with_name(f".{index}-{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

        session.updated_at = time.time()
        self._save_meta(session)
        return self.get(session_id, user_id).snapshot()

    def complete(self, *, session_id: str, user_id: str) -> Path:
        session = self.get(session_id, user_id)
        directory = self._session_dir(session.id)
        if session.final_path:
            return Path(session.final_path)

        missing = [
            index for index in range(session.total_chunks)
            if index not in session.received
        ]
        if missing:
            raise ChunkUploadError(
                f"文件还没有完整传到服务器，请重试（剩余 {len(missing)} 个数据块）"
            )

        merged = directory / f"merged{Path(session.filename).suffix}"
        temporary = directory / f".merge-{uuid.uuid4().hex}.tmp"
        written = 0
        digest = hashlib.sha256()
        try:
            with temporary.open("xb") as output:
                for index in range(session.total_chunks):
                    part = self._existing_chunk_path(session, index)
                    expected = self._expected_size(session, index)
                    if not part.is_file() or part.stat().st_size != expected:
                        raise ChunkUploadError("文件校验未通过，请重新上传")
                    with part.open("rb") as source:
                        while block := source.read(1024 * 1024):
                            output.write(block)
                            digest.update(block)
                            written += len(block)
                output.flush()
                os.fsync(output.fileno())
            if written != session.total_size:
                raise ChunkUploadError("文件校验未通过，请重新上传")

            os.replace(temporary, merged)
            session.final_path = str(merged.resolve())
            session.final_sha256 = digest.hexdigest()
            session.updated_at = time.time()
            self._save_meta(session)

            # Persist the final path first; cleanup can safely follow a restart.
            for index in range(session.total_chunks):
                self._chunk_path(session, index).unlink(missing_ok=True)
                (directory / str(index)).unlink(missing_ok=True)
            logger.info(
                "upload complete session=%s bytes=%d sha256=%s",
                session.id, written, session.final_sha256,
            )
            return merged
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

    def merged_path(self, *, session_id: str, user_id: str) -> Path:
        session = self.get(session_id, user_id)
        if not session.final_path:
            raise ChunkUploadError("文件尚未准备好，请稍后重试")
        path = Path(session.final_path).resolve()
        try:
            path.relative_to(self._session_dir(session.id).resolve())
        except ValueError as exc:
            raise ChunkUploadError("上传文件路径校验失败") from exc
        if not path.is_file() or path.stat().st_size != session.total_size:
            raise ChunkUploadError("上传文件暂时不可用，请重新选择文件")
        return path

    def attach(
        self,
        *,
        session_id: str,
        user_id: str,
        destination: Path,
    ) -> Path:
        """Attach a verified file to a job with a hard link where possible."""
        session = self.get(session_id, user_id)
        source = self.merged_path(session_id=session_id, user_id=user_id)
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if (
                target.is_file()
                and target.stat().st_size == session.total_size
                and _sha256_file(target) == session.final_sha256
            ):
                return target
            raise ChunkUploadError("素材关联失败，请重新提交")
        try:
            os.link(source, target)
            return target
        except FileExistsError:
            raise ChunkUploadError("素材关联失败，请重试") from None
        except OSError:
            temporary = target.with_name(f".{target.name}-{uuid.uuid4().hex}.tmp")
            try:
                with source.open("rb") as src, temporary.open("xb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                    dst.flush()
                    os.fsync(dst.fileno())
                if (
                    temporary.stat().st_size != session.total_size
                    or (session.final_sha256 and _sha256_file(temporary) != session.final_sha256)
                ):
                    raise ChunkUploadError("素材校验失败，请重新提交")
                os.replace(temporary, target)
                return target
            finally:
                temporary.unlink(missing_ok=True)

    def sweep_expired(self, *, ttl_sec: int = SESSION_TTL_SEC) -> int:
        cutoff = time.time() - ttl_sec
        removed = 0
        for entry in self.root.iterdir():
            if not entry.is_dir():
                continue
            meta = entry / "meta.json"
            stale = not meta.is_file()
            if not stale:
                try:
                    payload = json.loads(meta.read_text(encoding="utf-8"))
                    stale = float(payload.get("updated_at", 0)) < cutoff
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    stale = True
            if stale:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        if removed:
            logger.info("removed %d expired upload sessions", removed)
        return removed


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _safe_filename(name: str) -> str:
    if not name:
        return ""
    base = os.path.basename(name.replace("\\", "/")).strip()
    base = "".join(ch for ch in base if ch.isprintable() and ch not in '/\\:*?"<>|')
    if not base or base in {".", ".."}:
        return ""
    suffix = Path(base).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        return ""
    stem = Path(base).stem[:120].strip() or "media"
    return f"{stem}{suffix}"


__all__ = [
    "ALLOWED_SUFFIXES",
    "CHUNK_SIZE",
    "ChunkUploadError",
    "ChunkUploadManager",
    "UploadSession",
]
