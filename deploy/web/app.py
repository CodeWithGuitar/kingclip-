"""KingClip Web Demo —— FastAPI 后端。

为什么是本地服务而不是纯网页：
识别依赖 FFmpeg 二进制、onnxruntime 和中文字体，浏览器里跑不动。
所以 demo 的形态是「本地起一个服务 + 打开一个页面」，
这也正好是未来 V0.4 SaaS 的最小原型（分析层完全不用改）。
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import shutil
import threading
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from web.api_v1 import build_router
from web.auth import SESSION_COOKIE, AuthService
from web.bgm import BgmError, extract_audio
from web.chunk_upload import CHUNK_SIZE, SESSION_TTL_SEC, ChunkUploadError, ChunkUploadManager
from web.db import Database
from web.jobs import ANCHORS, MAX_VIDEOS, JobError, JobManager
from web.middleware import (
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    StaticCacheMiddleware,
)
from web.oneclick_jobs import OneClickManager
from web.responses import ranged_file_response
from web.retention import RetentionService

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_WEB_ROOT = Path(os.environ.get("KINGCLIP_DATA_DIR", str(BASE_DIR.parent / "web_runs")))

logger = logging.getLogger("kingclip.upload")

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".m4v", ".webm"}
AUDIO_SUFFIXES = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus"}
MAX_FILE_MB = int(os.environ.get("KINGCLIP_MAX_FILE_MB", "2048"))
# 单次请求的总量上限。线上传输慢，放太大会让手机白等到超时。
# 可用环境变量覆盖，改部署配置不用改代码。
MAX_REQUEST_MB = int(os.environ.get("KINGCLIP_MAX_REQUEST_MB", "8192"))


def _log_upload(
    *,
    request_id: str,
    user_id: str,
    job_id: str,
    files: int,
    bytes_received: int,
    elapsed: float,
    status: int,
    stage: str,
    error: str = "",
) -> None:
    """上传日志：只记数量与状态，绝不记密码、会话令牌或视频内容。

    排查手机上传失败时最需要知道「服务端到底收到多少字节、卡在哪个阶段」，
    这条日志就是为此存在的。
    """
    record = {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "request_id": request_id,
        "user_id": user_id[:8] if user_id else "",
        "job_id": job_id,
        "files": files,
        "bytes_received": bytes_received,
        "elapsed_sec": round(elapsed, 2),
        "status": status,
        "stage": stage,
        "error": error[:200],
    }
    logger.info("upload %s", json.dumps(record, ensure_ascii=False))


def _safe_name(filename: str, allowed: set[str]) -> str:
    """保留原始文件名（用户要能对上号），只用短 uuid 前缀避免同名覆盖。

    只取 basename 并剔除路径分隔符，防止 ../ 之类的路径穿越。
    """
    suffix = Path(filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"不支持的文件类型: {suffix or '未知'}")
    stem = Path(filename or "file").stem
    stem = "".join(ch for ch in stem if ch not in '\\/:*?"<>|').strip()[:40] or "video"
    return f"{uuid.uuid4().hex[:6]}_{stem}{suffix}"


async def _save_upload(
    upload: UploadFile,
    target_dir: Path,
    allowed: set[str],
    *,
    budget: list[int] | None = None,
) -> Path:
    """把上传流式写盘。budget 是 [已用字节, 上限] 的可变引用，用于跨文件累计总量。

    边写边累计，超限立刻中止——等全部落盘再校验会把磁盘写满。
    """
    name = _safe_name(upload.filename or "", allowed)
    target = target_dir / name
    size = 0
    with target.open("wb") as fh:
        while chunk := await upload.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_FILE_MB * 1024 * 1024:
                fh.close()
                target.unlink(missing_ok=True)
                raise HTTPException(413, f"单个文件超过 {MAX_FILE_MB}MB")
            if budget is not None:
                budget[0] += len(chunk)
                if budget[0] > budget[1]:
                    fh.close()
                    target.unlink(missing_ok=True)
                    raise HTTPException(
                        413, "本次素材总量超过服务器可处理范围，请减少素材后再试"
                    )
            fh.write(chunk)
    if size == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(400, "上传的文件是空的")
    return target


def create_app(web_root: Path | None = None) -> FastAPI:
    root = Path(web_root) if web_root else DEFAULT_WEB_ROOT
    upload_dir = root / "uploads"
    output_dir = root / "jobs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    db = Database(root / "kingclip.db")
    manager = JobManager(output_dir, db=db)
    auth = AuthService(db)
    chunk_manager = ChunkUploadManager(
        root, max_file_bytes=MAX_FILE_MB * 1024 * 1024
    )
    retention = RetentionService(
        db, work_root=root, upload_manager=chunk_manager, upload_ttl_sec=SESSION_TTL_SEC
    )
    oneclick_manager = OneClickManager(db, root / "oneclick")
    # 键必须带 user_id 前缀：提交标识由客户端生成，全局不唯一。
    # 不加前缀会让用户 B 用相同 key 拿到用户 A 的任务快照。
    submissions: dict[str, str | None] = {}
    submissions_lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # 启动时先清一次，再交给后台线程按周期跑。
        retention.start_background()
        try:
            yield
        finally:
            retention.stop_background()
            manager.shutdown()
            oneclick_manager.shutdown()

    app = FastAPI(title="KingClip Demo", version="0.2.0", lifespan=lifespan)
    # 是否信任 X-Forwarded-For：只有真的在反向代理后面才该开。
    # 开着会让任何人伪造 IP 绕过频率限制。
    app.state.trust_proxy = os.environ.get("KINGCLIP_TRUST_PROXY", "1") == "1"
    rate_limit_on = os.environ.get("KINGCLIP_RATE_LIMIT", "1") != "0"
    # 中间件按添加顺序的逆序执行：先加的后执行。
    # 安全头要在最外层，所以最后添加。
    app.add_middleware(RateLimitMiddleware, enabled=rate_limit_on)
    app.add_middleware(StaticCacheMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.state.manager = manager
    app.state.db = db
    app.state.auth = auth
    app.state.retention = retention
    app.state.oneclick = oneclick_manager
    app.state.chunk = chunk_manager

    app.include_router(build_router(manager, auth))

    def viewer_id(request: Request) -> str:
        """当前请求者的归属 ID：登录了用 user_id，否则空串（匿名）。"""
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        return user.id if user is not None else ""

    def attach_upload_session(
        session_id: str, user_id: str, target_dir: Path, budget: list[int], prefix: str = ""
    ) -> Path:
        """Attach a verified upload to a job without duplicating disk usage."""
        try:
            session = chunk_manager.get(session_id, user_id)
            source = chunk_manager.merged_path(session_id=session_id, user_id=user_id)
        except ChunkUploadError as exc:
            raise HTTPException(400, str(exc)) from exc
        budget[0] += source.stat().st_size
        if budget[0] > budget[1]:
            raise HTTPException(413, "本次素材总量超过服务器可处理范围，请减少素材后再试")
        target = target_dir / f"{prefix}{session_id}_{session.filename}"
        try:
            return chunk_manager.attach(
                session_id=session_id, user_id=user_id, destination=target
            )
        except ChunkUploadError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/oneclick", status_code=202)
    async def one_click(
        request: Request,
        videos: list[UploadFile] = File(default=[]),
        reference: UploadFile | None = File(None),
        music: UploadFile | None = File(None),
        video_sessions: str = Form(""),
        reference_session: str = Form(""),
        music_session: str = Form(""),
        music_mode: str = Form("none"),
        anchor: str = Form("kills"),
        kill_pre: float = Form(3.0),
        kill_post: float = Form(3.0),
        idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        """一键精剪第一步：只收文件，立刻返回任务 ID。

        不在这里做分析或渲染——那样手机会一直等，必然超时。
        后台线程接手后，前端通过 /api/oneclick/{id} 轮询真实阶段。
        """
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录后再使用一键精剪")
        if anchor not in ANCHORS:
            raise HTTPException(400, f"未知的识别方式: {anchor}")
        if kill_pre < 0 or kill_post < 0 or kill_pre + kill_post <= 0:
            raise HTTPException(400, "左右时长必须大于 0")
        if music_mode not in ("reference", "custom", "none"):
            raise HTTPException(400, "背景音乐选择不正确")
        music_session = (music_session or "").strip()
        has_direct_music = music is not None and bool(music.filename)
        if has_direct_music and music_session:
            raise HTTPException(400, "自定义音乐只需上传一次")
        if music_mode == "custom" and not (has_direct_music or music_session):
            raise HTTPException(400, "请选择要使用的自定义音乐")
        if music_mode != "custom" and (has_direct_music or music_session):
            raise HTTPException(400, "当前音乐模式不接受自定义音乐文件")

        # 两种入参：直接 multipart，或先分片上传再传会话 ID
        session_ids = [s for s in (video_sessions or "").split(",") if s.strip()]
        if not videos and not session_ids:
            raise HTTPException(400, "没有上传任何视频")
        if not reference and not reference_session:
            raise HTTPException(400, "没有上传参考视频")
        if len(videos) + len(session_ids) > MAX_VIDEOS:
            raise HTTPException(400, f"一次最多 {MAX_VIDEOS} 段视频")

        key = (idempotency_key or "").strip()
        if len(key) > 128:
            raise HTTPException(400, "提交标识过长")
        if key:
            existing = oneclick_manager.get_by_submission_key(user.id, key)
            if existing is not None:
                # 重复提交不重复建任务，直接返回已有任务
                return JSONResponse(existing.snapshot(), status_code=202)

        request_id = uuid.uuid4().hex[:12]
        # 目录名必须与任务 id 同前缀，否则 retention 的 glob 永远匹配不到，
        # 上传的原片会永久残留在磁盘上。
        job_id_hint = uuid.uuid4().hex[:12]
        batch = upload_dir / job_id_hint
        batch.mkdir(parents=True, exist_ok=True)
        started = time.time()
        total_bytes = 0
        try:
            budget = [0, MAX_REQUEST_MB * 1024 * 1024]
            video_paths = [
                await _save_upload(item, batch, VIDEO_SUFFIXES, budget=budget)
                for item in videos
            ]
            # 分片上传的文件：拷进本任务目录，避免依赖会话目录的清理时机
            for sid in session_ids:
                video_paths.append(attach_upload_session(sid, user.id, batch, budget))
            if reference is not None:
                reference_path = await _save_upload(
                    reference, batch, VIDEO_SUFFIXES, budget=budget
                )
            else:
                reference_path = attach_upload_session(
                    reference_session, user.id, batch, budget, prefix="reference_"
                )

            music_path = None
            if music_mode == "custom":
                if has_direct_music:
                    music_path = await _save_upload(
                        music, batch, AUDIO_SUFFIXES, budget=budget
                    )
                else:
                    music_path = attach_upload_session(
                        music_session, user.id, batch, budget, prefix="music_"
                    )
                if music_path.suffix.lower() not in AUDIO_SUFFIXES:
                    raise HTTPException(400, "自定义音乐格式不支持，请使用 MP3、M4A、AAC、WAV、FLAC 或 OGG")

            total_bytes = budget[0]

            job = oneclick_manager.submit(
                user_id=user.id,
                job_id=job_id_hint,
                video_paths=video_paths,
                reference_path=reference_path,
                anchor=anchor,
                kill_pre=kill_pre,
                kill_post=kill_post,
                music_mode=music_mode,
                music_path=music_path,
                music_name=music_path.name if music_path else "",
                submission_key=key,
                total_bytes=total_bytes,
            )
            _log_upload(
                request_id=request_id,
                user_id=user.id,
                job_id=job.id,
                files=len(video_paths) + 1 + (1 if music_path else 0),
                bytes_received=total_bytes,
                elapsed=time.time() - started,
                status=202,
                stage="uploaded",
            )
            return JSONResponse(job.snapshot(), status_code=202)
        except HTTPException as exc:
            _log_upload(
                request_id=request_id,
                user_id=user.id,
                job_id="",
                files=len(videos) + 1,
                bytes_received=total_bytes,
                elapsed=time.time() - started,
                status=exc.status_code,
                stage="upload",
                error=str(exc.detail),
            )
            shutil.rmtree(batch, ignore_errors=True)
            raise
        except Exception as exc:  # noqa: BLE001
            _log_upload(
                request_id=request_id,
                user_id=user.id,
                job_id="",
                files=len(videos) + 1,
                bytes_received=total_bytes,
                elapsed=time.time() - started,
                status=500,
                stage="upload",
                error=f"{type(exc).__name__}: {exc}",
            )
            shutil.rmtree(batch, ignore_errors=True)
            raise

    @app.get("/api/oneclick")
    def one_click_list(request: Request, limit: int = 20) -> dict:
        """当前用户的一键精剪任务列表（刷新页面后仍可查看）。"""
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录")
        jobs = oneclick_manager.list_for_user(user.id, limit=limit)
        return {"jobs": [job.snapshot() for job in jobs]}

    @app.get("/api/oneclick/{job_id}")
    def one_click_status(job_id: str, request: Request) -> dict:
        """任务状态与真实阶段进度。"""
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录")
        job = oneclick_manager.get(job_id)
        if job is None or job.user_id != user.id:
            raise HTTPException(404, "任务不存在")
        return job.snapshot()

    def _oneclick_output(job_id: str, request: Request):
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录")
        job = oneclick_manager.get(job_id)
        if job is None or job.user_id != user.id:
            raise HTTPException(404, "任务不存在")
        if job.status != "done":
            raise HTTPException(409, "成片还没准备好")
        for name in ("oneclick_mixed.mp4", "oneclick_final.mp4"):
            candidate = Path(job.work_dir) / name
            if candidate.is_file():
                return candidate
        raise HTTPException(410, "成片文件已被清理")

    @app.get("/api/oneclick/{job_id}/video")
    def one_click_video(job_id: str, request: Request) -> Response:
        return ranged_file_response(
            _oneclick_output(job_id, request), request,
            media_type="video/mp4",
            filename=f"kingclip_oneclick_{job_id}.mp4",
            disposition="inline",
        )

    @app.get("/api/oneclick/{job_id}/download")
    def one_click_download(job_id: str, request: Request) -> Response:
        return ranged_file_response(
            _oneclick_output(job_id, request), request,
            media_type="video/mp4",
            filename=f"kingclip_oneclick_{job_id}.mp4",
            disposition="attachment",
        )

    # ---------- 分片上传：大文件不再要求用户压缩 ----------
    @app.post("/api/upload/start")
    def upload_start(request: Request, body: dict) -> dict:
        """创建上传会话。客户端据此决定切多少片。"""
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录后再上传")
        try:
            session = chunk_manager.start(
                user_id=user.id,
                filename=str(body.get("filename") or ""),
                total_size=int(body.get("total_size") or 0),
                chunk_size=int(body.get("chunk_size") or 0) or CHUNK_SIZE,
            )
        except (ChunkUploadError, ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc
        return session.snapshot()

    @app.post("/api/upload/{session_id}/chunk/{index}")
    async def upload_chunk(
        session_id: str, index: int, request: Request
    ) -> dict:
        """收一个分片。重复传同一片是幂等的，方便客户端重试。"""
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录后再上传")
        try:
            expected = chunk_manager.expected_chunk_size(session_id, user.id, index)
        except ChunkUploadError as exc:
            raise HTTPException(400, str(exc)) from exc
        raw_length = request.headers.get("content-length")
        if raw_length:
            try:
                if int(raw_length) != expected:
                    raise HTTPException(400, "文件传输不完整，请重试")
            except ValueError as exc:
                raise HTTPException(400, "上传请求格式不正确") from exc
        # Bound memory per request; never buffer an unbounded request body.
        data = bytearray()
        async for block in request.stream():
            if not block:
                continue
            if len(data) + len(block) > expected:
                raise HTTPException(413, "文件传输异常，请重试")
            data.extend(block)
        if len(data) != expected:
            raise HTTPException(400, "文件没有完整送达，请重试")
        try:
            return chunk_manager.put_chunk(
                session_id=session_id,
                user_id=user.id,
                index=index,
                data=bytes(data),
                expected_sha256=request.headers.get("x-chunk-sha256", ""),
            )
        except ChunkUploadError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/upload/{session_id}")
    def upload_status(session_id: str, request: Request) -> dict:
        """查已收到哪些分片——断线后据此续传。"""
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录")
        try:
            return chunk_manager.get(session_id, user.id).snapshot()
        except ChunkUploadError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/upload/{session_id}/complete")
    def upload_complete(session_id: str, request: Request) -> dict:
        """合并分片并校验总大小。"""
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录")
        try:
            path = chunk_manager.complete(session_id=session_id, user_id=user.id)
        except ChunkUploadError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {
            "session_id": session_id,
            "filename": path.name,
            "size": path.stat().st_size,
            "ready": True,
        }

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "service": "kingclip-demo"}

    @app.post("/api/jobs")
    async def create_job(
        request: Request,
        videos: list[UploadFile] = File(default=[]),
        bgm_audio: UploadFile | None = File(None),
        bgm_video: UploadFile | None = File(None),
        video_sessions: str = Form(""),
        bgm_audio_session: str = Form(""),
        bgm_video_session: str = Form(""),
        anchor: str = Form("kills"),
        kill_pre: float = Form(3.0),
        kill_post: float = Form(3.0),
        idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        video_session_ids = [
            sid.strip() for sid in (video_sessions or "").split(",") if sid.strip()
        ]
        if len(videos) + len(video_session_ids) > MAX_VIDEOS:
            raise HTTPException(400, f"一次最多 {MAX_VIDEOS} 段视频")
        if not videos and not video_session_ids:
            raise HTTPException(400, "没有上传任何视频")
        if (
            (bgm_audio_session and bgm_video_session)
            or (bgm_audio_session and bgm_audio is not None and bgm_audio.filename)
            or (bgm_video_session and bgm_video is not None and bgm_video.filename)
        ):
            raise HTTPException(400, "背景音乐只能选择一种上传方式")
        if anchor not in ANCHORS:
            raise HTTPException(400, f"未知的识别方式: {anchor}")
        if kill_pre < 0 or kill_post < 0:
            raise HTTPException(400, "左右时长不能为负")
        if kill_pre + kill_post <= 0:
            raise HTTPException(400, "左右时长之和必须大于 0")

        # 产品规则：登录后才能使用。未登录直接拒绝，不靠前端隐藏按钮。
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录后再提交剪辑任务")

        raw_key = (idempotency_key or "").strip()
        if len(raw_key) > 128:
            raise HTTPException(400, "提交标识过长")
        # 内存里的去重字典同样按用户隔离
        key = f"{user.id}:{raw_key}" if raw_key else ""
        reserved = False
        if key:
            with submissions_lock:
                if key in submissions:
                    job_id = submissions[key]
                    if job_id is None:
                        raise HTTPException(409, "相同提交仍在处理中，请稍后重试")
                    existing = manager.get(job_id)
                    if existing is not None:
                        return JSONResponse(existing.snapshot(), status_code=202)
                    submissions.pop(key, None)
                existing = manager.get_by_submission_key(raw_key, user.id)
                if existing is not None:
                    submissions[key] = existing.id
                    return JSONResponse(existing.snapshot(), status_code=202)
                submissions[key] = None
                reserved = True

        batch = upload_dir / uuid.uuid4().hex[:12]
        batch.mkdir(parents=True, exist_ok=True)
        succeeded = False
        try:
            budget = [0, MAX_REQUEST_MB * 1024 * 1024]
            video_paths = [
                await _save_upload(u, batch, VIDEO_SUFFIXES, budget=budget)
                for u in videos
            ]
            # 大文件先通过分片接口传完；这里仅把已合并的文件接入原剪辑流程。
            # 单片大小受 ChunkUploadManager 的 2GB 上限保护，不受单次 HTTP 请求上限影响。
            for sid in video_session_ids:
                video_paths.append(attach_upload_session(sid, user.id, batch, budget))

            bgm_path: Path | None = None
            bgm_source = ""
            if bgm_audio_session:
                raw = attach_upload_session(
                    bgm_audio_session, user.id, batch, budget, prefix="bgm_"
                )
                bgm_path = extract_audio(raw, batch / "bgm.m4a")
                bgm_source = "自定义音频"
            elif bgm_video_session:
                raw = attach_upload_session(
                    bgm_video_session, user.id, batch, budget, prefix="bgm_"
                )
                bgm_path = extract_audio(raw, batch / "bgm.m4a")
                bgm_source = "从参考视频提取"
            elif bgm_audio is not None and bgm_audio.filename:
                raw = await _save_upload(bgm_audio, batch, AUDIO_SUFFIXES, budget=budget)
                bgm_path = extract_audio(raw, batch / "bgm.m4a")
                bgm_source = "自定义音频"
            elif bgm_video is not None and bgm_video.filename:
                raw = await _save_upload(bgm_video, batch, VIDEO_SUFFIXES, budget=budget)
                bgm_path = extract_audio(raw, batch / "bgm.m4a")
                bgm_source = "从参考视频提取"

            job = manager.submit(
                video_paths, bgm_path, bgm_source,
                anchor=anchor, kill_pre=kill_pre, kill_post=kill_post,
                submission_key=key,
                user_id=viewer_id(request),
            )
            succeeded = True
            if reserved:
                with submissions_lock:
                    submissions[key] = job.id
            return JSONResponse(job.snapshot(), status_code=202)
        except (JobError, BgmError) as exc:
            shutil.rmtree(batch, ignore_errors=True)
            raise HTTPException(400, str(exc)) from exc
        except HTTPException:
            shutil.rmtree(batch, ignore_errors=True)
            raise
        except Exception:
            shutil.rmtree(batch, ignore_errors=True)
            raise
        finally:
            if reserved and not succeeded:
                with submissions_lock:
                    submissions.pop(key, None)

    def _owned_job(job_id: str, request: Request):
        """取任务并校验归属。未登录或不属于自己的任务一律 404，不泄露存在性。"""
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            raise HTTPException(401, "请先登录")
        job = manager.get(job_id)
        if job is None or (job.user_id or "") != user.id:
            raise HTTPException(404, "任务不存在")
        return job

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, request: Request) -> dict:
        return _owned_job(job_id, request).snapshot()

    def _pick_output(job, edit: bool) -> Path | None:
        """edit=1 时优先返回精剪成片，没有就退回自动粗剪成片。"""
        if edit and job.work_dir is not None:
            candidate = job.work_dir / "edit_final.mp4"
            if candidate.is_file():
                return candidate
        return job.output_path

    @app.get("/api/jobs/{job_id}/video")
    def get_video(job_id: str, request: Request, edit: int = 0) -> Response:
        job = _owned_job(job_id, request)
        target = _pick_output(job, bool(edit))
        if target is None:
            raise HTTPException(404, "成片还没准备好")
        if not target.exists():
            raise HTTPException(410, "成片文件已被清理")
        return ranged_file_response(
            target, request, media_type="video/mp4",
            filename=f"kingclip_{job_id}.mp4", disposition="inline",
        )

    @app.get("/api/jobs/{job_id}/sources/{source_id}/video")
    def get_source_video(job_id: str, source_id: str, request: Request) -> Response:
        job = _owned_job(job_id, request)
        if job.status != "done":
            raise HTTPException(404, "原始素材不可用")
        source_index = next(
            (index for index, source in enumerate(job.sources)
             if source.source_id == source_id),
            None,
        )
        if source_index is None or source_index >= len(job.source_paths):
            raise HTTPException(404, "原始素材不存在")

        source_path = job.source_paths[source_index].resolve()
        try:
            source_path.relative_to(upload_dir.resolve())
        except ValueError as exc:
            raise HTTPException(404, "原始素材不可用") from exc
        if not source_path.is_file():
            raise HTTPException(410, "原始素材已不可用")
        source = job.sources[source_index]
        return ranged_file_response(
            source_path, request,
            media_type=mimetypes.guess_type(source.filename)[0] or "application/octet-stream",
            filename=source.filename, disposition="inline",
        )

    @app.get("/api/jobs/{job_id}/download")
    def download(job_id: str, request: Request, edit: int = 0) -> Response:
        job = _owned_job(job_id, request)
        target = _pick_output(job, bool(edit))
        if target is None or not target.exists():
            raise HTTPException(404, "成片还没准备好")
        return ranged_file_response(
            target, request, media_type="video/mp4",
            filename=f"kingclip_{job_id}.mp4", disposition="attachment",
        )

    app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
    return app


app = create_app()
