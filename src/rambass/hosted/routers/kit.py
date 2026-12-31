"""The recorded drum kit the grid plays (`rambass.kitsamples`): sent by the admin's PC, heard by
whoever is signed in. It is kept in the data folder and never in the image or the repository: the
plug-in's sounds are not ours to publish."""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from ...kitsamples import FILE, MANIFEST
from ..deps import CliUser, CurrentUser
from ..errors import ApiError

router = APIRouter(tags=["kit"])
#: A four-second cymbal is under 400 kB as FLAC.
MAX_FILE = 4 * 1024 * 1024


def _folder(request: Request) -> Path:
    return Path(request.app.state.settings.data_dir) / "kit"


def _named(name: str) -> str:
    if name != MANIFEST and not FILE.fullmatch(name):
        raise ApiError(404, "not_found", "There is no such drum sound.")
    return name


@router.get("/kit/{name}")
def get(name: str, request: Request, _user: CurrentUser) -> FileResponse:
    path = _folder(request) / _named(name)
    if not path.is_file():
        raise ApiError(404, "not_found", "There is no such drum sound.")
    if name == MANIFEST:
        return FileResponse(path, media_type="application/json",
                            headers={"Cache-Control": "no-cache"})
    # The name ends in what is in it, so it never changes under the same name.
    return FileResponse(path, media_type="audio/flac",
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.put("/cli/kit/{name}")
async def put(name: str, request: Request, _user: CliUser) -> dict:
    _named(name)
    data = bytearray()
    async for block in request.stream():
        data += block
        if len(data) > MAX_FILE:
            raise ApiError(413, "too_big", "This drum sound is too big.")
    folder = _folder(request)
    folder.mkdir(parents=True, exist_ok=True)
    named = _files_of(bytes(data), folder) if name == MANIFEST else None
    part = folder / f"{name}.part"
    part.write_bytes(data)
    os.replace(part, folder / name)
    if named is not None:       # the sounds of the list before this one
        for old in folder.glob("*.flac"):
            if old.name not in named:
                old.unlink(missing_ok=True)
    return {"name": name}


def _files_of(data: bytes, folder: Path) -> set[str]:
    """The files a list names, all of which must have arrived."""
    try:
        drums = json.loads(data)["drums"]
        named = {layer["file"] for layers in drums.values() for layer in layers}
        if not named or not all(FILE.fullmatch(f) and (folder / f).is_file() for f in named):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ApiError(400, "bad_kit", "This list of drum sounds names what is not there. Run "
                       "`rambass review samples --push` again.") from None
    return named
