"""KingClip Web Demo —— FastAPI 后端。

为什么是本地服务而不是纯网页：
识别依赖 FFmpeg 二进制、onnxruntime 和中文字体，浏览器里跑不动。
所以 demo 的形态是「本地起一个服务 + 打开一个页面」，
这也正好是未来 V0.4 SaaS 的最小原型（分析层完全不用改）。
"""

from __future__ import annotations

import mimetypes
import shutil
import threading
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from web.api_v1 import build_router
from web.auth import SESSION_COOKIE, AuthService
from web.bgm import BgmError, extract_audio
from web.db import Database
from web.jobs import ANCHORS, MAX_VIDEOS, JobError, JobManager
from web.retention import RetentionService

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_WEB_ROOT = BASE_DIR.parent / "web_runs"

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".m4v"}
AUDIO_SUFFIXES = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus"}
MAX_FILE_MB = 2048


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


async def _save_upload(upload: UploadFile, target_dir: Path, allowed: set[str]) -> Path:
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
    retention = RetentionService(db, work_root=root)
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

    app = FastAPI(title="KingClip Demo", version="0.2.0", lifespan=lifespan)
    app.state.manager = manager
    app.state.db = db
    app.state.auth = auth
    app.state.retention = retention

    app.include_router(build_router(manager, auth))

    def viewer_id(request: Request) -> str:
        """当前请求者的归属 ID：登录了用 user_id，否则空串（匿名）。"""
        user = auth.resolve_session(request.cookies.get(SESSION_COOKIE))
        return user.id if user is not None else ""

    @app.post("/api/oneclick")
    async def one_click(
        request: Request,
        videos: list[UploadFile] = File(...),
        reference: UploadFile = File(...),
        anchor: str = Form("kills"),
        kill_pre: float = Form(3.0),
        kill_post: float = Form(3.0),
        idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        """一键精剪：原始素材 + 参考视频 → 照着参考风格剪好的成片。

        与 /api/jobs 的区别：jobs 只做粗剪；这里会额外分析参考视频的
        节奏、调色与转场，并套用到成片上。
        """
        from kingclip.oneclick import OneClickError, one_click_refine

        if auth.resolve_session(request.cookies.get(SESSION_COOKIE)) is None:
            raise HTTPException(401, "请先登录后再使用一键精剪")
        if len(videos) > MAX_VIDEOS:
            raise HTTPException(400, f"一次最多 {MAX_VIDEOS} 段视频")
        if anchor not in ANCHORS:
            raise HTTPException(400, f"未知的识别方式: {anchor}")
        if kill_pre < 0 or kill_post < 0 or kill_pre + kill_post <= 0:
            raise HTTPException(400, "左右时长必须大于 0")

        batch = upload_dir / uuid.uuid4().hex[:12]
        batch.mkdir(parents=True, exist_ok=True)
        try:
            video_paths = [await _save_upload(v, batch, VIDEO_SUFFIXES) for v in videos]
            reference_path = await _save_upload(reference, batch, VIDEO_SUFFIXES)
            out_dir = output_dir / f"oneclick_{uuid.uuid4().hex[:12]}"
            result = one_click_refine(
                video_paths,
                reference_path,
                out_dir,
                anchor=anchor,
                kill_pre=kill_pre,
                kill_post=kill_post,
            )
            return JSONResponse(
                {
                    "ok": True,
                    "output": result.output.name,
                    "download_url": f"/api/oneclick/download?dir={out_dir.name}",
                    "video_url": f"/api/oneclick/download?dir={out_dir.name}&inline=1",
                    "duration_sec": round(result.duration, 2),
                    "clip_count": result.clip_count,
                    "reference": result.reference_summary,
                    "applied_look": result.applied_look,
                    "applied_transition": result.applied_transition,
                    "notes": result.notes,
                },
                status_code=200,
            )
        except OneClickError as exc:
            raise HTTPException(400, str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - 兜底成可读错误
            raise HTTPException(500, f"一键精剪失败: {exc}") from exc

    @app.get("/api/oneclick/download")
    def one_click_download(dir: str, inline: int = 0) -> FileResponse:
        """取一键精剪的成片。dir 只能是 output_dir 下的一级目录名。"""
        if not dir or "/" in dir or "\\" in dir or ".." in dir:
            raise HTTPException(400, "参数不合法")
        target_dir = (output_dir / dir).resolve()
        try:
            target_dir.relative_to(output_dir.resolve())
        except ValueError as exc:
            raise HTTPException(400, "参数不合法") from exc
        # 优先给混音版，其次纯画面版
        for name in ("oneclick_mixed.mp4", "oneclick_final.mp4"):
            candidate = target_dir / name
            if candidate.is_file():
                return FileResponse(
                    candidate,
                    media_type="video/mp4",
                    filename=f"kingclip_oneclick_{dir[-6:]}.mp4",
                    content_disposition_type="inline" if inline else "attachment",
                )
        raise HTTPException(404, "成片不存在或已被清理")

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "service": "kingclip-demo"}

    @app.post("/api/jobs")
    async def create_job(
        request: Request,
        videos: list[UploadFile] = File(...),
        bgm_audio: UploadFile | None = File(None),
        bgm_video: UploadFile | None = File(None),
        anchor: str = Form("kills"),
        kill_pre: float = Form(3.0),
        kill_post: float = Form(3.0),
        idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        if len(videos) > MAX_VIDEOS:
            raise HTTPException(400, f"一次最多 {MAX_VIDEOS} 段视频")
        if anchor not in ANCHORS:
            raise HTTPException(400, f"未知的识别方式: {anchor}")
        if kill_pre < 0 or kill_post < 0:
            raise HTTPException(400, "左右时长不能为负")
        if kill_pre + kill_post <= 0:
            raise HTTPException(400, "左右时长之和必须大于 0")

        # 产品规则：登录后才能使用。未登录直接拒绝，不靠前端隐藏按钮。
        if auth.resolve_session(request.cookies.get(SESSION_COOKIE)) is None:
            raise HTTPException(401, "请先登录后再提交剪辑任务")

        key = (idempotency_key or "").strip()
        if len(key) > 128:
            raise HTTPException(400, "提交标识过长")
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
                existing = manager.get_by_submission_key(key)
                if existing is not None:
                    submissions[key] = existing.id
                    return JSONResponse(existing.snapshot(), status_code=202)
                submissions[key] = None
                reserved = True

        batch = upload_dir / uuid.uuid4().hex[:12]
        batch.mkdir(parents=True, exist_ok=True)
        succeeded = False
        try:
            video_paths = [await _save_upload(u, batch, VIDEO_SUFFIXES) for u in videos]

            bgm_path: Path | None = None
            bgm_source = ""
            if bgm_audio is not None and bgm_audio.filename:
                raw = await _save_upload(bgm_audio, batch, AUDIO_SUFFIXES)
                bgm_path = extract_audio(raw, batch / "bgm.m4a")
                bgm_source = "自定义音频"
            elif bgm_video is not None and bgm_video.filename:
                raw = await _save_upload(bgm_video, batch, VIDEO_SUFFIXES)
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
    def get_video(job_id: str, request: Request, edit: int = 0) -> FileResponse:
        job = _owned_job(job_id, request)
        target = _pick_output(job, bool(edit))
        if target is None:
            raise HTTPException(404, "成片还没准备好")
        if not target.exists():
            raise HTTPException(410, "成片文件已被清理")
        return FileResponse(
            target,
            media_type="video/mp4",
            filename=f"kingclip_{job_id}.mp4",
            content_disposition_type="inline",
        )

    @app.get("/api/jobs/{job_id}/sources/{source_id}/video")
    def get_source_video(job_id: str, source_id: str, request: Request) -> FileResponse:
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
        return FileResponse(
            source_path,
            media_type=mimetypes.guess_type(source.filename)[0] or "application/octet-stream",
            filename=source.filename,
            content_disposition_type="inline",
        )

    @app.get("/api/jobs/{job_id}/download")
    def download(job_id: str, request: Request, edit: int = 0) -> FileResponse:
        job = _owned_job(job_id, request)
        target = _pick_output(job, bool(edit))
        if target is None or not target.exists():
            raise HTTPException(404, "成片还没准备好")
        return FileResponse(
            target,
            media_type="video/mp4",
            filename=f"kingclip_{job_id}.mp4",
            content_disposition_type="attachment",
        )

    app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
    return app


app = create_app()
