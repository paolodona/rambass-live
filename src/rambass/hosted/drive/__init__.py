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
from .models import DriveFile, DriveFolder, DriveState
from .router import get_sync, router

if TYPE_CHECKING:
    from fastapi import FastAPI

__all__ = ["DriveSync", "get_sync", "piece_links", "piece_state", "router", "start", "stop"]

#: What each piece makes: the start of its own files' paths, and the song folder in Drive it
#: works in. A piece that is not here (facts, rehearsed) puts nothing in Drive.
MAKES = {
    "drums": ("midi/", "MIDI"),
    "backing": ("render/", "Audio"),
    "count_in": ("render/", "Audio"),
    "lyrics": ("lyrics.", names.LYRICS),
    "video": ("video/", "Video"),
    "pedal": ("midi/", "MIDI"),
}


def start(app: FastAPI) -> None:
    app.state.drive = DriveSync(app.state.settings, app.state.engine, app.state.store,
                                http=getattr(app.state, "drive_http", None))
    jobs = getattr(app.state, "jobs", None)
    if jobs is not None:
        from ..reaper_jobs import SITE, keep_current

        app.state.drive.on_names.append(lambda ref: keep_current(jobs, ref, SITE))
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


def piece_links(session: Session, ref: str, piece: str,
                paths: Iterable[str]) -> list[dict[str, str]]:
    """Where to look in Drive for what a piece makes: ``{kind, name, url}`` for each of its
    own files that is there, then the folder. *paths* are the piece's outputs; the ones it only
    reads (the recording, the stems) are left out."""
    if piece not in MAKES:
        return []
    connected = session.get(DriveState, "connected")
    if connected is None or not connected.value:
        return []
    start_of, folder = MAKES[piece]
    wanted = [p for p in paths if p.startswith(start_of) and names.drive_place(p) is not None]
    rows = {row.path: row for row in session.exec(select(DriveFile).where(
        DriveFile.ref == ref, col(DriveFile.path).in_(wanted)))}
    links = [{"kind": "file", "name": row.name,
              "url": f"https://drive.google.com/file/d/{row.file_id}/view"}
             for row in (rows.get(path) for path in wanted)
             if row and row.file_id and not row.creating and row.state != "missing"]
    folder_id = session.exec(select(DriveFolder.folder_id).where(
        DriveFolder.key == f"song:{ref}/{folder}", DriveFolder.made == 1)
        .order_by(col(DriveFolder.ours).desc())).first()
    if folder_id:
        links.append({"kind": "folder", "name": folder,
                      "url": f"https://drive.google.com/drive/folders/{folder_id}"})
    return links
