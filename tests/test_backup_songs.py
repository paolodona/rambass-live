"""The daily copy of the song data: git no longer holds it, so this is its off-server backup."""

from __future__ import annotations

import hashlib
import importlib.util
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backup_songs.py"
spec = importlib.util.spec_from_file_location("backup_songs", SCRIPT)
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)

WHEN = datetime(2027, 1, 2, 9, 30)


class Site:
    """What `rambass.remote.Client` offers, from memory."""

    def __init__(self, files: dict[tuple[str, str], bytes]) -> None:
        self.held = files

    def files(self):
        return {k: (hashlib.sha256(v).hexdigest(), len(v)) for k, v in self.held.items()}

    def download(self, ref, path, sha, target):
        Path(target).write_bytes(self.held[ref, path])


SITE = {
    ("a/b", "song.yaml"): b"song", ("a/b", "qa/review.md"): b"notes",
    ("a/b", "midi/drums-raw.mid"): b"midi", ("a/b", "lyrics.srt"): b"words",
    # Both are on the server; a Windows folder can only hold one of them.
    ("a/b", "reaper/b.RPP"): b"upper", ("a/b", "reaper/b.rpp"): b"lower",
    ("_project", "setlists/gig.yaml"): b"set",
    ("a/b", "source/b.wav"): b"audio", ("a/b", "video/b.mp4"): b"video",
}


def names(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {n: archive.read(n) for n in archive.namelist()}


def test_zips_every_song_and_setlist_file_but_no_media(tmp_path):
    target = backup.make_zip(Site(SITE), tmp_path, WHEN)
    assert target.name == "rambass-songs-20270102-0930.zip"
    assert names(target) == {
        "setlists/gig.yaml": b"set", "songs/a/b/lyrics.srt": b"words",
        "songs/a/b/midi/drums-raw.mid": b"midi", "songs/a/b/qa/review.md": b"notes",
        "songs/a/b/reaper/b.RPP": b"upper", "songs/a/b/reaper/b.rpp": b"lower",
        "songs/a/b/song.yaml": b"song"}


def test_never_overwrites_an_earlier_backup(tmp_path):
    first = backup.make_zip(Site(SITE), tmp_path, WHEN)
    second = backup.make_zip(Site(SITE), tmp_path, WHEN)
    assert first != second and first.is_file() and second.is_file()


def test_refuses_to_call_an_empty_answer_a_backup(tmp_path):
    with pytest.raises(RuntimeError):
        backup.make_zip(Site({}), tmp_path, WHEN)
    assert not list(tmp_path.iterdir())
