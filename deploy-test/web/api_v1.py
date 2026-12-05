"""V1 API：认证、用户、项目、任务历史。

设计原则：
1. 旧接口（/api/jobs 等）保持完全不变，避免破坏已验证的自动剪辑流程。
   新能力全部走 /api/v1/*，前端可以渐进迁移。
2. 任何查询都带 user_id 过滤，不存在"忘了加 where 条件"就泄露别人数据的可能。
3. 未登录时，任务归属匿名用户（user_id 为空串），这样原有本地流程不需要登录也能用。
   登录后提交的任务才绑定用户。这个设计让"加登录"不会变成"必须登录"。
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Header, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field

from web.auth import SESSION_COOKIE, AuthError, AuthService
from web.jobs import JobError, JobManager
from web.middleware import safe_redirect_path


class RegisterBody(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(default="", max_length=60)


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class ProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class TimelineClipBody(BaseModel):
    clip_id: str = Field(default="", max_length=120)
    source_id: str = Field(default="", max_length=40)
    start: float = 0.0
    end: float = 0.0
    speed: float = 1.0
    look: str = "original"
    transition: str = "none"


class RenderBody(BaseModel):
    clips: list[TimelineClipBody] = Field(min_length=1, max_length=200)


def _user_payload(user) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "provider": user.provider,
        "member_until": user.member_until,
        "is_member": user.is_member,
    }


def build_router(manager: JobManager, auth: AuthService) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    db = auth.db

    def current_user(request: Request):
        return auth.resolve_session(request.cookies.get(SESSION_COOKIE))

    def require_user(request: Request):
        user = current_user(request)
        if user is None:
            raise HTTPException(401, "请先登录")
        return user

    # ---------- 认证 ----------
    @router.get("/auth/providers")
    def providers() -> dict:
        return {"providers": auth.list_providers()}

    @router.post("/auth/register")
    def register(body: RegisterBody, response: Response) -> dict:
        try:
            user = auth.register(body.username, body.password, body.display_name)
        except AuthError as exc:
            raise HTTPException(400, str(exc)) from exc
        token, expires_at = auth.create_session(user.id)
        _set_cookie(response, token)
        return {"user": _user_payload(user), "expires_at": expires_at}

    @router.post("/auth/login")
    def login(body: LoginBody, response: Response) -> dict:
        try:
            user = auth.authenticate(body.username, body.password)
        except AuthError as exc:
            raise HTTPException(401, str(exc)) from exc
        token, expires_at = auth.create_session(user.id)
        _set_cookie(response, token)
        return {"user": _user_payload(user), "expires_at": expires_at}

    @router.post("/auth/logout")
    def logout(request: Request, response: Response) -> dict:
        auth.revoke_session(request.cookies.get(SESSION_COOKIE))
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"ok": True}

    @router.get("/auth/{provider}/authorize")
    def authorize(provider: str, redirect_to: str = "/") -> dict:
        try:
            url, _state, _verifier = auth.begin_oauth(provider, redirect_to)
        except AuthError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"authorize_url": url}

    @router.get("/auth/{provider}/callback")
    def callback(provider: str, state: str = "", code: str = "") -> Response:
        from fastapi.responses import RedirectResponse

        try:
            context = auth.consume_oauth_state(state)
            if context["provider"] != provider:
                raise AuthError("登录来源不匹配")
            _user, token = auth.exchange_code(provider, code, context["code_verifier"])
        except AuthError as exc:
            raise HTTPException(400, str(exc)) from exc
        # 用 safe_redirect_path：startswith("/") 会放过 //evil.com 这种协议相对 URL
        target = safe_redirect_path(context.get("redirect_to") or "/")
        response = RedirectResponse(target, status_code=303)
        _set_cookie(response, token)
        return response

    @router.get("/me")
    def me(request: Request) -> dict:
        user = require_user(request)
        return {"user": _user_payload(user)}

    # ---------- 项目 ----------
    @router.get("/projects")
    def list_projects(request: Request, limit: int = 50) -> dict:
        user = require_user(request)
        limit = max(1, min(limit, 200))
        rows = db.query(
            "SELECT id, name, revision, created_at, updated_at FROM projects "
            "WHERE user_id=? ORDER BY updated_at DESC LIMIT ?",
            (user.id, limit),
        )
        return {"projects": [dict(r) for r in rows]}

    @router.post("/projects", status_code=201)
    def create_project(body: ProjectBody, request: Request) -> dict:
        import time
        import uuid

        user = require_user(request)
        project_id = uuid.uuid4().hex[:16]
        now = time.time()
        db.execute(
            "INSERT INTO projects(id, user_id, name, revision, created_at, updated_at) "
            "VALUES(?,?,?,1,?,?)",
            (project_id, user.id, body.name.strip(), now, now),
        )
        return {
            "id": project_id,
            "name": body.name.strip(),
            "revision": 1,
            "created_at": now,
            "updated_at": now,
        }

    @router.get("/projects/{project_id}")
    def get_project(project_id: str, request: Request) -> dict:
        user = require_user(request)
        row = db.query_one(
            "SELECT id, name, revision, created_at, updated_at FROM projects "
            "WHERE id=? AND user_id=?",
            (project_id, user.id),
        )
        if row is None:
            raise HTTPException(404, "项目不存在")
        return dict(row)

    @router.delete("/projects/{project_id}")
    def delete_project(project_id: str, request: Request) -> dict:
        user = require_user(request)
        row = db.query_one(
            "SELECT id FROM projects WHERE id=? AND user_id=?", (project_id, user.id)
        )
        if row is None:
            raise HTTPException(404, "项目不存在")
        db.execute("DELETE FROM projects WHERE id=? AND user_id=?", (project_id, user.id))
        return {"ok": True, "deleted": project_id}

    # ---------- 任务历史（这是解决"记录消失"的核心） ----------
    @router.get("/jobs")
    def list_jobs(request: Request, limit: int = 50) -> dict:
        """列出当前用户的历史任务。

        登录后才能使用，所以未登录直接 401，不再返回匿名任务。
        """
        user = require_user(request)
        user_id = user.id
        jobs = manager.list_jobs(user_id, limit=limit)
        return {
            "jobs": [job.snapshot() for job in jobs],
            "signed_in": True,
            "count": len(jobs),
        }

    @router.get("/jobs/{job_id}")
    def get_job(job_id: str, request: Request) -> dict:
        user = require_user(request)
        job = manager.get(job_id)
        if job is None or (job.user_id or "") != user.id:
            raise HTTPException(404, "任务不存在")
        return job.snapshot()

    # ---------- 滤镜与转场预设 ----------
    @router.get("/presets")
    def presets() -> dict:
        """滤镜/转场目录。前后端共用 kingclip.looks 一份定义。

        不需要登录：这是静态目录，没有用户数据，前端进精剪页就要用。
        """
        from kingclip.looks import preset_payload

        return preset_payload()

    # ---------- 精剪渲染 ----------
    @router.post("/jobs/{job_id}/render")
    def render_edit(job_id: str, body: RenderBody, request: Request) -> dict:
        """把精剪草稿渲染成成片。滤镜与转场在这里真实写入。

        只允许对已完成的、属于当前请求者的任务渲染——避免别人拿到 job_id
        就能消耗你的 CPU 渲染任意素材。
        """
        from pathlib import Path

        from kingclip.clip import ClipConfig
        from kingclip.config import load_pipeline_config
        from kingclip.looks import LOOKS_BY_ID, TRANSITIONS_BY_ID
        from kingclip.timeline import TimelineClip, render_timeline

        user = current_user(request)
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(404, "任务不存在")
        if job.status != "done":
            raise HTTPException(409, "任务尚未完成，无法渲染")
        # 产品规则：登录后才能使用，且只能渲染自己的任务。
        if user is None:
            raise HTTPException(401, "请先登录")
        if (job.user_id or "") != user.id:
            raise HTTPException(404, "任务不存在")

        # 原片索引：source_id -> 磁盘路径。只接受任务自己记录过的素材。
        sources = {
            str(index): path
            for index, path in enumerate(job.source_paths)
        }
        if not sources:
            raise HTTPException(409, "任务没有可用的原始素材")

        clips = []
        for item in body.clips:
            source_id = item.source_id or "0"
            path = sources.get(source_id)
            if path is None:
                raise HTTPException(400, f"未知的素材编号: {source_id}")
            if not Path(path).is_file():
                raise HTTPException(410, "原始素材已不可用")
            if item.end <= item.start:
                raise HTTPException(400, "片段的出点必须晚于入点")
            if item.look not in LOOKS_BY_ID:
                raise HTTPException(400, f"未知的滤镜: {item.look}")
            if item.transition not in TRANSITIONS_BY_ID:
                raise HTTPException(400, f"未知的转场: {item.transition}")
            clips.append(
                TimelineClip(
                    clip_id=item.clip_id or f"c{len(clips)}",
                    video=str(path),
                    start=max(0.0, item.start),
                    end=item.end,
                    speed=max(1.0, min(2.0, item.speed)),
                    look=item.look,
                    transition=item.transition,
                )
            )

        assert job.work_dir is not None
        out_path = job.work_dir / f"edit_final_{uuid.uuid4().hex[:8]}.mp4"
        pipeline_cfg = load_pipeline_config(manager.config_path)
        clip_cfg = ClipConfig(
            preset=pipeline_cfg.clip.preset,
            crf=pipeline_cfg.clip.crf,
            max_bitrate=pipeline_cfg.clip.max_bitrate,
            subtitle=pipeline_cfg.clip.subtitle,
        )
        try:
            # 每次渲染用独立工作目录：同一个 job 并发渲染时，
            # 共用 seg_000.mp4 / timeline 目录会互相覆盖，产出损坏文件。
            render_work = Path(job.work_dir) / f"render_{uuid.uuid4().hex[:8]}"
            render_work.mkdir(parents=True, exist_ok=True)
            result = render_timeline(
                clips,
                out_path,
                config=clip_cfg,
                work_dir=render_work,
                width=1280,
                height=720,
            )
        except Exception as exc:  # noqa: BLE001 - 渲染失败要返回可读原因
            raise HTTPException(500, f"渲染失败: {exc}") from exc

        # 渲染成功后改成约定名，前端与下载端点不需要知道随机后缀。
        # 用 replace 而不是 copy：同一文件系统内是原子操作。
        final = Path(job.work_dir) / "edit_final.mp4"
        try:
            Path(out_path).replace(final)
        except OSError as exc:
            raise HTTPException(500, f"无法写入成片: {exc}") from exc

        return {
            "output": "edit_final.mp4",
            "video_url": f"/api/jobs/{job.id}/video?edit=1",
            "download_url": f"/api/jobs/{job.id}/download?edit=1",
            "duration_sec": result.duration,
            "clip_count": result.clip_count,
            "used_transition": result.used_transition,
        }

    # ---------- 参考视频风格分析 ----------
    @router.post("/reference/analyze")
    def analyze_reference_video(
        request: Request,
        video: UploadFile = File(...),
    ) -> dict:
        """分析参考视频用了什么剪辑手法，并给出可套用的预设。

        注意这里是同步 def：FastAPI 会把它放进线程池。
        如果写成 async def，FFmpeg + OpenCV 的几十秒分析会阻塞事件循环，
        期间所有请求（含上传和健康检查）都会卡住。

        必须登录：这是重资源操作（512MB 上传 + FFmpeg），匿名调用可以打满 CPU。
        """
        import shutil
        import tempfile
        import uuid

        from kingclip.refstyle import RefStyleError, analyze_reference

        if current_user(request) is None:
            raise HTTPException(401, "请先登录后再分析参考视频")

        suffix = Path(video.filename or "").suffix.lower()
        if suffix not in {".mp4", ".mov", ".mkv", ".avi", ".flv", ".m4v"}:
            raise HTTPException(400, f"不支持的文件类型: {suffix or '未知'}")

        tmp_dir = Path(tempfile.mkdtemp(prefix="kingclip-ref-"))
        target = tmp_dir / f"{uuid.uuid4().hex[:8]}{suffix}"
        size = 0
        try:
            with target.open("wb") as fh:
                while chunk := video.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > 512 * 1024 * 1024:
                        raise HTTPException(413, "参考视频超过 512MB")
                    fh.write(chunk)
            if size == 0:
                raise HTTPException(400, "上传的文件是空的")
            try:
                style = analyze_reference(target)
            except RefStyleError as exc:
                raise HTTPException(400, str(exc)) from exc
            return style.to_dict()
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # ---------- 精简健康检查 ----------
    @router.get("/status")
    def status(request: Request) -> dict:
        user = current_user(request)
        return {
            "ok": True,
            "signed_in": user is not None,
            "providers": auth.list_providers(),
            "job_count": len(manager.list_jobs(user.id if user else "", limit=200)),
        }

    return router


def _set_cookie(response: Response, token: str) -> None:
    """下发会话 Cookie。

    secure 只在 HTTPS 环境下开：本地 http://127.0.0.1 开发时开了会导致登录失效。
    部署环境有 PORT 环境变量（说明在反向代理后面），此时启用。
    """
    import os

    secure = bool(os.environ.get("PORT")) or os.environ.get("KINGCLIP_COOKIE_SECURE") == "1"
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=30 * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


__all__ = ["build_router", "JobError", "Header"]
