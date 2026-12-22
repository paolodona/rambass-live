"""Chunked uploads, for the site and for `rambass push`.

Cloudflare refuses a request over 100 MB and a bounced WAV can be bigger, so a file arrives in
pieces: create, PUT each chunk (any order, again if the connection dropped), finish. The bytes
go straight to their place in one file under `uploads/<id>/`; nothing in the song folder
changes until `finish` has checked the sha256 of the whole.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import threading
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

from anyio import to_thread
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..songfiles import size_problem
from .auth.google import iso, utcnow
from .db.models import FileVersion, Upload, User
from .errors import ApiError
from .room import Room
from .store import Conflict, Store, TooBig

log = logging.getLogger("live.uploads")

KEEP_FREE = 2 * 1024**3
#: Small enough that a phone losing its signal does not lose much, big enough to be quick.
DEFAULT_CHUNK = 16 * 1024 * 1024
STALE = timedelta(days=3)
#: Uploads one person can have open. An older one nobody touched for this long makes room.
MAX_OPEN = 5
IDLE_S = 600
BUFFER = 1024 * 1024


class Uploads:
    def __init__(self, folder: Path, engine: Engine, store: Store, max_chunk: int,
                 chunk_size: int | None = None, room: Room | None = None) -> None:
        self.folder = Path(folder)
        self.engine = engine
        self.store = store
        self.chunk_size = min(chunk_size or DEFAULT_CHUNK, max_chunk)
        self._busy: set[str] = set()
        self._guard = threading.Lock()
        self._creating = threading.Lock()
        self.room = room or Room(self.folder.parent, engine, 40 * 1024**3)

    # the four steps -----------------------------------------------------------------------

    def create(self, ref: str, path: str, size: int, base_version: str | None, user: User,
               source: str, note: str = "") -> dict:
        self.clear_stale()
        self.store.path(ref, path)  # NotFound or BadPath now, not after half an hour of sending
        if problem := size_problem(path, size):
            raise TooBig(problem)
        current = self.store.version(ref, path)
        if base_version != current:
            last = self.store.history(ref, path, limit=1)
            raise Conflict(current, (last[0].author or None) if last else None)
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._creating:  # room is promised to one upload at a time
            self._make_way(ref, path, user, source)
            if not self.room.enough(size, KEEP_FREE):
                raise _disk_full()
            row = Upload(ref=ref, path=path, size=size, chunk_size=self.chunk_size,
                         base_version=base_version, user_id=user.id, source=source,
                         note=note[:500])
            with Session(self.engine, expire_on_commit=False) as db:
                db.add(row)
                db.commit()
            (self.folder / row.id).mkdir()
            (self.folder / row.id / "data").touch()
        return self._shape(row)

    def _make_way(self, ref: str, path: str, user: User, source: str) -> None:
        """Give up this person's earlier try at the same file, and keep to a few at a time."""
        with Session(self.engine) as db:
            rows = list(db.exec(select(Upload.id, Upload.ref, Upload.path).where(
                Upload.user_id == user.id, Upload.source == source
            ).order_by(Upload.created_at)))
        left = [row.id for row in rows
                if (row.ref, row.path) != (ref, path) or not self._give_up(row.id)]
        for upload_id in list(left):
            if len(left) < MAX_OPEN:
                return
            if self._idle(upload_id) and self._give_up(upload_id):
                left.remove(upload_id)
        if len(left) >= MAX_OPEN:
            raise ApiError(429, "too_many", f"You are sending {len(left)} files already. "
                           "Wait until one of them has arrived.")

    def _idle(self, upload_id: str) -> bool:
        try:
            touched = (self.folder / upload_id / "data").stat().st_mtime
        except OSError:
            return True
        return time.time() - touched > IDLE_S

    def _give_up(self, upload_id: str) -> bool:
        """Forget an upload, unless something is happening to it right now."""
        try:
            self._take(upload_id, upload_id)
        except ApiError:
            return False
        try:
            self._forget(upload_id)
            return True
        finally:
            self._release(upload_id)

    def get(self, upload_id: str, user: User, source: str) -> dict:
        return self._shape(self._row(upload_id, user, source))

    async def put_chunk(self, upload_id: str, n: int, body: AsyncIterator[bytes], user: User,
                        source: str) -> dict:
        row = await to_thread.run_sync(self._row, upload_id, user, source)
        count = _chunk_count(row)
        if not 0 <= n < count:
            raise ApiError(422, "bad_chunk", f"This file has parts 0 to {count - 1}.")
        expected = min(row.chunk_size, row.size - n * row.chunk_size)
        if not await to_thread.run_sync(self.room.fits, expected, KEEP_FREE):
            raise _disk_full()  # others write to this disk too
        folder = self.folder / row.id
        self._take(row.id, f"{row.id}/{n}")
        try:
            mark = folder / f"{n}.ok"
            await to_thread.run_sync(lambda: mark.unlink(missing_ok=True))
            handle = await to_thread.run_sync(lambda: (folder / "data").open("rb+"))
            try:
                await to_thread.run_sync(handle.seek, n * row.chunk_size)
                got, buffer = 0, bytearray()
                async for block in body:
                    got += len(block)
                    if got > expected:
                        raise ApiError(422, "bad_chunk", "This part is longer than it should be.")
                    buffer += block
                    if len(buffer) >= BUFFER:
                        await to_thread.run_sync(handle.write, bytes(buffer))
                        buffer.clear()
                await to_thread.run_sync(handle.write, bytes(buffer))
            finally:
                await to_thread.run_sync(handle.close)
            if got != expected:
                raise ApiError(422, "bad_chunk", "This part did not arrive whole. Send it again.")
            await to_thread.run_sync(mark.touch)
        finally:
            self._release(f"{row.id}/{n}")
        return {"received": await to_thread.run_sync(self._received, row)}

    def finish(self, upload_id: str, sha256: str, user: User, source: str,
               base_version: str | None = None, *, rebase: bool = False) -> FileVersion:
        """`rebase`: somebody looked at the conflict and chose; `base_version` replaces the one
        the upload began with."""
        row = self._row(upload_id, user, source)
        self._take(row.id, row.id)
        try:
            missing = _chunk_count(row) - len(self._received(row))
            if missing:
                raise ApiError(409, "incomplete", f"{missing} part(s) of this file are missing.",
                               received=self._received(row))
            data = self.folder / row.id / "data"
            if data.stat().st_size != row.size or _sha(data) != sha256.lower():
                raise ApiError(422, "bad_checksum",
                               "The file did not arrive the way it was sent. Send it again.")
            version = self.store.write(
                row.ref, row.path, data, author=user.name, source=row.source, note=row.note,
                base_version=base_version if rebase else row.base_version, move=True)
            self._forget(row.id)
            return version
        finally:
            self._release(row.id)

    def cancel(self, upload_id: str, user: User, source: str) -> None:
        row = self._row(upload_id, user, source)
        self._take(row.id, row.id)
        try:
            self._forget(row.id)
        finally:
            self._release(row.id)

    # inside -------------------------------------------------------------------------------

    def _row(self, upload_id: str, user: User, source: str) -> Upload:
        with Session(self.engine, expire_on_commit=False) as db:
            row = db.get(Upload, upload_id)
        if (row is None or row.user_id != user.id or row.source != source
                or not (self.folder / row.id / "data").is_file()):
            raise ApiError(404, "not_found", "This upload is gone. Start it again.")
        return row

    def _take(self, upload_id: str, key: str) -> None:
        """One request per chunk at a time, and none while the file is being finished."""
        with self._guard:
            finishing = key == upload_id
            clash = (any(b == key or b.startswith(f"{key}/") for b in self._busy) if finishing
                     else key in self._busy or upload_id in self._busy)
            if clash:
                raise ApiError(409, "busy", "This part of the file is being handled already.")
            self._busy.add(key)

    def _release(self, key: str) -> None:
        with self._guard:
            self._busy.discard(key)

    def _received(self, row: Upload) -> list[int]:
        names = os.listdir(self.folder / row.id)
        return sorted(int(m[1]) for name in names if (m := re.fullmatch(r"(\d+)\.ok", name)))

    def _shape(self, row: Upload) -> dict:
        return {"id": row.id, "ref": row.ref, "path": row.path, "size": row.size,
                "chunk_size": row.chunk_size, "received": self._received(row)}

    def _forget(self, upload_id: str) -> None:
        with Session(self.engine) as db:
            if row := db.get(Upload, upload_id):
                db.delete(row)
                db.commit()
        shutil.rmtree(self.folder / upload_id, ignore_errors=True)

    def clear_stale(self) -> int:
        """Give back the room of uploads nobody finished in three days."""
        before = iso(utcnow() - STALE)
        with Session(self.engine) as db:
            old = list(db.exec(select(Upload.id).where(col(Upload.created_at) < before)))
        return sum(self._give_up(upload_id) for upload_id in old)


def _disk_full() -> ApiError:
    return ApiError(507, "disk_full", "The site has no room for this file. Tell Paolo.")


def _chunk_count(row: Upload) -> int:
    return -(-row.size // row.chunk_size)


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(BUFFER):
            digest.update(block)
    return digest.hexdigest()
