"""Is there room for one more file? The server's disk is shared with other sites, so what counts
is what is free *and* what was promised to uploads that are still arriving, and the site keeps to
a share of its own (`LIVE_MAX_DATA_GB`)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from sqlalchemy import Engine
from sqlmodel import Session, select

from .db.models import Upload


def free_bytes(folder: Path) -> int:
    return shutil.disk_usage(folder).free


class Room:
    def __init__(self, data: Path, engine: Engine, budget: int) -> None:
        self.data = Path(data)
        self.engine = engine
        self.budget = budget

    def fits(self, size: int, keep_free: int) -> bool:
        """Can these bytes be written now, with `keep_free` left over? Cheap: asked per part."""
        return free_bytes(self.data) - size >= keep_free

    def enough(self, size: int, keep_free: int) -> bool:
        """The same for a file that is about to be promised, on top of all promises."""
        with Session(self.engine) as db:
            uploads = list(db.exec(select(Upload.id, Upload.size, Upload.chunk_size)))
        coming = sum(max(0, whole - _parts(self.data / "uploads" / upload_id) * chunk)
                     for upload_id, whole, chunk in uploads)
        if not self.fits(size + coming, keep_free):
            return False
        promised = sum(whole for _id, whole, _chunk in uploads)
        return self._used({row[0] for row in uploads}) + promised + size <= self.budget

    def _used(self, uploads: set[str]) -> int:
        """Bytes in the data folder, without the uploads that are counted as promised."""
        total = 0
        for folder, below, names in os.walk(self.data):
            if Path(folder) == self.data / "uploads":
                below[:] = [name for name in below if name not in uploads]
            for name in names:
                try:
                    total += os.lstat(os.path.join(folder, name)).st_size
                except OSError:  # gone this very moment
                    continue
        return total


def _parts(folder: Path) -> int:
    try:
        return sum(name.endswith(".ok") for name in os.listdir(folder))
    except OSError:
        return 0
