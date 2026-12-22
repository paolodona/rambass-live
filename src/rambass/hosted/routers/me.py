"""`GET /me`: who is signed in."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ..deps import CurrentUser

router = APIRouter(tags=["me"])


@router.get("/me")
def me(request: Request, user: CurrentUser) -> dict:
    return {"email": user.email, "name": user.name,
            "is_admin": request.app.state.settings.is_admin(user.email)}
