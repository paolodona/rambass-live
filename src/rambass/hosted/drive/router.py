"""``/api/v1/drive``: the panel, connecting, the Inbox and settling files (docs/hosted.md)."""

from __future__ import annotations

import json
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from ..auth.google import COOKIE_NAME
from ..deps import AdminUser, CurrentUser, Db, optional_user, require_same_origin
from ..errors import ApiError
from ..store import Conflict, StoreError
from . import oauth
from .client import DriveError, check_service_account
from .engine import DriveSync
from .secrets import SERVICE_ACCOUNT, TOKEN, UPLOADS
from .selftest import SelfTest

log = logging.getLogger("live.drive")
router = APIRouter(prefix="/drive", tags=["drive"], dependencies=[Depends(require_same_origin)])
MAX_KEY = 20_000


def get_sync(request: Request) -> DriveSync:
    """The running sync, or one that only answers questions when it was never started."""
    state = request.app.state
    if getattr(state, "drive", None) is None:
        state.drive = DriveSync(state.settings, state.engine, state.store,
                                http=getattr(state, "drive_http", None))
    return state.drive


Sync = Annotated[DriveSync, Depends(get_sync)]


def _drive_error(sync: DriveSync, exc: DriveError) -> ApiError:
    return ApiError(502, f"drive_{exc.code}", sync.explain(exc))


def _redirect_uri(request: Request) -> str:
    base = request.app.state.settings.public_url or str(request.base_url)
    return base.rstrip("/") + oauth.CALLBACK_PATH


@router.get("")
def status(request: Request, user: CurrentUser, sync: Sync) -> dict:
    return sync.status(admin=request.app.state.settings.is_admin(user.email))


@router.post("/connect")
def connect(request: Request, _user: AdminUser, sync: Sync) -> dict:
    if not sync.configured:
        raise ApiError(409, "not_set_up", "This site has no Google sign-in keys yet.")
    return {"url": oauth.start(sync, request.cookies.get(COOKIE_NAME, ""),
                               _redirect_uri(request))}


@router.get("/oauth/callback")
def callback(request: Request, db: Db, sync: Sync, code: str = "", state: str = "",
             error: str = "") -> Response:
    user = optional_user(request, db)
    if user is None or not request.app.state.settings.is_admin(user.email):
        result = "admin_only"
    elif error or not code:
        result = "access_denied" if error == "access_denied" else "google"
    else:
        result = oauth.finish(sync, request.cookies.get(COOKIE_NAME, ""), code, state,
                              _redirect_uri(request))
    log.info("connecting Drive: %s", result)
    return RedirectResponse(f"/?drive={result}#/", status_code=302,
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.post("/disconnect", status_code=204)
def disconnect(_user: AdminUser, sync: Sync) -> None:
    sync.secrets.delete(TOKEN)
    sync.secrets.delete(UPLOADS)
    sync.put("account", "")
    sync.wake()


class KeyBody(BaseModel):
    key: str = Field(max_length=MAX_KEY)


@router.put("/service-account")
def put_key(body: KeyBody, _user: AdminUser, sync: Sync) -> dict:
    try:
        try:
            data = json.loads(body.key)
        except ValueError:
            data = None
        key = check_service_account(data)
    except ValueError as exc:
        raise ApiError(422, "bad_key", str(exc)) from None
    sync.secrets.write(SERVICE_ACCOUNT, key)
    sync.put("shared", "")
    sync.check_now()
    return {"reader_email": key["client_email"]}


@router.delete("/service-account", status_code=204)
def delete_key(_user: AdminUser, sync: Sync) -> None:
    sync.secrets.delete(SERVICE_ACCOUNT)
    sync.put("shared", "")
    sync.wake()


@router.post("/share", status_code=204)
def share(_user: AdminUser, sync: Sync) -> None:
    writer, email, root = sync.writer(), sync.reader_email(), sync.root_id
    if writer is None or root is None:
        raise ApiError(409, "not_connected",
                       "The folder is not there yet. Connect Drive first and wait a moment.")
    if email is None:
        raise ApiError(409, "no_key", "Add the reader's key first.")
    try:
        writer.share_with_reader(root, email)
    except DriveError as exc:
        raise _drive_error(sync, exc) from None
    sync.check_now()


@router.post("/check", status_code=202)
def check(_user: CurrentUser, sync: Sync) -> dict:
    sync.check_now()
    return {"status": "checking"}


class PhaseBody(BaseModel):
    phase: Literal["start", "check", "clean"] = "start"


@router.post("/selftest")
def selftest(body: PhaseBody, _user: AdminUser, sync: Sync) -> dict:
    return SelfTest(sync).run(body.phase)


class ActionBody(BaseModel):
    action: str = Field(max_length=20)


@router.post("/files/{link_id}/resolve", status_code=202)
def resolve(link_id: str, body: ActionBody, _user: CurrentUser, sync: Sync) -> dict:
    try:
        sync.ask(link_id, body.action)
    except StoreError as exc:
        raise ApiError(409, "settled", str(exc)) from None
    return {"status": "working"}


@router.get("/inbox")
def inbox(_user: CurrentUser, sync: Sync) -> dict:
    return {"files": sync.inbox()}


class AssignBody(BaseModel):
    ref: str = Field(max_length=200)
    folder: Literal["source", "stems", "midi", "render", "video", "practice", "reaper", "lyrics"]
    replace: bool = False


@router.post("/inbox/{file_id}/assign", status_code=202)
def assign(file_id: str, body: AssignBody, user: CurrentUser, sync: Sync) -> dict:
    try:
        sync.assign(file_id, body.ref, body.folder, who=user.name, replace=body.replace)
    except Conflict as exc:
        raise ApiError(409, "exists", "The song already has a file with this name. Rename the one "
                       "in the Inbox if you want to keep both.", current=exc.current) from None
    return {"status": "copying"}
