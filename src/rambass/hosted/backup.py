"""`python -m rambass.hosted.backup > backup.tar`: what cannot be made again, on stdout.

In it: a consistent copy of the database (SQLite's online backup, safe while the site is
writing) and every song file that is not audio, video or a picture. Those are too big for a
nightly copy and live in Google Drive as well. Left out too: earlier versions of files
(`blobs/`) and the Drive keys, which are made again by connecting Drive. `restore.py` puts it back.
"""

from __future__ import annotations

import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import BinaryIO

from ..songfiles import MEDIA, is_scratch, suffix
from .settings import Settings


def write_backup(data_dir: Path, out: BinaryIO) -> int:
    """Stream the tar to `out`; returns the number of song files in it."""
    count = 0
    with tarfile.open(fileobj=out, mode="w|") as tar, tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "live.db"
        source = sqlite3.connect(f"{(data_dir / 'live.db').resolve().as_uri()}?mode=ro", uri=True)
        target = sqlite3.connect(snapshot)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        tar.add(snapshot, "live.db")
        root = data_dir / "project"
        for top in ("songs", "setlists"):
            for path in sorted((root / top).rglob("*")):
                name = path.relative_to(root).as_posix()
                if path.is_symlink() or not path.is_file() or suffix(name) in MEDIA:
                    continue
                if is_scratch("/".join(name.split("/")[3:]) or path.name):
                    continue
                try:
                    tar.add(path, f"project/{name}")
                except FileNotFoundError:  # replaced this very moment; the next backup has it
                    continue
                count += 1
    return count


def main() -> None:
    count = write_backup(Path(Settings().data_dir), sys.stdout.buffer)
    print(f"database and {count} song files", file=sys.stderr)


if __name__ == "__main__":
    main()
