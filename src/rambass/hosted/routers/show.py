"""`GET /show`: whether the gig can be played, and `GET /show/export`: all of it in one zip."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from ..deps import CurrentUser, Db, StoreDep
from ..errors import ApiError
from ..gigfile import gig_file
from ..page import People
from ..show import export, show_page
from ..zipstream import ZipStream

router = APIRouter(tags=["show"])
#: The repo's own script; the Dockerfile puts it in the same place.
SCRIPTS = Path(__file__).resolve().parents[4] / "reaper" / "scripts"
Name = Query(default=None, max_length=100)


def _no_list() -> ApiError:
    return ApiError(404, "not_found", "There is no such setlist.")


@router.get("/show")
def get_show(db: Db, store: StoreDep, _user: CurrentUser, setlist: str | None = Name) -> dict:
    found = show_page(store, People.read(db), setlist)
    if found is None:
        if setlist is not None:
            raise _no_list()
        return {"setlists": [], "chosen": None, "title": "The show", "gap_seconds": 0, "songs": [],
                "seconds": 0, "unknown": [], "cut": [], "export": {"files": 0, "bytes": 0}}
    return found


@router.get("/show/export")
def get_export(request: Request, db: Db, store: StoreDep, _user: CurrentUser,
               setlist: str | None = Name, click: bool = True) -> StreamingResponse:
    found = export(store, People.read(db), setlist, SCRIPTS, click)
    if found is None:
        raise _no_list()
    return _send(*found)


@router.get("/show/gig")
def get_gig(store: StoreDep, _user: CurrentUser, setlist: str | None = Name) -> StreamingResponse:
    """The gig file, for the player on stage (docs/gig-player.md)."""
    if (found := gig_file(store, setlist)) is None:
        raise _no_list()
    return _send(*found)


def _send(stream: ZipStream, name: str) -> StreamingResponse:
    return StreamingResponse(iter(stream), media_type="application/zip", headers={
        "Content-Length": str(stream.length), "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="{name}"',
        "X-Content-Type-Options": "nosniff",
        # nginx would otherwise collect gigabytes on its own disk before passing them on.
        "X-Accel-Buffering": "no"})
