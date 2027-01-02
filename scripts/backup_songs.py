"""Save a dated zip of the site's song data to Google Drive.

The site is the master of ``songs/`` and ``setlists/`` and git does not track them. This zips the
site's text files, MIDI and Reaper projects. Audio, video and pictures are left out: the site
already copies those to Drive. Nothing is ever deleted.

    python scripts/backup_songs.py [--to FOLDER]

It needs `rambass remote login` done once on this PC.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import traceback
import zipfile
from datetime import datetime
from pathlib import Path

MEDIA = {".wav", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg", ".opus", ".mp4", ".mov",
         ".mkv", ".webm", ".avi", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
HOME = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "rambass-backup"
DEFAULT_TO = Path("G:/My Drive/Rambass Backup")


def make_zip(site, to: Path, when: datetime) -> Path:
    """Zip the site's song and set list files into *to*, under a name not used yet.

    Straight from the site into the zip: a folder on Windows cannot hold two names that
    differ only in case, and the site can.
    """
    files = {(ref, path): sha for (ref, path), (sha, _size) in sorted(site.files().items())
             if Path(path).suffix.lower() not in MEDIA}
    if not any(path == "song.yaml" for _ref, path in files):
        raise RuntimeError("the site lists no song.yaml: nothing to back up")
    to.mkdir(parents=True, exist_ok=True)
    stem = f"rambass-songs-{when:%Y%m%d-%H%M}"
    target, n = to / f"{stem}.zip", 1
    while target.exists():
        n += 1
        target = to / f"{stem}-{n}.zip"
    with tempfile.TemporaryDirectory() as scratch:
        partial, one = Path(scratch) / target.name, Path(scratch) / "one"
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            for (ref, path), sha in files.items():
                site.download(ref, path, sha, one)
                archive.write(one, path if ref == "_project" else f"songs/{ref}/{path}")
        with zipfile.ZipFile(partial) as archive:
            if archive.testzip() is not None or len(archive.namelist()) != len(files):
                raise RuntimeError("the zip did not read back whole")
        shutil.move(partial, target)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--to", type=Path, default=DEFAULT_TO)
    args = parser.parse_args()
    HOME.mkdir(parents=True, exist_ok=True)
    log = (HOME / "backup.log").open("a", encoding="utf-8")
    if sys.stdout is None:  # pythonw, as the scheduled task runs it: no window
        sys.stdout = sys.stderr = log
    try:
        from rambass.remote import Client, load_login

        site = Client(*load_login())
        # The Drive letter has to be there: making G: up on C: would look like a backup.
        if not Path(args.to.anchor).exists():
            raise RuntimeError(f"{args.to.anchor} is not there. Is Google Drive running?")
        target = make_zip(site, args.to, datetime.now())
    except Exception:
        log.write(f"{datetime.now():%F %T} FAILED\n{traceback.format_exc()}")
        print("backup failed; see", HOME / "backup.log")
        return 1
    log.write(f"{datetime.now():%F %T} wrote {target} ({target.stat().st_size} bytes)\n")
    print("wrote", target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
