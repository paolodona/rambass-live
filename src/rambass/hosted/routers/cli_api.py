"""`/cli/*`: what `rambass pull` and `rambass push` talk to. Bearer token only, never a cookie,
so there is no cross-site request to guard against."""

from __future__ import annotations

from anyio import to_thread
from fastapi import APIRouter, Query, Request, Response

from ...manifest import MANIFEST_NAME
from ..deps import CliUser, StoreDep
from ..errors import ApiError
from ..store import NotFound
from .songs import send_file, version_shape
from .uploads import Finish, NewUpload, UploadsDep

router = APIRouter(prefix="/cli", tags=["cli"])


@router.get("/me")
def me(user: CliUser) -> dict:
    return {"name": user.name}


@router.get("/files")
def files(store: StoreDep, _user: CliUser) -> dict:
    return {"files": [{"ref": ref, "path": path, "sha256": sha, "size": size}
                      for ref, path, sha, size in store.listing()]}


@router.get("/file")
def get_file(request: Request, ref: str, path: str, store: StoreDep, _user: CliUser,
             v: str | None = None) -> Response:
    return send_file(request, store, ref, path, v)


@router.put("/file")
async def put_file(request: Request, ref: str, path: str, store: StoreDep, user: CliUser,
                   base_version: str | None = Query(default=None)) -> dict:
    """One file in one request, up to a chunk; anything bigger goes through an upload. A
    `song.yaml` of a song the site does not have makes the song."""
    limit = request.app.state.uploads.chunk_size
    data = bytearray()
    async for block in request.stream():
        data += block
        if len(data) > limit:
            raise ApiError(413, "too_big", "Send this file in parts.", chunk_size=limit)

    def write():
        try:
            store.path(ref, path)
        except NotFound:
            if path != MANIFEST_NAME or base_version is not None:
                raise
            return store.create_song(ref, bytes(data), author=user.name)
        return store.write(ref, path, bytes(data), author=user.name, base_version=base_version,
                           source="cli")

    return version_shape(await to_thread.run_sync(write))


class CliUpload(NewUpload):
    ref: str


@router.post("/uploads", status_code=201)
def create(body: CliUpload, uploads: UploadsDep, user: CliUser) -> dict:
    return uploads.create(body.ref, body.path, body.size, body.base_version, user, "cli",
                          body.note)


@router.get("/uploads/{upload_id}")
def get(upload_id: str, uploads: UploadsDep, user: CliUser) -> dict:
    return uploads.get(upload_id, user, "cli")


@router.put("/uploads/{upload_id}/chunks/{n}")
async def put_chunk(upload_id: str, n: int, request: Request, uploads: UploadsDep,
                    user: CliUser) -> dict:
    return await uploads.put_chunk(upload_id, n, request.stream(), user, "cli")


@router.post("/uploads/{upload_id}/finish")
def finish(upload_id: str, body: Finish, uploads: UploadsDep, user: CliUser) -> dict:
    return version_shape(uploads.finish(upload_id, body.sha256, user, "cli", body.base_version,
                                        rebase=body.rebase))


@router.delete("/uploads/{upload_id}", status_code=204)
def cancel(upload_id: str, uploads: UploadsDep, user: CliUser) -> Response:
    uploads.cancel(upload_id, user, "cli")
    return Response(status_code=204)
