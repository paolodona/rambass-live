"""The `/web` mount: an allow-list of what the site needs, not a window onto `web/`.

`web/` also holds the node tests (`web/tests/`) and notes, which are not for a browser. A
request is served only when every path segment is a visible name other than `tests` and the
extension is one the site loads; everything else is a plain 404.
"""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

ALLOWED_EXTENSIONS = frozenset(
    {".js", ".mjs", ".css", ".html", ".woff2", ".wasm", ".json", ".webmanifest", ".svg", ".png",
     ".jpg", ".webp", ".ico", ".flac"})
DENIED_SEGMENTS = frozenset({"tests"})


def is_servable(path: str) -> bool:
    segments = [s for s in path.replace("\\", "/").split("/") if s]
    if not segments:
        return False
    if any(s.startswith(".") or s.lower() in DENIED_SEGMENTS for s in segments):
        return False
    name = segments[-1]
    dot = name.rfind(".")
    return dot > 0 and name[dot:] in ALLOWED_EXTENSIONS  # case-sensitive: `.JS` is not an asset


class ShellStatic(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        if not is_servable(path):
            raise HTTPException(status_code=404)
        response = await super().get_response(path, scope)
        # Fonts never change under the same name; everything else is the app itself and must
        # be re-checked on every load (a 304 off the ETag costs almost nothing), or a browser
        # keeps running the previous deploy until its cache expires.
        response.headers["Cache-Control"] = (
            "public, max-age=604800" if path.endswith(".woff2") else "no-cache"
        )
        return response
