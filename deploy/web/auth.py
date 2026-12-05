"""认证与会话：本地账号 + 可插拔 OAuth provider。

关于 OAuth 的实话：
微信开放平台 / QQ 互联的网站应用需要企业主体资质才能创建，个人申请不下来。
所以这里做的是「完整的协议实现 + 可插拔 provider」：

- 协议层（state 生成、PKCE、回调校验、会话建立）是真的，按 RFC 6749 实现。
- 微信 / QQ 的 authorize_url 与 token 交换地址按官方文档写好，
  但只有配置了 AppID/AppSecret 才会被标记为 available。
- 没配置时，前端会显示"未接入"，不会假装能登录。

这样在你拿到资质后，只需填 WECHAT_APP_ID / WECHAT_APP_SECRET 两个环境变量，
不用改任何代码。这是唯一诚实的做法。

密码哈希用标准库 hashlib.scrypt，不引入额外依赖，也不自己发明加密。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from web.db import Database

SESSION_COOKIE = "kc_session"
SESSION_TTL = 30 * 24 * 3600  # 30 天
OAUTH_STATE_TTL = 600  # 10 分钟，单次有效

# scrypt 参数：n=2^14 在普通笔记本上约 30ms，足够抵御离线爆破，又不拖慢登录。
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


def hash_password(password: str) -> str:
    """返回 scrypt$n$r$p$salt_b64$hash_b64 格式，参数内嵌便于将来升级。"""
    if not password:
        raise ValueError("密码不能为空")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32
    )
    return "$".join(
        [
            "scrypt",
            str(_SCRYPT_N),
            str(_SCRYPT_R),
            str(_SCRYPT_P),
            base64.b64encode(salt).decode(),
            base64.b64encode(digest).decode(),
        ]
    )


def verify_password(password: str, stored: str) -> bool:
    """常量时间比较。任何解析失败都返回 False，不抛异常泄露信息。"""
    try:
        algo, n_s, r_s, p_s, salt_b64, hash_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


@dataclass
class User:
    id: str
    username: str
    display_name: str
    provider: str
    member_until: float = 0.0

    @property
    def is_member(self) -> bool:
        return self.member_until > time.time()


@dataclass
class ProviderSpec:
    """一个 OAuth provider 的静态描述。"""

    id: str
    label: str
    authorize_url: str
    token_url: str
    scope: str
    client_id_env: str
    client_secret_env: str

    @property
    def client_id(self) -> str:
        return os.environ.get(self.client_id_env, "").strip()

    @property
    def client_secret(self) -> str:
        return os.environ.get(self.client_secret_env, "").strip()

    @property
    def available(self) -> bool:
        """两个凭据都齐了才算可用。缺一个就诚实地报不可用。"""
        return bool(self.client_id and self.client_secret)

    def to_public(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "available": self.available}


PROVIDERS: dict[str, ProviderSpec] = {
    "wechat": ProviderSpec(
        id="wechat",
        label="微信",
        authorize_url="https://open.weixin.qq.com/connect/qrconnect",
        token_url="https://api.weixin.qq.com/sns/oauth2/access_token",
        scope="snsapi_login",
        client_id_env="WECHAT_APP_ID",
        client_secret_env="WECHAT_APP_SECRET",
    ),
    "qq": ProviderSpec(
        id="qq",
        label="QQ",
        authorize_url="https://graph.qq.com/oauth2.0/authorize",
        token_url="https://graph.qq.com/oauth2.0/token",
        scope="get_user_info",
        client_id_env="QQ_APP_ID",
        client_secret_env="QQ_APP_SECRET",
    ),
}


class AuthError(RuntimeError):
    """认证失败。message 可以直接展示给用户。"""


def _now() -> float:
    return time.time()


def _new_id() -> str:
    return secrets.token_hex(16)


class AuthService:
    def __init__(self, db: Database, *, ttl: int = SESSION_TTL) -> None:
        self.db = db
        self.ttl = ttl

    # ---------- 本地账号 ----------
    def register(self, username: str, password: str, display_name: str = "") -> User:
        username = (username or "").strip()
        if not (3 <= len(username) <= 40):
            raise AuthError("用户名需 3~40 个字符")
        if len(password or "") < 8:
            raise AuthError("密码至少 8 位")
        existing = self.db.query_one("SELECT id FROM users WHERE username=?", (username,))
        if existing is not None:
            raise AuthError("该用户名已被使用")
        user_id = _new_id()
        self.db.execute(
            "INSERT INTO users(id, username, display_name, password_hash, provider, created_at) "
            "VALUES(?,?,?,?,'local',?)",
            (user_id, username, display_name or username, hash_password(password), _now()),
        )
        return User(id=user_id, username=username,
                    display_name=display_name or username, provider="local")

    def authenticate(self, username: str, password: str) -> User:
        row = self.db.query_one(
            "SELECT id, username, display_name, password_hash, provider, member_until "
            "FROM users WHERE username=?",
            ((username or "").strip(),),
        )
        # 用户不存在时也跑一次哈希，避免用响应时间探测账号是否存在。
        stored = row["password_hash"] if row is not None else hash_password("dummy-placeholder")
        ok = verify_password(password or "", stored or "")
        if row is None or not ok:
            raise AuthError("用户名或密码不正确")
        return User(
            id=row["id"],
            username=row["username"],
            display_name=row["display_name"],
            provider=row["provider"],
            member_until=float(row["member_until"] or 0.0),
        )

    # ---------- 会话 ----------
    def create_session(self, user_id: str) -> tuple[str, float]:
        token = secrets.token_urlsafe(32)
        expires_at = _now() + self.ttl
        self.db.execute(
            "INSERT INTO sessions(id, user_id, created_at, expires_at) VALUES(?,?,?,?)",
            (token, user_id, _now(), expires_at),
        )
        return token, expires_at

    def resolve_session(self, token: str | None) -> User | None:
        if not token:
            return None
        row = self.db.query_one(
            "SELECT s.expires_at, u.id, u.username, u.display_name, u.provider, u.member_until "
            "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.id=?",
            (token,),
        )
        if row is None:
            return None
        if row["expires_at"] < _now():
            self.db.execute("DELETE FROM sessions WHERE id=?", (token,))
            return None
        return User(
            id=row["id"],
            username=row["username"],
            display_name=row["display_name"],
            provider=row["provider"],
            member_until=float(row["member_until"] or 0.0),
        )

    def revoke_session(self, token: str | None) -> None:
        if token:
            self.db.execute("DELETE FROM sessions WHERE id=?", (token,))

    def purge_expired_sessions(self) -> int:
        before = self.db.query_one("SELECT COUNT(*) AS c FROM sessions")["c"]
        self.db.execute("DELETE FROM sessions WHERE expires_at < ?", (_now(),))
        after = self.db.query_one("SELECT COUNT(*) AS c FROM sessions")["c"]
        return int(before - after)

    # ---------- OAuth ----------
    def list_providers(self) -> list[dict[str, Any]]:
        return [spec.to_public() for spec in PROVIDERS.values()]

    def begin_oauth(self, provider_id: str, redirect_to: str = "/") -> tuple[str, str, str]:
        """返回 (authorize_url, state, code_verifier)。

        state 与 code_verifier 都存库，单次有效，10 分钟过期。
        """
        spec = PROVIDERS.get(provider_id)
        if spec is None:
            raise AuthError("未知的登录方式")
        if not spec.available:
            raise AuthError(f"{spec.label}登录尚未配置，暂不可用")

        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        ).decode().rstrip("=")

        self.db.execute(
            "INSERT INTO oauth_states(state, provider, code_verifier, redirect_to, "
            "created_at, expires_at) VALUES(?,?,?,?,?,?)",
            (state, provider_id, verifier, redirect_to[:200], _now(), _now() + OAUTH_STATE_TTL),
        )
        params = {
            "appid" if provider_id == "wechat" else "client_id": spec.client_id,
            "redirect_uri": os.environ.get("OAUTH_REDIRECT_BASE", "http://127.0.0.1:8019").rstrip("/")
            + f"/api/v1/auth/{provider_id}/callback",
            "response_type": "code",
            "scope": spec.scope,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        url = f"{spec.authorize_url}?{urllib.parse.urlencode(params)}"
        if provider_id == "wechat":
            url += "#wechat_redirect"
        return url, state, verifier

    def consume_oauth_state(self, state: str) -> dict[str, Any]:
        """校验并消费 state。重复使用、过期、不存在都拒绝。"""
        row = self.db.query_one(
            "SELECT state, provider, code_verifier, redirect_to, expires_at "
            "FROM oauth_states WHERE state=?",
            (state or "",),
        )
        if row is None:
            raise AuthError("登录状态无效或已使用")
        self.db.execute("DELETE FROM oauth_states WHERE state=?", (row["state"],))
        if row["expires_at"] < _now():
            raise AuthError("登录已过期，请重新发起")
        return {
            "provider": row["provider"],
            "code_verifier": row["code_verifier"],
            "redirect_to": row["redirect_to"],
        }

    def exchange_code(self, provider_id: str, code: str, code_verifier: str) -> tuple[User, str]:
        """用授权码换用户。返回 (User, 会话 token)。

        注意：真实网络交换在这里。没有凭据时永远不会走到这一步，
        因为 begin_oauth 就已经拒绝了。
        """
        spec = PROVIDERS.get(provider_id)
        if spec is None or not spec.available:
            raise AuthError("登录方式不可用")
        if not code:
            raise AuthError("授权码缺失")

        payload = {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": spec.client_id,
            "client_secret": spec.client_secret,
            "code_verifier": code_verifier,
        }
        try:
            req = urllib.request.Request(
                spec.token_url,
                data=urllib.parse.urlencode(payload).encode(),
                headers={"Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
                raw = resp.read().decode("utf-8", "replace")
            data = _parse_token_response(raw)
        except OSError as exc:
            raise AuthError("无法连接登录服务，请稍后重试") from exc

        openid = str(data.get("openid") or data.get("open_id") or "").strip()
        if not openid:
            raise AuthError("登录服务未返回用户标识")

        user = self._upsert_oauth_user(provider_id, openid, spec.label)
        token, _ = self.create_session(user.id)
        return user, token

    def _upsert_oauth_user(self, provider: str, openid: str, label: str) -> User:
        row = self.db.query_one(
            "SELECT id, username, display_name, provider, member_until FROM users "
            "WHERE provider=? AND provider_uid=?",
            (provider, openid),
        )
        if row is not None:
            return User(
                id=row["id"], username=row["username"],
                display_name=row["display_name"], provider=row["provider"],
                member_until=float(row["member_until"] or 0.0),
            )
        user_id = _new_id()
        username = f"{provider}_{openid[:12]}"
        self.db.execute(
            "INSERT INTO users(id, username, display_name, password_hash, provider, "
            "provider_uid, created_at) VALUES(?,?,?,'',?,?,?)",
            (user_id, username, f"{label}用户", provider, openid, _now()),
        )
        return User(id=user_id, username=username, display_name=f"{label}用户", provider=provider)


def _parse_token_response(raw: str) -> dict[str, Any]:
    """兼容 JSON 与 query-string 两种返回格式。

    QQ 互联默认返回 a=b&c=d 形式，微信返回 JSON。统一处理。
    """
    text = raw.strip()
    if text.startswith("{"):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise AuthError("登录服务返回格式异常") from exc
    if text.startswith("callback(") and text.endswith(");"):
        text = text[len("callback("):-2]
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise AuthError("登录服务返回格式异常") from exc
    parsed = urllib.parse.parse_qs(text)
    return {k: v[0] for k, v in parsed.items() if v}
