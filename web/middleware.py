"""安全中间件：响应头 + 频率限制 + 开放重定向防护。

为什么需要：
审计发现全站没有任何 add_middleware，缺少三类基础防护：
1. 安全响应头（X-Frame-Options / X-Content-Type-Options / Referrer-Policy / CSP）
2. 频率限制（登录接口可被无限爆破、注册可被批量刷）
3. 开放重定向（OAuth 回调用 startswith("/") 校验，放过了 //evil.com）

这里刻意不引入第三方依赖（slowapi / secure），
因为部署环境的依赖安装成本和许可证都要考虑，而这三件事逻辑都很短。
"""

from __future__ import annotations

import threading
import time
from collections import deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

# 频率限制：只对「能造成伤害」的接口做，不是全站一刀切
# (路径前缀, 时间窗口秒, 窗口内最大次数)
RATE_LIMITS: tuple[tuple[str, int, int], ...] = (
    ("/api/v1/auth/login", 60, 10),      # 登录：每分钟最多 10 次，防爆破
    ("/api/v1/auth/register", 300, 5),   # 注册：每 5 分钟最多 5 次，防批量刷号
    ("/api/jobs", 60, 10),               # 提交剪辑任务：每分钟 10 次
    ("/api/oneclick", 60, 6),            # 一键精剪：每分钟 6 次
    ("/api/v1/reference/analyze", 60, 10),  # 参考分析：重资源
    ("/api/v1/jobs", 300, 10),           # 精剪渲染：很重的资源
)

# 内存计数上限，超过就整体清空，防止被随机 IP 撑爆内存
_MAX_TRACKED_KEYS = 5000


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """给所有响应加基础安全头。"""

    async def dispatch(self, request: Request, call_next) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        # CSP：项目不用任何外部资源，所以可以很严
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; "
            "media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'",
        )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """按 IP + 路径做滑动窗口频率限制。

    只统计写操作（POST/PUT/DELETE），GET 不限——
    轮询进度会高频 GET，限制它会直接把正常功能打断。
    """

    def __init__(self, app, *, enabled: bool = True) -> None:
        super().__init__(app)
        self.enabled = enabled
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _client_ip(self, request: Request) -> str:
        # 只在明确配置了可信代理时才信任 X-Forwarded-For，
        # 否则任何人都能伪造 IP 绕过限制。
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded and request.app.state.trust_proxy:
            return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    def _limit_for(self, path: str) -> tuple[int, int] | None:
        for prefix, window, max_hits in RATE_LIMITS:
            if path.startswith(prefix):
                return window, max_hits
        return None

    async def dispatch(self, request: Request, call_next) -> Response:
        if not self.enabled or request.method in ("GET", "HEAD", "OPTIONS"):
            return await call_next(request)
        limit = self._limit_for(request.url.path)
        if limit is None:
            return await call_next(request)

        window, max_hits = limit
        key = f"{self._client_ip(request)}:{request.url.path}"
        now = time.monotonic()
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and now - bucket[0] > window:
                bucket.popleft()
            if len(bucket) >= max_hits:
                retry_after = max(1, int(window - (now - bucket[0])))
                return JSONResponse(
                    {
                        "detail": f"操作过于频繁，请 {retry_after} 秒后再试",
                        "retry_after": retry_after,
                    },
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)
            if len(self._hits) > _MAX_TRACKED_KEYS:
                # 简单但有效：超限就清空，避免被随机 IP 撑爆内存
                self._hits.clear()
        return await call_next(request)


def safe_redirect_path(target: str, default: str = "/") -> str:
    """校验重定向目标，防止开放重定向。

    必须拒绝：
    - 绝对 URL（http://evil.com）
    - 协议相对 URL（//evil.com）—— 这是 startswith("/") 会放过的
    - 任何含反斜杠或控制字符的路径（某些浏览器会把 \\ 当成 /）
    """
    if not target:
        return default
    candidate = target.strip()
    if not candidate.startswith("/"):
        return default
    if candidate.startswith("//") or candidate.startswith("/\\"):
        return default
    if "\\" in candidate or "\n" in candidate or "\r" in candidate:
        return default
    if "://" in candidate:
        return default
    return candidate


__all__ = [
    "RATE_LIMITS",
    "RateLimitMiddleware",
    "SecurityHeadersMiddleware",
    "safe_redirect_path",
]
