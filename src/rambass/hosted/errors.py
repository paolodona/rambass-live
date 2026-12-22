"""One error shape for the API: `{"error": "<code>", "message": "<plain sentence>"}`."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from .store import BadPath, Conflict, Invalid, NotFound, NotRestorable, TooBig

log = logging.getLogger("live.errors")
NO_STORE = {"Cache-Control": "no-store"}

MESSAGES = {
    "signed_out": "Please sign in.",
    "admin_only": "Only the admin can do this.",
    "bad_origin": "This request did not come from the site.",
    "unsupported_media_type": "The site cannot read this kind of request.",
    "not_found": "There is nothing here.",
}


class ApiError(Exception):
    def __init__(self, status: int, error: str, message: str = "", **extra: Any) -> None:
        message = message or MESSAGES.get(error, "Something went wrong.")
        super().__init__(message)
        self.status = status
        self.body = {"error": error, "message": message, **extra}


def _json(status: int, error: str, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": error, "message": message, **extra}, status_code=status,
                        headers=NO_STORE)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(exc.body, status_code=exc.status, headers=NO_STORE)

    @app.exception_handler(NotFound)
    async def _missing(_request: Request, exc: NotFound) -> JSONResponse:
        return _json(404, "not_found", str(exc))

    @app.exception_handler(Conflict)
    async def _conflict(_request: Request, exc: Conflict) -> JSONResponse:
        return _json(409, "conflict", str(exc), current=exc.current, author=exc.author)

    @app.exception_handler(BadPath)
    async def _path(_request: Request, exc: BadPath) -> JSONResponse:
        return _json(422, "bad_path", str(exc))

    @app.exception_handler(Invalid)
    async def _invalid(_request: Request, exc: Invalid) -> JSONResponse:
        return _json(422, "invalid", str(exc))

    @app.exception_handler(TooBig)
    async def _big(_request: Request, exc: TooBig) -> JSONResponse:
        return _json(413, "too_big", str(exc))

    @app.exception_handler(NotRestorable)
    async def _gone(_request: Request, exc: NotRestorable) -> JSONResponse:
        return _json(409, "not_restorable", str(exc))

    @app.exception_handler(RequestValidationError)
    async def _request(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # The value sent is left out: an error body never echoes input back.
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()) if p not in ("body", "query"))
        what = first.get("msg", "it is not valid")
        return _json(422, "invalid", f"{where or 'The request'}: {what}")

    @app.exception_handler(HTTPException)
    async def _http(_request: Request, exc: HTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _json(404, "not_found", MESSAGES["not_found"])
        return _json(exc.status_code, "error", str(exc.detail))

    @app.exception_handler(Exception)
    async def _bug(request: Request, exc: Exception) -> JSONResponse:
        log.error("%s %s failed", request.method, request.url.path, exc_info=exc)
        return _json(500, "server_error", "Something went wrong on the server. Try again.")
