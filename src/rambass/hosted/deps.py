"""What every router needs: `Db, CurrentUser, AdminUser, CliUser, StoreDep`, the CSRF guard
and `ApiError` (docs/hosted.md, "Extension points").

The allowlist is asked on every request, so taking somebody off it works at once.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, Request
from sqlmodel import Session

from .auth.google import COOKIE_NAME, find_session
from .db.models import AuthSession, User
from .errors import ApiError
from .store import Store

__all__ = ["AdminUser", "ApiError", "CliUser", "CurrentUser", "Db", "StoreDep", "optional_user",
           "require_same_origin"]

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
#: octet-stream is what an upload chunk is; a cross-site form cannot send it (nor JSON).
BODY_TYPES = {"application/json", "multipart/form-data", "application/octet-stream"}


def get_db(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine, expire_on_commit=False) as session:
        yield session


Db = Annotated[Session, Depends(get_db)]


def get_store(request: Request) -> Store:
    return request.app.state.store


StoreDep = Annotated[Store, Depends(get_store)]


def _allowed_user(request: Request, db: Session, row: AuthSession | None) -> User | None:
    user = db.get(User, row.user_id) if row else None
    # Hand the connection back: a song that streams for five minutes must not hold one.
    db.commit()
    if user is None or not request.app.state.settings.is_allowed(user.email):
        return None
    return user


def optional_user(request: Request, db: Session) -> User | None:
    """Whoever this browser is signed in as, if that person is still on the list."""
    return _allowed_user(request, db,
                         find_session(db, request.cookies.get(COOKIE_NAME), "browser"))


def current_user(request: Request, db: Db) -> User:
    user = optional_user(request, db)
    if user is None:
        raise ApiError(401, "signed_out")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def admin_user(request: Request, user: CurrentUser) -> User:
    if not request.app.state.settings.is_admin(user.email):
        raise ApiError(403, "admin_only")
    return user


AdminUser = Annotated[User, Depends(admin_user)]


def cli_user(request: Request, db: Db) -> User:
    """The admin's PC, from `Authorization: Bearer`. A cookie never counts here, and a token
    never counts on the routes a browser uses."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    row = find_session(db, token.strip(), "cli") if scheme.lower() == "bearer" else None
    user = _allowed_user(request, db, row)
    if user is None or not request.app.state.settings.is_admin(user.email):
        raise ApiError(401, "signed_out", "This token does not work (any more).")
    return user


CliUser = Annotated[User, Depends(cli_user)]


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is not None:
        expected = _origin(request.app.state.settings.public_url or str(request.base_url))
        if origin.strip().rstrip("/").lower() != expected:
            raise ApiError(403, "bad_origin")
    elif request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise ApiError(403, "bad_origin")


def require_same_origin(request: Request) -> None:
    """CSRF guard for writes. With SameSite=Lax cookies, checking who sent it is enough."""
    if request.method in SAFE_METHODS:
        return
    check_origin(request)
    has_body = (request.headers.get("content-length", "0") not in ("", "0")
                or "transfer-encoding" in request.headers)
    if has_body:
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if kind not in BODY_TYPES:
            raise ApiError(415, "unsupported_media_type")
