"""`python -m rambass.hosted.restore < backup.tar`: put a nightly backup back, site stopped.

The other half of `backup.py`. What is replaced is moved to `before-restore-<time>/`, never
deleted, and files the backup does not know stay where they are, audio included.

Drive needs care. The database of the backup remembers what the site and Drive agreed on that
night, and the site has sent newer files to Drive since. Left alone, the sync would take those
for changes a person made there and fetch the very edits the restore was meant to undo. So the
restored database forgets what was agreed: files that are equal pair up again by themselves, and
one that differs becomes a question on the Drive page.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tarfile
import time
from pathlib import Path
from typing import BinaryIO

from .settings import Settings

DATABASE = ("live.db", "live.db-wal", "live.db-shm")


def distrust_drive(database: Path) -> None:
    """Forget what the site and Drive last agreed on; which file belongs to which stays known."""
    db = sqlite3.connect(database)
    try:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("The database in this backup is damaged.")
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master")}
        if "file_versions" not in tables:
            raise ValueError("This is not a backup of the site.")
        if "drive_files" in tables:
            # A file removed on the site has nothing to protect, and would come back.
            db.execute(
                "UPDATE drive_files SET synced_sha = NULL, synced_md5 = NULL, sending_md5 = NULL,"
                " remote_id = NULL, remote_md5 = NULL, conflict_sha = NULL, action = NULL,"
                " creating = 0, attempts = 0, next_try = 0,"
                " state = CASE WHEN state IN ('missing', 'left') THEN state ELSE 'waiting' END"
                " WHERE state <> 'removed'")
            db.execute("DELETE FROM drive_state WHERE key IN ('page_token', 'last_full')")
        db.commit()
    finally:
        db.close()


def restore(data_dir: Path, source: BinaryIO) -> Path:
    """Put the backup in `source` back. Returns the folder that holds what was there before.
    Everything that can be wrong with a backup is found before the first file moves."""
    aside = Path(data_dir) / f"before-restore-{time.strftime('%Y%m%d-%H%M%S')}"
    aside.mkdir()
    new = aside / "new"
    try:
        with tarfile.open(fileobj=source, mode="r|") as tar:
            tar.extractall(new, filter="data")
        if not (new / "live.db").is_file():
            raise ValueError("There is no database in this backup.")
        distrust_drive(new / "live.db")
    except BaseException:
        shutil.rmtree(aside, ignore_errors=True)
        raise
    for path in sorted((new / "project").rglob("*")):
        if path.is_file():
            _swap(path, Path(data_dir), aside, path.relative_to(new))
    for name in DATABASE:
        if (Path(data_dir) / name).exists():
            os.replace(Path(data_dir) / name, aside / name)
    os.replace(new / "live.db", Path(data_dir) / "live.db")
    shutil.rmtree(new, ignore_errors=True)
    return aside


def _swap(path: Path, data_dir: Path, aside: Path, name: Path) -> None:
    target, kept = data_dir / name, aside / name
    if target.exists():
        kept.parent.mkdir(parents=True, exist_ok=True)
        os.replace(target, kept)
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(path, target)


def main() -> None:
    try:
        aside = restore(Path(Settings().data_dir), sys.stdin.buffer)
    except (tarfile.TarError, sqlite3.Error, OSError, ValueError) as exc:
        sys.exit(f"Nothing was restored: {exc}")
    print(f"Restored. What was there before is in {aside}")


if __name__ == "__main__":
    main()
