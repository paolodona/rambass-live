"""How much a request may send, decided before anybody has said who they are.

FastAPI reads and parses a JSON body before it runs a route's dependencies, so the sign-in and
same-origin checks come too late: 30 MB of JSON from a stranger costs hundreds of MB of memory.
This sits outside everything else. The few routes that take a file read it as a stream, after
their own checks, and count it themselves.
"""

from __future__ import annotations

import json
import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: The longest thing anybody types is the notes of a song, 20,000 letters.
MAX_BODY = 256 * 1024
#: `PUT` only: the parts of an upload, one small file from `rambass push`, and a drum sound.
STREAMS = re.compile(r"/api/v1/((cli/(worker/)?)?uploads/[^/]+/chunks/[^/]+|cli/(file|kit/[^/]+))")
REFUSAL = json.dumps({"error": "too_big", "message": "This is more than the site can take in one "
                      "go."}).encode()


class BodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or (
                scope["method"] == "PUT" and STREAMS.fullmatch(scope["path"])):
            await self.app(scope, receive, send)
            return
        headers = {name.lower(): value for name, value in scope["headers"]}
        length = headers.get(b"content-length", b"0")
        if not length.isdigit() or int(length) > MAX_BODY:
            await _refuse(send)
            return
        if length.strip(b"0") == b"" and b"transfer-encoding" not in headers:
            await self.app(scope, receive, send)
            return

        # At most MAX_BODY is held here, so a body without a length is counted as it comes.
        held: list[Message] = []
        size, more = 0, True
        while more:
            message = await receive()
            held.append(message)
            size += len(message.get("body", b""))
            more = message["type"] == "http.request" and message.get("more_body", False)
            if size > MAX_BODY:
                await _refuse(send)
                return
        held.reverse()

        async def replay() -> Message:
            return held.pop() if held else await receive()

        await self.app(scope, replay, send)


async def _refuse(send: Send) -> None:
    await send({"type": "http.response.start", "status": 413, "headers": [
        (b"content-type", b"application/json"), (b"cache-control", b"no-store"),
        (b"x-content-type-options", b"nosniff"), (b"connection", b"close"),
        (b"content-length", str(len(REFUSAL)).encode())]})
    await send({"type": "http.response.body", "body": REFUSAL})
