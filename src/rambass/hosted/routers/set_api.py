"""`GET /set`: the whole show on one screen."""

from __future__ import annotations

from fastapi import APIRouter

from ..deps import CurrentUser, Db, StoreDep
from ..page import set_page

router = APIRouter(tags=["set"])


@router.get("/set")
def get_set(db: Db, store: StoreDep, _user: CurrentUser) -> dict:
    return set_page(store, db)
