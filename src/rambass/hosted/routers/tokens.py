"""The tokens the admin makes in the browser for `rambass pull` and `rambass push`."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlmodel import col, select

from ..auth.google import iso, open_session, utcnow
from ..db.models import AuthSession
from ..deps import AdminUser, Db, require_same_origin
from ..errors import ApiError

router = APIRouter(prefix="/tokens", tags=["tokens"], dependencies=[Depends(require_same_origin)])


def _shape(row: AuthSession) -> dict:
    return {"id": row.id, "label": row.label, "created_at": row.created_at,
            "last_seen_at": row.last_seen_at, "expires_at": row.expires_at}


@router.get("")
def list_tokens(db: Db, user: AdminUser) -> dict:
    rows = db.exec(select(AuthSession).where(
        AuthSession.user_id == user.id, AuthSession.kind == "cli",
        col(AuthSession.revoked_at).is_(None), AuthSession.expires_at > iso(utcnow()),
    ).order_by(col(AuthSession.created_at).desc()))
    return {"tokens": [_shape(row) for row in rows]}


class NewToken(BaseModel):
    label: str = Field(min_length=1, max_length=60)


@router.post("", status_code=201)
def make_token(body: NewToken, db: Db, user: AdminUser) -> dict:
    token, row = open_session(db, user.id, kind="cli", label=body.label.strip() or "PC")
    db.commit()
    db.refresh(row)
    return {**_shape(row), "token": token}


@router.delete("/{token_id}", status_code=204)
def revoke(token_id: str, db: Db, user: AdminUser) -> Response:
    row = db.get(AuthSession, token_id)
    if row is None or row.kind != "cli" or row.user_id != user.id:
        raise ApiError(404, "not_found", "This token is gone already.")
    row.revoked_at = iso(utcnow())
    db.add(row)
    db.commit()
    return Response(status_code=204)
