"""Ramba Player for download: `GET /player.json` says which version is the newest, and
`GET /player/<version>` sends the browser, or the player itself, to its installer.

Public, because the player does not sign in, and nothing in it is private: it is built from the
public repository. GitHub Actions publishes every tested version as a release there
(`.github/workflows/player.yml`), so a new player needs no deploy of the site, and 100 MB of
installer never go through it.
"""

from __future__ import annotations

import logging
import re
import threading
import time

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse

from .errors import ApiError

log = logging.getLogger("live.player")
router = APIRouter()
RELEASES = "https://github.com/paolodona/rambass-live/releases"
KEEP = 300.0  # seconds: somebody pressing the button again does not ask GitHub again
AGAIN = 30.0  # and after a failure
VERSION = r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}"


class Newest:
    """What GitHub said last. The old answer stays good while GitHub does not answer."""

    def __init__(self, http: httpx.Client | None = None) -> None:
        self._http = http or httpx.Client(timeout=10, follow_redirects=True)
        self._lock = threading.Lock()
        self._found: dict | None = None
        self._next = 0.0

    def get(self) -> dict | None:
        with self._lock:
            if time.monotonic() >= self._next:
                try:
                    answer = self._http.get(f"{RELEASES}/latest/download/player.json")
                    answer.raise_for_status()
                    self._found = _checked(answer.json())
                    self._next = time.monotonic() + KEEP
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    log.warning("no answer about the newest player: %s", type(exc).__name__)
                    self._next = time.monotonic() + AGAIN
            return self._found


def _checked(data: dict) -> dict:
    version, sha, size = str(data["version"]), str(data["sha256"]), int(data["bytes"])
    if not (re.fullmatch(VERSION, version) and re.fullmatch(r"[0-9a-f]{64}", sha) and size > 0):
        raise ValueError("not a description of the player")
    return {"version": version, "bytes": size, "sha256": sha, "made": str(data.get("made", ""))}


@router.get("/player.json")
def newest(request: Request, response: Response) -> dict:
    found = request.app.state.player.get()
    if found is None:
        raise ApiError(404, "not_found", "The player cannot be downloaded here right now.")
    response.headers["Cache-Control"] = "no-store"
    return {**found, "url": f"/player/{found['version']}"}


@router.get("/player/{version}", include_in_schema=False)
def installer(version: str) -> Response:
    if not re.fullmatch(VERSION, version):
        raise ApiError(404, "not_found", "There is no such version.")
    return RedirectResponse(
        f"{RELEASES}/download/player-v{version}/Ramba-Player-Setup-{version}.exe",
        status_code=302, headers={"Cache-Control": "no-store"})


__all__ = ["Newest", "router"]
