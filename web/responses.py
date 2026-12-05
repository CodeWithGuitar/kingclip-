"""Efficient media responses with HTTP byte-range support."""
from __future__ import annotations

import re
from email.utils import formatdate
from pathlib import Path
from urllib.parse import quote

from fastapi import Request, Response
from fastapi.responses import StreamingResponse


def ranged_file_response(
    path: Path,
    request: Request,
    *,
    media_type: str,
    filename: str,
    disposition: str = "inline",
    block_size: int = 1024 * 1024,
) -> Response:
    """Stream a file and support single byte ranges used by HTML video players."""
    target = Path(path)
    try:
        stat = target.stat()
    except OSError:
        return Response(status_code=404)
    size = stat.st_size
    if not target.is_file() or size <= 0:
        return Response(status_code=410)

    start = 0
    end = size - 1
    partial = False
    range_header = request.headers.get("range", "")
    if_range = request.headers.get("if-range")
    etag = f'"{stat.st_mtime_ns:x}-{size:x}"'
    if range_header and (not if_range or if_range == etag):
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
        if not match:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
            )
        first, last = match.groups()
        if not first and not last:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
            )
        if not first:
            suffix_length = int(last)
            if suffix_length <= 0:
                return Response(
                    status_code=416,
                    headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
                )
            start = max(0, size - suffix_length)
        else:
            start = int(first)
            if last:
                end = int(last)
        if start >= size or end < start:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
            )
        end = min(end, size - 1)
        partial = True

    length = end - start + 1
    safe_ascii = re.sub(
        r"[^A-Za-z0-9._-]",
        "_",
        filename.encode("ascii", "ignore").decode("ascii"),
    ) or "media"
    encoded = quote(filename, safe="")
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Content-Disposition": f"{disposition}; filename=\"{safe_ascii}\"; filename*=UTF-8''{encoded}",
        "ETag": etag,
        "Last-Modified": formatdate(stat.st_mtime, usegmt=True),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if partial:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"

    def stream():
        remaining = length
        with target.open("rb") as file:
            file.seek(start)
            while remaining > 0:
                block = file.read(min(block_size, remaining))
                if not block:
                    break
                remaining -= len(block)
                yield block

    return StreamingResponse(
        stream(),
        status_code=206 if partial else 200,
        media_type=media_type,
        headers=headers,
    )
