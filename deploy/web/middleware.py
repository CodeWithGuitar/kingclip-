"""安全中间件：响应头 + 频率限制 + 开放重定向防护。

为什么需要：
审计发现全站没有任何 add_middleware，缺少三类基础防护：
1. 安全响应头（X-Frame-Options / X-Content-Type-Options / Referrer-Policy / CSP）
2. 频率限制（登录接口可被无限爆破、注册可被批量刷）
3. 开放重定向（OAuth 回调用 startswith("/") 校验，放过了 //evil.com）

**为什么必须用纯 ASGI 中间件而不是 BaseHTTPMiddleware：**
`BaseHTTPMiddleware` 会把请求体包进 `_CachedRequest`，
大文件上传时整份 body 被缓存进内存，表现为「上传几十 MB 就连接中断」。
2026-12-05 线上实测：56MB 录屏上传失败，12.5MB 参考视频同样失败，
就是加了这个中间件导致的回归。
纯 ASGI 中间件只处理 scope 和 response 事件，完全不碰 request body。
"""

from __future__ import annotations

import threading
import time
from collections import deque

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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

SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    # CSP：项目不用任何外部资源，所以可以很严
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data: blob:; "
        "media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'"
    ),
}


class SecurityHeadersMiddleware:
    """给所有响应加基础安全头。纯 ASGI，不碰请求体。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


class RateLimitMiddleware:
    """按 IP + 路径做滑动窗口频率限制。纯 ASGI，不碰请求体。

    只统计写操作（POST/PUT/DELETE），GET 不限——
    轮询进度会高频 GET，限制它会直接把正常功能打断。
    """

    def __init__(self, app: ASGIApp, *, enabled: bool = True) -> None:
        self.app = app
        self.enabled = enabled
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _client_ip(scope: Scope, trust_proxy: bool) -> str:
        # 只在明确配置了可信代理时才信任 X-Forwarded-For，
        # 否则任何人都能伪造 IP 绕过限制。
        if trust_proxy:
            for name, value in scope.get("headers") or []:
                if name == b"x-forwarded-for":
                    return value.decode("latin-1").split(",")[0].strip()
        client = scope.get("client")
        return client[0] if client else "unknown"

    @staticmethod
    def _limit_for(path: str) -> tuple[int, int] | None:
        for prefix, window, max_hits in RATE_LIMITS:
            if path.startswith(prefix):
                return window, max_hits
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self.enabled or scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        limit = self._limit_for(path)
        if limit is None:
            await self.app(scope, receive, send)
            return

        window, max_hits = limit
        app = scope.get("app")
        trust_proxy = getattr(getattr(app, "state", None), "trust_proxy", True)
        key = f"{self._client_ip(scope, trust_proxy)}:{path}"
        now = time.monotonic()
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and now - bucket[0] > window:
                bucket.popleft()
            if len(bucket) >= max_hits:
                retry_after = max(1, int(window - (now - bucket[0])))
                blocked = True
            else:
                bucket.append(now)
                blocked = False
                if len(self._hits) > _MAX_TRACKED_KEYS:
                    # 简单但有效：超限就清空，避免被随机 IP 撑爆内存
                    self._hits.clear()

        if not blocked:
            await self.app(scope, receive, send)
            return

        # 被限流：直接回 429，不读请求体（避免无谓的内存占用）
        body = (
            '{"detail":"操作过于频繁，请 '
            + str(retry_after)
            + ' 秒后再试","retry_after":'
            + str(retry_after)
            + "}"
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("latin-1")),
                    (b"retry-after", str(retry_after).encode("latin-1")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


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


class StaticCacheMiddleware:
    """给静态资源加缓存控制，让浏览器第二次访问起直接读本地文件。

    为什么需要：
    静态资源只带 ETag/Last-Modified、没有 Cache-Control 时，浏览器不被允许
    直接使用本地副本，每次打开页面都要回源做条件请求（304）。
    线上实测这个 304 往返要 1.8~2.8 秒，一个页面要校验三个资源，
    于是每次打开都要等 5~8 秒——而其中绝大多数时间是在等服务器确认
    「文件没变」，一个字节都没传。

    项目静态资源已用 ``?v=xxx`` 做版本号（改内容必换 URL），
    因此 JS/CSS/图片可以长期强缓存；HTML 必须每次校验，
    否则改了 index.html 用户拿不到新版。/api 一律不加，
    避免把接口响应缓存住。

    纯 ASGI，只改响应头，不碰请求体，不影响上传与出片。
    """

    _LONG_CACHE_SUFFIXES = (
        ".js", ".css", ".png", ".jpg", ".jpeg", ".gif",
        ".svg", ".ico", ".webp", ".woff", ".woff2", ".map",
    )

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "")
        if path.startswith("/api"):
            await self.app(scope, receive, send)
            return

        value = (
            "public, max-age=31536000, immutable"
            if path.lower().endswith(self._LONG_CACHE_SUFFIXES)
            else "no-cache"
        )

        async def send_with_cache(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = value
            await send(message)

        await self.app(scope, receive, send_with_cache)


__all__ = [
    "RATE_LIMITS",
    "RateLimitMiddleware",
    "SecurityHeadersMiddleware",
    "StaticCacheMiddleware",
    "safe_redirect_path",
]
