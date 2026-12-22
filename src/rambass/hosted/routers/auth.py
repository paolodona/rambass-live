"""Sign-in: start and finish Google's redirect flow, sign out. Public routes."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse

from ..auth.google import (
    COOKIE_MAX_AGE,
    COOKIE_NAME,
    STATE_COOKIE,
    STATE_MINUTES,
    SignInError,
    safe_return_to,
    sign_in,
    sign_out,
)
from ..deps import Db, require_same_origin

log = logging.getLogger("live.auth")

router = APIRouter(prefix="/auth", tags=["auth"])

CALLBACK_PATH = "/api/v1/auth/google/callback"
SIGNIN_PATH = "/signin.html"
NO_STORE = {"Cache-Control": "no-store"}


def _redirect_uri(request: Request) -> str:
    base = request.app.state.settings.public_url or str(request.base_url)
    return base.rstrip("/") + CALLBACK_PATH


def _cookie(request: Request, response: Response, name: str, value: str, max_age: int,
            path: str = "/") -> None:
    # Plain http only ever happens on a developer's own machine.
    secure = _redirect_uri(request).startswith("https://")
    response.set_cookie(name, value, max_age=max_age, httponly=True, secure=secure,
                        samesite="lax", path=path)


def _back(reason: str | None = None) -> RedirectResponse:
    response = RedirectResponse(SIGNIN_PATH + (f"?error={reason}" if reason else ""),
                                status_code=302, headers=NO_STORE)
    response.delete_cookie(STATE_COOKIE, path="/api/v1/auth")
    return response


@router.get("/google/start")
def google_start(request: Request, db: Db, return_to: str | None = None) -> Response:
    if not request.app.state.settings.sign_in_ready:
        return _back()  # the page itself says that sign-in is not set up yet
    url, state = request.app.state.oidc.start(db, _redirect_uri(request), safe_return_to(return_to))
    response = RedirectResponse(url, status_code=302, headers=NO_STORE)
    _cookie(request, response, STATE_COOKIE, state, STATE_MINUTES * 60, "/api/v1/auth")
    return response


@router.get("/google/callback")
def google_callback(request: Request, db: Db, code: str | None = None, state: str | None = None,
                    error: str | None = None) -> Response:
    if error or not code or not state:
        return _back("failed")
    if request.cookies.get(STATE_COOKIE) != state:
        # Too slow, another browser, or a link made by somebody else.
        return _back("expired")
    try:
        user = request.app.state.oidc.finish(db, code, state, _redirect_uri(request))
        token = sign_in(db, user, request.app.state.settings)
    except SignInError as exc:
        log.warning("sign-in refused: %s", exc)
        expired = str(exc) in ("state expired", "unknown or reused state")
        return _back("not_allowed" if exc.not_allowed else "expired" if expired else "failed")
    response = RedirectResponse(user.return_to, status_code=302, headers=NO_STORE)
    response.delete_cookie(STATE_COOKIE, path="/api/v1/auth")
    _cookie(request, response, COOKIE_NAME, token, COOKIE_MAX_AGE)
    return response


@router.post("/logout", status_code=204, dependencies=[Depends(require_same_origin)])
def logout(request: Request, db: Db) -> Response:
    sign_out(db, request.cookies.get(COOKIE_NAME))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax")
    return response
