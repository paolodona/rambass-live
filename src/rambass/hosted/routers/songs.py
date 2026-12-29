"""One song: its page, its files, its facts and its history."""

from __future__ import annotations

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ...manifest import Song
from ...project import ProjectError
from ...songfiles import AUDIO, suffix
from ...timeline import parse_time_signature
from .. import media
from ..db.models import FileVersion
from ..deps import CurrentUser, Db, StoreDep, require_same_origin
from ..drum_edits import after_restore
from ..drum_jobs import RESTORED, build
from ..errors import ApiError
from ..lyrics_jobs import follow_count_in
from ..page import song_page
from ..pitch import clip_shift
from ..previews import DIRECT, copy_name
from ..store import UNREADABLE, Store, StoreError

log = logging.getLogger(__name__)

router = APIRouter(prefix="/songs/{album}/{folder}", tags=["songs"],
                   dependencies=[Depends(require_same_origin)])


def get_song(album: str, folder: str, store: StoreDep) -> Song:
    return store.song(album, folder)


SongDep = Annotated[Song, Depends(get_song)]


def version_shape(row: FileVersion) -> dict:
    return row.model_dump(exclude={"seq"})


@router.get("")
def get_page(request: Request, db: Db, user: CurrentUser, song: SongDep) -> dict:
    return song_page(request.app, db, song, user)


def send_file(request: Request, store: Store, ref: str, path: str, v: str | None) -> Response:
    if v is not None and v != store.version(ref, path):
        # An earlier version, if this file ever had it and it was small enough to keep.
        old = store.blob(v) if any(
            row.sha256 == v for row in store.history(ref, path, limit=1000)) else None
        if old is None:
            store.open(ref, path)[0].close()  # a file that is not there says so itself
            raise ApiError(404, "gone", "This version is not kept. Load the page again.")
        handle, sha, size = old.open("rb"), v, old.stat().st_size
    else:
        handle, sha, stat = store.open(ref, path)
        size = stat.st_size
    return media.send(handle, size, name=path, etag=sha,
                      cache=media.IMMUTABLE if v == sha else media.REVALIDATE,
                      **_conditions(request))


def _conditions(request: Request) -> dict:
    return {"range_header": request.headers.get("range"),
            "if_none_match": request.headers.get("if-none-match"),
            "if_range": request.headers.get("if-range"), "head": request.method == "HEAD"}


@router.api_route("/file", methods=["GET", "HEAD"])
def get_file(request: Request, album: str, folder: str, path: str, store: StoreDep,
             _user: CurrentUser, v: str | None = None) -> Response:
    return send_file(request, store, f"{album}/{folder}", path, v)


@router.api_route("/preview", methods=["GET", "HEAD"])
def get_preview(request: Request, album: str, folder: str, path: str, store: StoreDep,
                _user: CurrentUser, v: str | None = None,
                shift: Annotated[int, Query(ge=-12, le=12)] = 0) -> Response:
    """`shift` not 0 asks for the pitch of the gig; how far, and whether this file moves at all,
    is the server's (`pitch.clip_shift`), as for a drum clip."""
    ref = f"{album}/{folder}"
    if suffix(path) not in AUDIO:
        raise ApiError(422, "not_audio", "There is nothing to listen to in this file.")
    if shift:
        try:
            shift = clip_shift(store.song(album, folder), path, shift)
        except (*UNREADABLE, StoreError, OSError):
            shift = 0  # a song.yaml that does not load: nobody can say how far
    if suffix(path) in DIRECT and not shift:
        return send_file(request, store, ref, path, None)
    sha = store.version(ref, path)
    if sha is None:
        raise ApiError(404, "not_found", "This file is not there.")
    previews = request.app.state.previews
    ready = previews.ready(sha, shift)
    if ready is None:
        if previews.failed(sha, shift):
            raise ApiError(422, "preview_failed",
                           "This file could not be prepared for listening. It may be damaged.")
        previews.request(ref, path, sha, shift=shift)
        return JSONResponse({"status": "preparing"}, status_code=202,
                            headers={"Retry-After": "2", "Cache-Control": "no-store"})
    try:
        handle = ready.open("rb")
    except FileNotFoundError:  # trimmed this very moment
        raise ApiError(503, "try_again", "Try that again.") from None
    previews.heard(ready)
    return media.send(handle, ready.stat().st_size, name=f"{path.rpartition('.')[0]}.m4a",
                      etag=f"{copy_name(sha, shift)}-m4a",
                      cache=media.IMMUTABLE if v == sha else media.REVALIDATE,
                      **_conditions(request))


class Facts(BaseModel):
    base_version: str
    bpm: float | None = Field(default=None, gt=20, le=300)
    key: str | None = Field(default=None, max_length=40)
    tuning: int | None = Field(default=None, ge=-12, le=12)
    recording_tuning: Annotated[int, Field(ge=-12, le=12)] | Literal["unknown"] | None = None
    #: The chord shapes played on the record. "" is "the same as `key`".
    recording_key: str | None = Field(default=None, max_length=40)
    bars: int | None = Field(default=None, ge=0, le=2000)
    count_in_bars: int | None = Field(default=None, ge=0, le=16)
    time_signature: str | None = Field(default=None, pattern=r"^\d{1,2}/(1|2|4|8|16)$")
    notes: str | None = Field(default=None, max_length=20_000)
    #: How the drums go on the click: "" the transcription's own reading, "map" by the beats
    #: found in the recording (`drums.placement`, `hosted/place_jobs.py`).
    drum_placement: Literal["", "map", "own"] | None = None


@router.patch("/facts")
def patch_facts(request: Request, album: str, folder: str, body: Facts, store: StoreDep, db: Db,
                user: CurrentUser) -> dict:
    def edit(song: Song) -> None:
        if body.time_signature is not None:
            song.time_signature = parse_time_signature(body.time_signature)
        for name in ("bpm", "key", "recording_key", "tuning", "bars", "count_in_bars", "notes"):
            if (value := getattr(body, name)) is not None:
                setattr(song, name, value.strip() if name in ("key", "recording_key") else value)
        if body.drum_placement is not None:
            song.drum_placement = body.drum_placement
        if body.recording_tuning is not None:
            song.recording_tuning = (None if body.recording_tuning == "unknown"
                                     else body.recording_tuning)
        # Not a manifest problem (a hand-edited one must still load), but not saved from here:
        # only when the keys are what is being said, so a song with one can still change its bpm.
        if (body.key is not None or body.recording_key is not None) \
                and (problem := song.recording_pitch().problem):
            raise ProjectError(problem)

    before = store.song(album, folder)
    store.edit_song(f"{album}/{folder}", edit, author=user.name, base_version=body.base_version,
                    note="Song facts")
    follow_count_in(store, f"{album}/{folder}", before, store.song(album, folder), user.name)
    return song_page(request.app, db, store.song(album, folder), user)


@router.get("/history")
def get_history(album: str, folder: str, store: StoreDep, _user: CurrentUser, _song: SongDep,
                path: str | None = None, limit: int = 50) -> dict:
    rows = store.history(f"{album}/{folder}", path, limit=max(1, min(limit, 500)))
    return {"versions": [version_shape(row) for row in rows]}


class Restore(BaseModel):
    version_id: str


@router.post("/restore")
def restore(request: Request, album: str, folder: str, body: Restore, store: StoreDep,
            user: CurrentUser, before: SongDep) -> dict:
    """`song.yaml` is more than one file: the notes on the drums follow it, and the drum part is
    made again when it is not what the song says now."""
    ref = f"{album}/{folder}"
    row = store.restore(ref, body.version_id, author=user.name)
    remaking = row.path == "song.yaml" and drums_follow(request, store, ref, before, user.name)
    return {**version_shape(row), "remaking": ["drums"] if remaking else []}


def drums_follow(request: Request, store: Store, ref: str, before: Song, author: str) -> bool:
    after = store.song(*ref.split("/"))
    if after.drums_origin in ("a-cappella", "backing-track"):
        return False
    try:
        with store.lock(ref):
            built = build(after, store.project)
            if built is None:
                return False
            after_restore(store, ref, before, after, author=author,
                          part=lambda song: build(song, store.project).performance)
        if not built.files or built.by_hand or not after.path(RESTORED).is_file():
            return False
        request.app.state.jobs.enqueue(ref, "drums_rebuild", {}, author)
        return True
    except (StoreError, ProjectError) as exc:
        # The version is back all the same; the drum card says what is behind.
        log.warning("the drums of %s did not follow: %s", ref, exc)
        return False


