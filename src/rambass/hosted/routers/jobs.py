"""Starting, following and stopping what the site makes, whether the PC is there, and the
outline of a recording. The rules are in `hosted/jobs.py`."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from ...songfiles import AUDIO, suffix
from .. import media
from ..deps import CurrentUser, StoreDep, require_same_origin
from ..errors import ApiError
from ..jobs import shape
from .songs import SongDep

router = APIRouter(tags=["jobs"], dependencies=[Depends(require_same_origin)])
SONG = "/songs/{album}/{folder}"
#: How long the outline of a recording is waited for before the page is told to ask again.
PATIENCE_S = 8.0


class NewJob(BaseModel):
    kind: str = Field(max_length=40)
    params: dict[str, Any] = Field(default_factory=dict)


@router.post(SONG + "/jobs", status_code=201)
def start(request: Request, album: str, folder: str, body: NewJob, _song: SongDep,
          user: CurrentUser) -> dict:
    jobs = request.app.state.jobs
    return shape(jobs.enqueue(f"{album}/{folder}", body.kind, body.params, user.name))


@router.get(SONG + "/jobs")
def of_song(request: Request, album: str, folder: str, song: SongDep, _user: CurrentUser) -> dict:
    """`{jobs, kinds, worker}`: the newest job of each kind, what can be started and why not,
    and whether the PC is there."""
    jobs = request.app.state.jobs
    return {"jobs": [shape(row) for row in jobs.of_song(f"{album}/{folder}")],
            "kinds": jobs.offers(song), "worker": _worker(jobs)}


@router.get("/jobs/{job_id}")
def follow(request: Request, job_id: str, _user: CurrentUser) -> dict:
    return shape(request.app.state.jobs.get(job_id))


@router.delete("/jobs/{job_id}")
def cancel(request: Request, job_id: str, _user: CurrentUser) -> dict:
    return shape(request.app.state.jobs.cancel(job_id))


def _worker(jobs) -> dict:
    found = jobs.worker()
    return {"online": found["online"], "last_seen": found["last_seen"]}


@router.get("/worker")
def worker(request: Request, _user: CurrentUser) -> dict:
    return _worker(request.app.state.jobs)


@router.get(SONG + "/peaks")
def peaks(request: Request, album: str, folder: str, path: str, store: StoreDep,
          _user: CurrentUser, _song: SongDep, v: str | None = None) -> Response:
    """`{rate, seconds, peaks}` (`hosted/peaks.py`), or 202 while it is being made."""
    ref = f"{album}/{folder}"
    if suffix(path) not in AUDIO:
        raise ApiError(422, "not_audio", "There is nothing to draw in this file.")
    sha = store.version(ref, path)
    if sha is None:
        raise ApiError(404, "not_found", "This file is not there.")
    found = request.app.state.peaks.get(ref, path, sha, PATIENCE_S)
    if found is None:
        if request.app.state.peaks.failed(sha):
            raise ApiError(422, "peaks_failed",
                           "This file cannot be drawn. It may be damaged.")
        return JSONResponse({"status": "preparing"}, status_code=202,
                            headers={"Retry-After": "2", "Cache-Control": "no-store"})
    return FileResponse(found, media_type="application/json", headers={
        "Cache-Control": media.IMMUTABLE if v == sha else media.REVALIDATE})
