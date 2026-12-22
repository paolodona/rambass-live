"""Chunked uploads from the browser (the rules are in `hosted/uploads.py`)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from ..deps import CurrentUser, require_same_origin
from ..uploads import Uploads
from .songs import SongDep, version_shape

router = APIRouter(tags=["uploads"], dependencies=[Depends(require_same_origin)])


def get_uploads(request: Request) -> Uploads:
    return request.app.state.uploads


UploadsDep = Annotated[Uploads, Depends(get_uploads)]


class NewUpload(BaseModel):
    path: str
    size: int = Field(ge=0)
    base_version: str | None = None
    note: str = ""


class Finish(BaseModel):
    sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    base_version: str | None = None

    @property
    def rebase(self) -> bool:
        return "base_version" in self.model_fields_set


@router.post("/songs/{album}/{folder}/uploads", status_code=201)
def create(album: str, folder: str, body: NewUpload, _song: SongDep, uploads: UploadsDep,
           user: CurrentUser) -> dict:
    return uploads.create(f"{album}/{folder}", body.path, body.size, body.base_version, user,
                          "site", body.note)


@router.get("/uploads/{upload_id}")
def get(upload_id: str, uploads: UploadsDep, user: CurrentUser) -> dict:
    return uploads.get(upload_id, user, "site")


@router.put("/uploads/{upload_id}/chunks/{n}")
async def put_chunk(upload_id: str, n: int, request: Request, uploads: UploadsDep,
                    user: CurrentUser) -> dict:
    return await uploads.put_chunk(upload_id, n, request.stream(), user, "site")


@router.post("/uploads/{upload_id}/finish")
def finish(upload_id: str, body: Finish, uploads: UploadsDep, user: CurrentUser) -> dict:
    return version_shape(uploads.finish(upload_id, body.sha256, user, "site", body.base_version,
                                        rebase=body.rebase))


@router.delete("/uploads/{upload_id}", status_code=204)
def cancel(upload_id: str, uploads: UploadsDep, user: CurrentUser) -> Response:
    uploads.cancel(upload_id, user, "site")
    return Response(status_code=204)
