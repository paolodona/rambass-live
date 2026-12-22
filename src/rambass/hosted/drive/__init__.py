"""Google Drive sync (docs/hosted.md, "Google Drive"). The site works without it.

``start(app)`` runs the sync in a thread of its own; ``router`` is the panel's API;
``piece_state`` tells a song page whether a piece's files have arrived in Drive.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, col, select

from . import names
from .engine import DriveSync
from .models import DriveFile, DriveState
from .router import get_sync, router

if TYPE_CHECKING:
    from fastapi import FastAPI

__all__ = ["DriveSync", "get_sync", "piece_state", "router", "start", "stop"]


def start(app: FastAPI) -> None:
    app.state.drive = DriveSync(app.state.settings, app.state.engine, app.state.store,
                                http=getattr(app.state, "drive_http", None))
    app.state.drive.start()


def stop(app: FastAPI) -> None:
    sync = getattr(app.state, "drive", None)
    if sync is not None:
        sync.stop()


def piece_state(session: Session, ref: str, paths: Iterable[str]) -> dict[str, Any] | None:
    """``{"state": synced|waiting|failed|off}`` for these files of a song, or None when none
    of them is a file that goes to Drive."""
    wanted = [p for p in paths if names.goes_up(p)]
    if not wanted:
        return None
    connected = session.get(DriveState, "connected")
    if connected is None or not connected.value:
        return {"state": "off"}
    states = dict(session.exec(select(DriveFile.path, DriveFile.state).where(
        DriveFile.ref == ref, col(DriveFile.path).in_(wanted))).all())
    found = {states.get(p, "waiting") for p in wanted}
    if found & {"failed", "conflict", "missing"}:
        return {"state": "failed"}
    if "waiting" in found:
        return {"state": "waiting"}
    return {"state": "synced"} if "synced" in found else {"state": "off"}
