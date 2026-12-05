"""分片上传测试：会话、分片、合并、续传、归属、清理。

这是 2026-12-05 的修复：
原来一个大文件塞进单个 multipart 请求，线上 1.2MB/s 的速度下
500MB 要传 7 分钟，移动网络必然中断，而且中断后整份重传。
用户反馈「之前五六百 MB 能传，现在不行」就是这个原因。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from web.app import create_app
from web.chunk_upload import CHUNK_SIZE, ChunkUploadError, ChunkUploadManager


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "web")
    with TestClient(app) as c:
        c.post(
            "/api/v1/auth/register",
            json={"username": "chunkuser", "password": "password123"},
        )
        yield c
    app.state.manager.shutdown()
    app.state.oneclick.shutdown()


def test_chunk_roundtrip(tmp_path):
    """分片 → 合并 → 内容一致。"""
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    payload = bytes(range(256)) * 40000  # 约 10MB
    session = mgr.start(user_id="u1", filename="match.mp4", total_size=len(payload))

    for index in range(session.total_chunks):
        begin = index * session.chunk_size
        part = payload[begin : begin + session.chunk_size]
        mgr.put_chunk(
            session_id=session.id, user_id="u1", index=index, data=part
        )

    merged = mgr.complete(session_id=session.id, user_id="u1")
    assert merged.read_bytes() == payload

    # 模拟第一次 complete 已成功、但客户端没有收到响应而重试。
    merged_again = mgr.complete(session_id=session.id, user_id="u1")
    assert merged_again == merged
    assert merged_again.read_bytes() == payload


def test_resume_skips_received_chunks(tmp_path):
    """断线后能查到已收到的分片，只传缺的那些。"""
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    payload = b"x" * (CHUNK_SIZE * 3 + 100)
    session = mgr.start(user_id="u1", filename="a.mp4", total_size=len(payload))

    # 只传前两片就"断线"
    for index in range(2):
        begin = index * session.chunk_size
        mgr.put_chunk(
            session_id=session.id, user_id="u1", index=index,
            data=payload[begin : begin + session.chunk_size],
        )

    # 重新读会话（模拟客户端重连后的状态查询）
    reloaded = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    snapshot = reloaded.get(session.id, "u1").snapshot()
    assert snapshot["received_chunks"] == [0, 1]
    assert snapshot["complete"] is False
    assert snapshot["total_chunks"] == 4


def test_chunk_is_idempotent(tmp_path):
    """同一片重复传是允许的（客户端重试）。"""
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    payload = b"y" * (CHUNK_SIZE + 10)
    session = mgr.start(user_id="u1", filename="a.mp4", total_size=len(payload))
    part = payload[: session.chunk_size]
    first = mgr.put_chunk(session_id=session.id, user_id="u1", index=0, data=part)
    second = mgr.put_chunk(session_id=session.id, user_id="u1", index=0, data=part)
    assert first["received_count"] == second["received_count"] == 1
    # 补上第二片才能合并
    mgr.put_chunk(
        session_id=session.id, user_id="u1", index=1,
        data=payload[session.chunk_size :],
    )
    merged = mgr.complete(session_id=session.id, user_id="u1")
    assert merged.read_bytes() == payload


def test_wrong_chunk_size_rejected(tmp_path):
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    session = mgr.start(user_id="u1", filename="a.mp4", total_size=CHUNK_SIZE * 2)
    with pytest.raises(ChunkUploadError, match="完整送达"):
        mgr.put_chunk(session_id=session.id, user_id="u1", index=0, data=b"short")


def test_out_of_range_index_rejected(tmp_path):
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    session = mgr.start(user_id="u1", filename="a.mp4", total_size=1000)
    with pytest.raises(ChunkUploadError, match="超出范围"):
        mgr.put_chunk(session_id=session.id, user_id="u1", index=99, data=b"x" * 1000)


def test_complete_with_missing_chunks_rejected(tmp_path):
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    session = mgr.start(user_id="u1", filename="a.mp4", total_size=CHUNK_SIZE * 2)
    mgr.put_chunk(
        session_id=session.id, user_id="u1", index=0, data=b"a" * session.chunk_size
    )
    with pytest.raises(ChunkUploadError, match="完整传到服务器"):
        mgr.complete(session_id=session.id, user_id="u1")


def test_session_is_scoped_to_owner(tmp_path):
    """别人拿到 session_id 也用不了。"""
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    session = mgr.start(user_id="u1", filename="a.mp4", total_size=1000)
    with pytest.raises(ChunkUploadError, match="不存在或已过期"):
        mgr.get(session.id, "u2")


def test_bad_filename_rejected(tmp_path):
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    for bad in ["../../etc/passwd", "note.txt", "", ".."]:
        with pytest.raises(ChunkUploadError):
            mgr.start(user_id="u1", filename=bad, total_size=1000)


def test_oversize_file_rejected(tmp_path):
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=1024 * 1024)
    with pytest.raises(ChunkUploadError, match="超出当前服务端可处理范围"):
        mgr.start(user_id="u1", filename="a.mp4", total_size=10 * 1024 * 1024)


def test_session_id_traversal_rejected(tmp_path):
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=1024 * 1024)
    for bad in ["../../etc", "..", "a/b", "a\\b"]:
        with pytest.raises(ChunkUploadError):
            mgr.get(bad, "u1")


def test_expired_sessions_swept(tmp_path):
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    session = mgr.start(user_id="u1", filename="a.mp4", total_size=1000)
    assert mgr.sweep_expired(ttl_sec=0) == 1
    with pytest.raises(ChunkUploadError):
        mgr.get(session.id, "u1")


def test_api_requires_login(tmp_path):
    app = create_app(tmp_path / "web")
    try:
        with TestClient(app) as c:
            resp = c.post(
                "/api/upload/start",
                json={"filename": "a.mp4", "total_size": 1000},
            )
        assert resp.status_code == 401
    finally:
        app.state.manager.shutdown()
        app.state.oneclick.shutdown()


def test_api_chunk_roundtrip(client):
    """走 HTTP 接口完整跑一遍。"""
    payload = b"z" * (CHUNK_SIZE + 2048)
    start = client.post(
        "/api/upload/start",
        json={"filename": "match.mp4", "total_size": len(payload)},
    )
    assert start.status_code == 200, start.text
    session = start.json()

    for index in range(session["total_chunks"]):
        begin = index * session["chunk_size"]
        part = payload[begin : begin + session["chunk_size"]]
        resp = client.post(
            f"/api/upload/{session['session_id']}/chunk/{index}", content=part
        )
        assert resp.status_code == 200, resp.text

    done = client.post(f"/api/upload/{session['session_id']}/complete")
    assert done.status_code == 200, done.text
    assert done.json()["size"] == len(payload)


def test_api_status_supports_resume(client):
    payload = b"q" * (CHUNK_SIZE * 2)
    start = client.post(
        "/api/upload/start",
        json={"filename": "a.mp4", "total_size": len(payload)},
    ).json()
    sid = start["session_id"]
    client.post(
        f"/api/upload/{sid}/chunk/0", content=payload[: start["chunk_size"]]
    )
    status = client.get(f"/api/upload/{sid}").json()
    assert status["received_chunks"] == [0]
    assert status["complete"] is False




def test_main_jobs_accept_chunked_video_sessions(client, tmp_path):
    """主工作台的「开始剪辑」必须能接收已分片合并的视频。"""
    payload = b"chunked-main-upload-" * 4096
    start = client.post(
        "/api/upload/start",
        json={"filename": "main-flow.mp4", "total_size": len(payload)},
    )
    assert start.status_code == 200, start.text
    session_id = start.json()["session_id"]

    chunk = client.post(
        f"/api/upload/{session_id}/chunk/0",
        content=payload,
    )
    assert chunk.status_code == 200, chunk.text
    complete = client.post(f"/api/upload/{session_id}/complete")
    assert complete.status_code == 200, complete.text

    response = client.post(
        "/api/jobs",
        data={"video_sessions": session_id, "anchor": "kills"},
        headers={"Idempotency-Key": "main-flow-chunked-test"},
    )
    assert response.status_code == 202, response.text

    copied_files = list((tmp_path / "web" / "uploads").glob("*/*.mp4"))
    assert len(copied_files) == 1
    assert copied_files[0].read_bytes() == payload


def test_chunk_upload_accepts_audio_assets(tmp_path):
    """主剪辑流程选择背景音乐时，也能通过同一分片接口传送。"""
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    session = mgr.start(user_id="u1", filename="bgm.mp3", total_size=2048)
    assert session.filename == "bgm.mp3"


def test_oneclick_accepts_chunk_sessions(client):
    """分片上传的文件必须能直接用于一键精剪。"""
    payload = b"w" * (1024 * 64)
    start = client.post(
        "/api/upload/start",
        json={"filename": "match.mp4", "total_size": len(payload)},
    ).json()
    sid = start["session_id"]
    for index in range(start["total_chunks"]):
        begin = index * start["chunk_size"]
        client.post(
            f"/api/upload/{sid}/chunk/{index}",
            content=payload[begin : begin + start["chunk_size"]],
        )
    client.post(f"/api/upload/{sid}/complete")

    ref = client.post(
        "/api/upload/start",
        json={"filename": "ref.mp4", "total_size": len(payload)},
    ).json()
    rid = ref["session_id"]
    for index in range(ref["total_chunks"]):
        begin = index * ref["chunk_size"]
        client.post(
            f"/api/upload/{rid}/chunk/{index}",
            content=payload[begin : begin + ref["chunk_size"]],
        )
    client.post(f"/api/upload/{rid}/complete")

    resp = client.post(
        "/api/oneclick",
        data={
            "video_sessions": sid,
            "reference_session": rid,
            "anchor": "kills",
        },
    )
    # 202 建了任务；400 表示识别不到高光（用的是假数据），都说明上传链路通了
    assert resp.status_code in (202, 400), resp.text


def test_chunk_hash_mismatch_is_rejected_without_marking_part_received(tmp_path):
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    payload = b"integrity-check"
    session = mgr.start(
        user_id="u1", filename="hash.mp4", total_size=len(payload),
        chunk_size=max(CHUNK_SIZE, len(payload)),
    )
    with pytest.raises(ChunkUploadError, match="校验"):
        mgr.put_chunk(
            session_id=session.id, user_id="u1", index=0, data=payload,
            expected_sha256="0" * 64,
        )
    assert mgr.get(session.id, "u1").received == set()


def test_upload_session_attaches_completed_media_without_consuming_session(tmp_path):
    mgr = ChunkUploadManager(tmp_path, max_file_bytes=100 * 1024 * 1024)
    payload = b"media-content" * 200
    session = mgr.start(
        user_id="u1", filename="attach.mp4", total_size=len(payload),
        chunk_size=max(CHUNK_SIZE, len(payload)),
    )
    mgr.put_chunk(session_id=session.id, user_id="u1", index=0, data=payload)
    mgr.complete(session_id=session.id, user_id="u1")
    target = tmp_path / "uploads" / "job1" / "attach.mp4"
    attached = mgr.attach(session_id=session.id, user_id="u1", destination=target)
    assert attached.read_bytes() == payload
    assert mgr.merged_path(session_id=session.id, user_id="u1").read_bytes() == payload
