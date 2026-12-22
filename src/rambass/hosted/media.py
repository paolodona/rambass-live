"""Sending a file: Range, caching, and content types a browser cannot be tricked with."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

from fastapi import Response
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from ..songfiles import suffix

#: `private` keeps Cloudflare from holding one band member's copy for anybody who asks.
IMMUTABLE = "private, max-age=31536000, immutable"
REVALIDATE = "private, no-cache"
CHUNK = 256 * 1024

TYPES = {
    ".wav": "audio/wav", ".aif": "audio/aiff", ".aiff": "audio/aiff", ".flac": "audio/flac",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".opus": "audio/ogg",
    ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp",
    ".mid": "audio/midi", ".midi": "audio/midi",
    ".yaml": "text/plain; charset=utf-8", ".yml": "text/plain; charset=utf-8",
    ".srt": "text/plain; charset=utf-8", ".vtt": "text/vtt; charset=utf-8",
    ".lrc": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8",
    ".ass": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8",
}


def parse_byte_range(header: str, size: int) -> tuple[int, int] | tuple[()] | None:
    """``(start, stop)`` for a single ``bytes=`` range. ``None``: nothing usable, send it all
    (RFC 9110). ``()``: well formed but past the end, which is a 416."""
    units, _, spec = (header or "").partition("=")
    if units.strip().lower() != "bytes" or "," in spec:
        return None
    first, sep, last = (part.strip() for part in spec.partition("-"))
    if not sep or not (first or last) or not (first + last).isascii() \
            or not (first + last).isdigit():
        return None
    if first:
        start, stop = int(first), size if not last else min(size, int(last) + 1)
        if last and int(last) < start:
            return None
    else:
        start, stop = max(0, size - int(last)), size
    return (start, stop) if start < min(stop, size) else ()


def _chunks(handle: BinaryIO, start: int, stop: int) -> Iterator[bytes]:
    with handle:
        handle.seek(start)
        left = stop - start
        while left > 0 and (data := handle.read(min(CHUNK, left))):
            left -= len(data)
            yield data


def send(handle: BinaryIO, size: int, *, name: str, etag: str, cache: str,
         range_header: str | None = None, if_none_match: str | None = None,
         if_range: str | None = None, head: bool = False) -> Response:
    """The open file (closed when sent): 200, 206, 304 or 416."""
    tag = f'"{etag}"'
    kind = TYPES.get(suffix(name))
    headers = {
        "ETag": tag, "Cache-Control": cache, "Accept-Ranges": "bytes",
        # Opened on its own, nothing a band member uploads may run as part of this site.
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; media-src 'self'; sandbox",
        "Content-Disposition": f"{'inline' if kind else 'attachment'}; "
                               f"filename*=UTF-8''{quote(Path(name).name)}",
    }
    if if_none_match and tag in [t.strip().removeprefix("W/") for t in if_none_match.split(",")]:
        handle.close()
        return Response(status_code=304, headers=headers)
    # A resumed download of a file that has changed since must start over, not be spliced.
    usable = range_header if not if_range or if_range.strip() == tag else None
    wanted = parse_byte_range(usable or "", size)
    if wanted == ():
        handle.close()
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}",
                                                  "Cache-Control": "no-store"})
    start, stop = wanted or (0, size)
    headers["Content-Length"] = str(stop - start)
    if wanted:
        headers["Content-Range"] = f"bytes {start}-{stop - 1}/{size}"
    status = 206 if wanted else 200
    media_type = kind or "application/octet-stream"
    if head:
        handle.close()
        return Response(status_code=status, headers=headers, media_type=media_type)
    # The background task closes the file when the browser goes away before the first byte.
    return StreamingResponse(_chunks(handle, start, stop), status_code=status, headers=headers,
                             media_type=media_type, background=BackgroundTask(handle.close))
