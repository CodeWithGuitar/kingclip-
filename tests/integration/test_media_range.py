"""HTTP byte-range behaviour for large source and output videos."""
from __future__ import annotations

import asyncio

from fastapi.responses import StreamingResponse
from starlette.requests import Request

from web.responses import ranged_file_response


def _request(range_header: str = "") -> Request:
    headers = [(b"range", range_header.encode("ascii"))] if range_header else []
    return Request({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": "/video",
        "raw_path": b"/video", "query_string": b"", "headers": headers,
        "client": ("127.0.0.1", 12345), "server": ("testserver", 80),
    })


def _body(response) -> bytes:
    if not isinstance(response, StreamingResponse):
        return response.body
    async def collect() -> bytes:
        return b"".join([part async for part in response.body_iterator])
    return asyncio.run(collect())


def test_video_range_returns_exact_requested_bytes(tmp_path):
    source = tmp_path / "source.mp4"
    payload = bytes(range(256)) * 32
    source.write_bytes(payload)
    response = ranged_file_response(source, _request("bytes=100-199"),
                                    media_type="video/mp4", filename="sample.mp4")
    assert response.status_code == 206
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-range"] == f"bytes 100-199/{len(payload)}"
    assert response.headers["content-length"] == "100"
    assert _body(response) == payload[100:200]


def test_video_range_supports_suffix_and_open_ended_ranges(tmp_path):
    source = tmp_path / "source.mp4"
    payload = b"abcdefghijklmnopqrstuvwxyz"
    source.write_bytes(payload)
    suffix = ranged_file_response(source, _request("bytes=-5"),
                                  media_type="video/mp4", filename="sample.mp4")
    assert suffix.status_code == 206
    assert _body(suffix) == b"vwxyz"
    tail = ranged_file_response(source, _request("bytes=20-"),
                                media_type="video/mp4", filename="sample.mp4")
    assert tail.status_code == 206
    assert _body(tail) == payload[20:]


def test_invalid_video_range_returns_416(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"small-video")
    response = ranged_file_response(source, _request("bytes=999-1000"),
                                    media_type="video/mp4", filename="sample.mp4")
    assert response.status_code == 416
    assert response.headers["content-range"] == "bytes */11"


def test_full_video_response_streams_without_loading_entire_file(tmp_path):
    source = tmp_path / "source.mp4"
    payload = b"complete-video"
    source.write_bytes(payload)
    response = ranged_file_response(source, _request(),
                                    media_type="video/mp4", filename="sample.mp4")
    assert response.status_code == 200
    assert response.headers["content-length"] == str(len(payload))
    assert _body(response) == payload
