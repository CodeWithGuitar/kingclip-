"""数据库层测试：建表幂等、事务回滚、外键约束。"""

from __future__ import annotations

import sqlite3

import pytest
from web.db import SCHEMA_VERSION, Database


@pytest.fixture()
def db(tmp_path):
    return Database(tmp_path / "test.db")


def test_schema_creates_all_tables(db):
    rows = db.query("SELECT name FROM sqlite_master WHERE type='table'")
    names = {row["name"] for row in rows}
    assert {
        "users",
        "sessions",
        "oauth_states",
        "projects",
        "media",
        "jobs",
        "edit_documents",
        "exports",
        "schema_meta",
    } <= names


def test_schema_version_recorded(db):
    row = db.query_one("SELECT value FROM schema_meta WHERE key='version'")
    assert row is not None
    assert row["value"] == str(SCHEMA_VERSION)


def test_reinit_is_idempotent(tmp_path):
    path = tmp_path / "same.db"
    first = Database(path)
    assert len(first.query("SELECT name FROM sqlite_master WHERE type='table'")) == 9
    second = Database(path)
    assert len(second.query("SELECT name FROM sqlite_master WHERE type='table'")) == 9


def test_transaction_rolls_back_on_error(db):
    db.execute(
        "INSERT INTO users(id, username, created_at) VALUES('u1','a',1.0)",
    )
    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute("INSERT INTO users(id, username, created_at) VALUES('u2','b',1.0)")
        raise RuntimeError("boom")
    rows = db.query("SELECT id FROM users ORDER BY id")
    assert [r["id"] for r in rows] == ["u1"]


def test_transaction_commits_on_success(db):
    with db.transaction() as conn:
        conn.execute("INSERT INTO users(id, username, created_at) VALUES('u1','a',1.0)")
    assert db.query_one("SELECT id FROM users WHERE id='u1'") is not None


def test_foreign_key_enforced(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO projects(id, user_id, name, created_at, updated_at) "
            "VALUES('p1','missing-user','x',1.0,1.0)"
        )


def test_cascade_delete_removes_sessions(db):
    db.execute("INSERT INTO users(id, username, created_at) VALUES('u1','a',1.0)")
    db.execute(
        "INSERT INTO sessions(id, user_id, created_at, expires_at) VALUES('s1','u1',1.0,2.0)"
    )
    db.execute("DELETE FROM users WHERE id='u1'")
    assert db.query_one("SELECT id FROM sessions WHERE id='s1'") is None


def test_unique_username(db):
    db.execute("INSERT INTO users(id, username, created_at) VALUES('u1','dup',1.0)")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO users(id, username, created_at) VALUES('u2','dup',1.0)")


def test_member_until_column_exists(db):
    db.execute("INSERT INTO users(id, username, created_at) VALUES('u1','a',1.0)")
    row = db.query_one("SELECT member_until FROM users WHERE id='u1'")
    assert row["member_until"] == 0


def test_migration_adds_missing_column(tmp_path):
    """模拟旧库：users 表没有 member_until，打开后必须自动补列。"""
    import sqlite3

    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, "
        "display_name TEXT NOT NULL DEFAULT '', password_hash TEXT NOT NULL DEFAULT '', "
        "provider TEXT NOT NULL DEFAULT 'local', provider_uid TEXT NOT NULL DEFAULT '', "
        "created_at REAL NOT NULL)"
    )
    conn.execute("INSERT INTO users(id, username, created_at) VALUES('old','legacy',1.0)")
    conn.commit()
    conn.close()

    db = Database(path)
    row = db.query_one("SELECT member_until FROM users WHERE id='old'")
    assert row is not None
    assert row["member_until"] == 0
