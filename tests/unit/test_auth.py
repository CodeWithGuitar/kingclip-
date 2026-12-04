"""认证测试：密码哈希、注册登录、会话生命周期、OAuth state 单次性。"""

from __future__ import annotations

import pytest
from web.auth import (
    OAUTH_STATE_TTL,
    SESSION_TTL,
    AuthError,
    AuthService,
    hash_password,
    verify_password,
)
from web.db import Database


@pytest.fixture()
def auth(tmp_path):
    return AuthService(Database(tmp_path / "auth.db"))


# ---------- 密码 ----------
def test_hash_roundtrip():
    stored = hash_password("correct horse battery")
    assert verify_password("correct horse battery", stored)


def test_hash_rejects_wrong_password():
    stored = hash_password("correct horse battery")
    assert not verify_password("wrong password here", stored)


def test_hash_is_salted():
    assert hash_password("same-password") != hash_password("same-password")


@pytest.mark.parametrize("bad", ["", "not-a-hash", "scrypt$x$y$z", "md5$1$2$3$4$5"])
def test_verify_handles_malformed_hash(bad):
    assert verify_password("anything", bad) is False


def test_empty_password_rejected():
    with pytest.raises(ValueError):
        hash_password("")


# ---------- 注册登录 ----------
def test_register_and_authenticate(auth):
    user = auth.register("alice", "password123", "Alice")
    assert user.username == "alice"
    assert user.provider == "local"
    assert auth.authenticate("alice", "password123").id == user.id


def test_duplicate_username_rejected(auth):
    auth.register("alice", "password123")
    with pytest.raises(AuthError, match="已被使用"):
        auth.register("alice", "password456")


def test_short_password_rejected(auth):
    with pytest.raises(AuthError, match="至少 8 位"):
        auth.register("bob", "short")


def test_short_username_rejected(auth):
    with pytest.raises(AuthError, match="3~40"):
        auth.register("ab", "password123")


def test_wrong_password_rejected(auth):
    auth.register("alice", "password123")
    with pytest.raises(AuthError, match="不正确"):
        auth.authenticate("alice", "password999")


def test_unknown_user_uses_same_error(auth):
    """不能通过错误文案区分'用户不存在'和'密码错'。"""
    with pytest.raises(AuthError) as missing:
        auth.authenticate("nobody", "password123")
    auth.register("alice", "password123")
    with pytest.raises(AuthError) as wrong:
        auth.authenticate("alice", "password999")
    assert str(missing.value) == str(wrong.value)


# ---------- 会话 ----------
def test_session_roundtrip(auth):
    user = auth.register("alice", "password123")
    token, expires_at = auth.create_session(user.id)
    assert expires_at > 0
    resolved = auth.resolve_session(token)
    assert resolved is not None and resolved.id == user.id


def test_missing_session_resolves_none(auth):
    assert auth.resolve_session(None) is None
    assert auth.resolve_session("not-a-token") is None


def test_revoked_session_resolves_none(auth):
    user = auth.register("alice", "password123")
    token, _ = auth.create_session(user.id)
    auth.revoke_session(token)
    assert auth.resolve_session(token) is None


def test_expired_session_is_rejected_and_purged(tmp_path):
    db = Database(tmp_path / "exp.db")
    service = AuthService(db, ttl=-1)  # 立即过期
    user = service.register("alice", "password123")
    token, _ = service.create_session(user.id)
    assert service.resolve_session(token) is None
    assert db.query_one("SELECT id FROM sessions WHERE id=?", (token,)) is None


def test_purge_expired_sessions(tmp_path):
    db = Database(tmp_path / "purge.db")
    live = AuthService(db, ttl=SESSION_TTL)
    dead = AuthService(db, ttl=-1)
    user = live.register("alice", "password123")
    live.create_session(user.id)
    dead.create_session(user.id)
    assert live.purge_expired_sessions() == 1


# ---------- OAuth ----------
def test_providers_report_unavailable_without_credentials(auth, monkeypatch):
    monkeypatch.delenv("WECHAT_APP_ID", raising=False)
    monkeypatch.delenv("WECHAT_APP_SECRET", raising=False)
    providers = {p["id"]: p for p in auth.list_providers()}
    assert providers["wechat"]["available"] is False
    assert providers["qq"]["available"] is False


def test_begin_oauth_rejects_unconfigured_provider(auth, monkeypatch):
    monkeypatch.delenv("WECHAT_APP_ID", raising=False)
    with pytest.raises(AuthError, match="尚未配置"):
        auth.begin_oauth("wechat")


def test_begin_oauth_rejects_unknown_provider(auth):
    with pytest.raises(AuthError, match="未知的登录方式"):
        auth.begin_oauth("github")


def test_begin_oauth_builds_url_when_configured(auth, monkeypatch):
    monkeypatch.setenv("WECHAT_APP_ID", "wx-test-id")
    monkeypatch.setenv("WECHAT_APP_SECRET", "wx-test-secret")
    url, state, verifier = auth.begin_oauth("wechat", "/after")
    assert url.startswith("https://open.weixin.qq.com/connect/qrconnect?")
    assert "appid=wx-test-id" in url
    assert state in url
    assert "code_challenge_method=S256" in url
    assert len(verifier) >= 40


def test_oauth_state_is_single_use(auth, monkeypatch):
    monkeypatch.setenv("WECHAT_APP_ID", "wx-test-id")
    monkeypatch.setenv("WECHAT_APP_SECRET", "wx-test-secret")
    _url, state, _verifier = auth.begin_oauth("wechat")
    context = auth.consume_oauth_state(state)
    assert context["provider"] == "wechat"
    with pytest.raises(AuthError, match="无效或已使用"):
        auth.consume_oauth_state(state)


def test_oauth_state_rejects_unknown(auth):
    with pytest.raises(AuthError, match="无效或已使用"):
        auth.consume_oauth_state("forged-state")


def test_oauth_state_expires(tmp_path, monkeypatch):
    monkeypatch.setenv("WECHAT_APP_ID", "wx-test-id")
    monkeypatch.setenv("WECHAT_APP_SECRET", "wx-test-secret")
    db = Database(tmp_path / "oauth.db")
    service = AuthService(db)
    _url, state, _ = service.begin_oauth("wechat")
    # 手动把过期时间拨到过去
    db.execute("UPDATE oauth_states SET expires_at=0 WHERE state=?", (state,))
    with pytest.raises(AuthError, match="已过期"):
        service.consume_oauth_state(state)


def test_oauth_state_ttl_is_short():
    assert OAUTH_STATE_TTL <= 900


def test_exchange_code_requires_configured_provider(auth, monkeypatch):
    monkeypatch.delenv("QQ_APP_ID", raising=False)
    with pytest.raises(AuthError, match="不可用"):
        auth.exchange_code("qq", "code", "verifier")
