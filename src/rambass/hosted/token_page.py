"""`/tokens.html`: where the admin makes and stops the tokens the PC uses. Drawn by the server,
plain forms and no script, so it works whatever state the rest of the site is in."""

from __future__ import annotations

from html import escape
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from .db.models import User
from .deps import Db, check_origin, optional_user
from .errors import ApiError
from .routers.tokens import NewToken, list_tokens, make_token, revoke

router = APIRouter(include_in_schema=False)
NO_STORE = {"Cache-Control": "no-store"}

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Computer access, Ramba S.S. live</title>
<link rel="stylesheet" href="/web/styles.css"></head>
<body class="signin"><main><h1>Computer access</h1>
<p>A token lets a computer copy songs to and from this site. Anybody who has it can change every
song, so keep it to yourself.</p>
{body}
<p><a href="/">Back to the set</a></p>
</main></body></html>"""

MAKE = """<form class="say" method="post" action="/tokens.html">
<label>Name of the computer <input name="label" required maxlength="60"></label>
<button class="btn primary" type="submit">Make a token</button></form>"""


def _own_form(request: Request) -> None:
    """The one place where a form body is fine, so it has to prove it is the site's own form:
    every browser names the origin of a form it posts."""
    if "origin" not in request.headers:
        raise ApiError(403, "bad_origin")
    check_origin(request)


def _admin(request: Request, db: Db) -> User | None:
    user = optional_user(request, db)
    return user if user and request.app.state.settings.is_admin(user.email) else None


AdminOrNone = Annotated[User | None, Depends(_admin)]


def _draw(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.replace("{body}", body), status_code=status, headers=NO_STORE)


def _refuse(request: Request, db: Db) -> Response:
    if optional_user(request, db) is None:
        return RedirectResponse("/signin.html", status_code=303, headers=NO_STORE)
    return _draw("<p>Only the admin can do this.</p>", 403)


@router.get("/tokens.html")
def show(request: Request, db: Db, admin: AdminOrNone) -> Response:
    if admin is None:
        return _refuse(request, db)
    rows = "".join(
        f"<li>{escape(t['label'] or '')}, made {t['created_at'][:10]}, "
        f"last used {(t['last_seen_at'] or 'never')[:10]} "
        f'<form method="post" action="/tokens.html/{t["id"]}/stop">'
        f'<button class="btn" type="submit">Stop it</button></form></li>'
        for t in list_tokens(db, admin)["tokens"])
    return _draw(MAKE + (f"<h2>In use</h2><ul>{rows}</ul>" if rows else ""))


@router.post("/tokens.html", dependencies=[Depends(_own_form)])
def make(request: Request, db: Db, admin: AdminOrNone,
         label: Annotated[str, Form(max_length=60)] = "") -> Response:
    if admin is None:
        return _refuse(request, db)
    made = make_token(NewToken(label=label.strip() or "Computer"), db, admin)
    return _draw(f"<p>The token for {escape(made['label'])}. Copy it now: it is shown only "
                 f"this once.</p><p><code>{made['token']}</code></p>")


@router.post("/tokens.html/{token_id}/stop", dependencies=[Depends(_own_form)])
def stop(token_id: str, request: Request, db: Db, admin: AdminOrNone) -> Response:
    if admin is None:
        return _refuse(request, db)
    revoke(token_id, db, admin)
    return RedirectResponse("/tokens.html", status_code=303, headers=NO_STORE)
