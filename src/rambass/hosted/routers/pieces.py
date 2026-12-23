"""What people say about a piece: yes, I am on it, and comments."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from ..db.models import Approval, Claim, Comment, now_iso
from ..deps import CurrentUser, Db, require_same_origin
from ..errors import ApiError
from ..page import comment_shape, one_piece, ref_of, song_page
from .songs import SongDep

router = APIRouter(tags=["pieces"], dependencies=[Depends(require_same_origin)])
PIECE = "/songs/{album}/{folder}/pieces/{key}"


class Approve(BaseModel):
    fingerprint: str


@router.put(PIECE + "/approval")
def approve(request: Request, key: str, body: Approve, song: SongDep, db: Db,
            user: CurrentUser) -> dict:
    piece = one_piece(song, db, key)
    if piece.fingerprint != body.fingerprint:
        raise ApiError(409, "conflict", "This changed while you were listening. Reload and check "
                       "the new version.", current=piece.fingerprint, author=None)
    if key != "rehearsed" and piece.state not in ("needs_listen", "approved"):
        raise ApiError(409, "not_ready", "This piece is not finished yet, so it cannot be "
                       "marked as done.")
    if piece.state != "approved":  # a second yes does not take over the first one's name
        db.merge(Approval(ref=ref_of(song), piece=key, fingerprint=piece.fingerprint,
                          user_id=user.id, created_at=now_iso()))
        db.commit()
    return song_page(request.app, db, song, user)


@router.delete(PIECE + "/approval")
def unapprove(request: Request, key: str, song: SongDep, db: Db, user: CurrentUser) -> dict:
    one_piece(song, db, key)
    if row := db.get(Approval, (ref_of(song), key)):
        db.delete(row)
        db.commit()
    return song_page(request.app, db, song, user)


@router.put(PIECE + "/claim")
def claim(request: Request, key: str, song: SongDep, db: Db, user: CurrentUser) -> dict:
    """The last one to say so is on it. A claim never stops anybody from working."""
    one_piece(song, db, key)
    db.merge(Claim(ref=ref_of(song), piece=key, user_id=user.id, created_at=now_iso()))
    db.commit()
    return song_page(request.app, db, song, user)


@router.delete(PIECE + "/claim")
def unclaim(request: Request, key: str, song: SongDep, db: Db, user: CurrentUser) -> dict:
    one_piece(song, db, key)
    if row := db.get(Claim, (ref_of(song), key)):
        db.delete(row)
        db.commit()
    return song_page(request.app, db, song, user)


class NewComment(BaseModel):
    text: str = Field(max_length=4000)


@router.post(PIECE + "/comments", status_code=201)
def comment(key: str, body: NewComment, song: SongDep, db: Db, user: CurrentUser) -> dict:
    one_piece(song, db, key)
    if not body.text.strip():
        raise ApiError(422, "invalid", "Write something first.")
    row = Comment(ref=ref_of(song), piece=key, user_id=user.id, text=body.text.strip())
    db.add(row)
    db.commit()
    return comment_shape(row, {user.id: user.name}, user)


@router.delete("/comments/{comment_id}", status_code=204)
def delete_comment(comment_id: str, db: Db, user: CurrentUser) -> Response:
    row = db.get(Comment, comment_id)
    if row is None:
        raise ApiError(404, "not_found", "This comment is gone already.")
    if row.user_id != user.id:
        raise ApiError(403, "not_yours", "Only the person who wrote a comment can delete it.")
    db.delete(row)
    db.commit()
    return Response(status_code=204)
