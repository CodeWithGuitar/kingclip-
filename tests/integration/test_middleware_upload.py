"""中间件不得破坏大文件上传。

这是 2026-12-05 的真实回归：
昨晚加了 BaseHTTPMiddleware 实现的安全中间件后，
用户 56MB 的录屏和 12.5MB 的参考视频全部上传失败，
而加中间件之前同样的文件传得很快。

根因：BaseHTTPMiddleware 会把请求体包进 _CachedRequest，
大文件上传时整份 body 被缓存进内存，导致连接中断。

这个测试用「一次性流式发送较大 body」的方式守住这条线：
中间件必须只处理 scope 和 response 事件，绝不能碰 receive。
"""

from __future__ import annotations

import io

from fastapi.testclient import TestClient
from web.app import create_app
from web.middleware import RateLimitMiddleware, SecurityHeadersMiddleware


def test_middleware_does_not_touch_request_body():
    """中间件本身必须不读请求体。"""
    import inspect

    for cls in (SecurityHeadersMiddleware, RateLimitMiddleware):
        source = inspect.getsource(cls)
        # 纯 ASGI 中间件只应出现 scope/receive/send，不应出现 request.body()
        assert "request.body()" not in source, f"{cls.__name__} 读取了请求体"
        assert "BaseHTTPMiddleware" not in source, (
            f"{cls.__name__} 仍在用 BaseHTTPMiddleware，大文件上传会失败"
        )


def test_large_upload_succeeds(tmp_path):
    """真实提交一个较大文件，必须成功。"""
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client:
            client.post(
                "/api/v1/auth/register",
                json={"username": "biguploader", "password": "password123"},
            )
            # 24MB：足够触发 BaseHTTPMiddleware 的缓存问题
            payload = b"\x00" * (24 * 1024 * 1024)
            resp = client.post(
                "/api/oneclick",
                files={
                    "videos": ("big.mp4", io.BytesIO(payload), "video/mp4"),
                    "reference": ("ref.mp4", io.BytesIO(b"\x00" * 4096), "video/mp4"),
                },
                data={"anchor": "kills"},
            )
        # 202 表示上传成功并建了任务；413 表示超限（也算正常拒绝，不是断连）
        assert resp.status_code in (202, 413), (
            f"大文件上传返回 {resp.status_code}：{resp.text[:200]}"
        )
    finally:
        app.state.manager.shutdown()
        app.state.oneclick.shutdown()


def test_security_headers_still_present(tmp_path):
    """改成纯 ASGI 后，安全头不能丢。"""
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client:
            resp = client.get("/api/health")
        assert resp.headers.get("X-Frame-Options") == "DENY"
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert "default-src 'self'" in (resp.headers.get("Content-Security-Policy") or "")
    finally:
        app.state.manager.shutdown()
        app.state.oneclick.shutdown()


def test_rate_limit_still_works(tmp_path):
    """改成纯 ASGI 后，频率限制不能失效。"""
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client:
            codes = []
            for _ in range(12):
                resp = client.post(
                    "/api/v1/auth/login",
                    json={"username": "nobody", "password": "wrong"},
                )
                codes.append(resp.status_code)
        assert 429 in codes, f"频率限制未触发：{codes}"
    finally:
        app.state.manager.shutdown()
        app.state.oneclick.shutdown()


def test_rate_limit_does_not_block_get(tmp_path):
    """GET 必须不限流，否则进度轮询会被打断。"""
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as client:
            for _ in range(30):
                resp = client.get("/api/health")
                assert resp.status_code == 200
    finally:
        app.state.manager.shutdown()
        app.state.oneclick.shutdown()
