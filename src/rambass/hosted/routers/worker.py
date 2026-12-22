"""`/cli/worker/*`: what `rambass worker` on the PC talks to. Bearer token only, never a cookie.

The PC asks for work and says what it can do; it sends a sign of life while it works; it uploads
what it made in parts and then finishes, or says why it could not."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..deps import CliUser
from ..jobs import shape
from .uploads import UploadsDep

router = APIRouter(prefix="/cli/worker", tags=["worker"])
WorkerId = Field(pattern=r"^[0-9a-f]{32}$")


class Claim(BaseModel):
    worker: str = WorkerId
    #: `{kind: ""}` for what it can do, `{kind: "why not"}` for the rest.
    kinds: dict[str, str] = Field(max_length=40)


@router.post("/claim")
def claim(request: Request, body: Claim, _user: CliUser) -> dict:
    return {"job": request.app.state.jobs.claim(body.worker, body.kinds)}


class Beat(BaseModel):
    worker: str = WorkerId
    progress: float = Field(default=0, ge=0, le=1)
    message: str = Field(default="", max_length=300)


@router.post("/jobs/{job_id}/heartbeat")
def heartbeat(request: Request, job_id: str, body: Beat, _user: CliUser) -> dict:
    return shape(request.app.state.jobs.beat(job_id, body.worker, body.progress, body.message))


class NewOutput(BaseModel):
    worker: str = WorkerId
    path: str
    size: int = Field(ge=0)


@router.post("/jobs/{job_id}/uploads", status_code=201)
def create(request: Request, job_id: str, body: NewOutput, uploads: UploadsDep,
           user: CliUser) -> dict:
    row, base = request.app.state.jobs.output_base(job_id, body.worker, body.path)
    return uploads.create(row.ref, body.path, body.size, base, user, "job", row.kind)


@router.get("/uploads/{upload_id}")
def get(upload_id: str, uploads: UploadsDep, user: CliUser) -> dict:
    return uploads.get(upload_id, user, "job")


@router.put("/uploads/{upload_id}/chunks/{n}")
async def put_chunk(upload_id: str, n: int, request: Request, uploads: UploadsDep,
                    user: CliUser) -> dict:
    return await uploads.put_chunk(upload_id, n, request.stream(), user, "job")


@router.delete("/uploads/{upload_id}", status_code=204)
def cancel(upload_id: str, uploads: UploadsDep, user: CliUser) -> Response:
    uploads.cancel(upload_id, user, "job")
    return Response(status_code=204)


class Made(BaseModel):
    path: str
    upload: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Finish(BaseModel):
    worker: str = WorkerId
    outputs: list[Made] = Field(max_length=20)
    #: How each file was made, as `rambass.provenance` wrote it down.
    stamps: dict[str, dict[str, Any]] = Field(default_factory=dict)


@router.post("/jobs/{job_id}/finish")
def finish(request: Request, job_id: str, body: Finish, user: CliUser) -> dict:
    return shape(request.app.state.jobs.finish(
        job_id, body.worker, [o.model_dump() for o in body.outputs], body.stamps, user))


class Fail(BaseModel):
    worker: str = WorkerId
    message: str = Field(max_length=300)
    again: bool = False
    closing: bool = False


@router.post("/jobs/{job_id}/fail")
def fail(request: Request, job_id: str, body: Fail, _user: CliUser) -> dict:
    return shape(request.app.state.jobs.fail(job_id, body.worker, body.message, again=body.again,
                                             closing=body.closing))
