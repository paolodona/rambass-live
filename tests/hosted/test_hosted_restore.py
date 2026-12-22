"""A backup that is put back stays put back (docs/deploy-live.md, "Restore a backup")."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest
from hosted_helpers import MANLIO
from test_drive_sync import SONG, Rig

from rambass.hosted.backup import write_backup
from rambass.hosted.restore import restore

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def live(data_dir, engine, songs) -> Rig:
    return Rig(data_dir, engine).ready()


def backup(rig: Rig) -> io.BytesIO:
    out = io.BytesIO()
    write_backup(rig.data_dir, out)
    out.seek(0)
    return out


def put_back(rig: Rig, tar: io.BytesIO) -> Path:
    """The site is stopped, the backup is restored, the site starts."""
    rig.engine.dispose()
    aside = restore(rig.data_dir, tar)
    rig.boot()
    rig.run(times=3)
    return aside


def test_a_bad_edit_that_reached_drive_does_not_come_back(live):
    live.write("lyrics.srt", b"good")
    live.write("midi/a.mid", b"same")
    live.run()
    tar = backup(live)
    live.write("lyrics.srt", b"BAD EDIT")
    live.write("midi/later.mid", b"made after the backup")
    live.run()
    in_drive = live.drive.find(*SONG, "Lyrics", "lyrics.srt")
    assert in_drive.data == b"BAD EDIT"

    aside = put_back(live, tar)
    assert live.read("lyrics.srt") == b"good"
    assert in_drive.data == b"BAD EDIT"  # nobody has decided yet
    assert [(a["path"], a["kind"]) for a in live.status()["attention"]] == [
        ("lyrics.srt", "conflict")]
    # What did not change is in step again by itself, and what is newer is still there.
    assert live.link("midi/a.mid").state == live.link("midi/later.mid").state == "synced"
    assert live.read("midi/later.mid") == b"made after the backup"
    assert (aside / "project" / "songs" / MANLIO / "lyrics.srt").read_bytes() == b"BAD EDIT"
    assert (aside / "live.db").is_file()

    live.ask("keep_site")
    assert in_drive.data == b"good" and live.status()["attention"] == []


@pytest.mark.parametrize("asked", ["keep_drive", None])
def test_what_was_half_done_at_the_backup_decides_nothing(live, asked):
    """An upload on its way, or an answer to an old question, must not overwrite either side."""
    live.write("midi/a.mid", b"zero")
    live.run()
    live.drive.person_edits(live.drive.find(*SONG, "MIDI", "a.mid"), b"theirs")
    live.write("midi/a.mid", b"ours")
    live.run()
    from sqlmodel import Session

    link = live.link("midi/a.mid")
    link.action, link.creating = asked, 1
    with Session(live.engine) as db:
        db.merge(link)
        db.commit()
    put_back(live, backup(live))
    assert live.read("midi/a.mid") == b"ours"
    assert live.drive.find(*SONG, "MIDI", "a.mid").data == b"theirs"
    assert live.link("midi/a.mid").state == "conflict"


def test_a_file_removed_on_the_site_does_not_come_back(live):
    row = live.write("midi/a.mid", b"zero")
    live.run()
    live.store.remove(MANLIO, "midi/a.mid", author="A", base_version=row.sha256)
    live.run()
    put_back(live, backup(live))
    assert "midi/a.mid" not in live.store.files(MANLIO)


@pytest.mark.parametrize("spoil", ["cut", "no database", "outside"])
def test_a_bad_backup_changes_nothing(live, spoil):
    live.write("lyrics.srt", b"now")
    data = backup(live).getvalue()
    if spoil == "cut":
        data = data[: len(data) // 2]
    else:
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w") as tar:
            info = tarfile.TarInfo("x" if spoil == "no database" else "../../evil")
            tar.addfile(info, io.BytesIO(b""))
        data = out.getvalue()
    live.engine.dispose()
    before = (live.data_dir / "live.db").read_bytes()
    with pytest.raises((tarfile.TarError, OSError, ValueError)):
        restore(live.data_dir, io.BytesIO(data))
    assert (live.data_dir / "live.db").read_bytes() == before
    assert live.read("lyrics.srt") == b"now"


def test_the_guide_uses_it():
    guide = (REPO / "docs" / "deploy-live.md").read_text(encoding="utf-8")
    assert "-m rambass.hosted.restore" in guide
