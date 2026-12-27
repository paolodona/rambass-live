"""The song's one Reaper project, `reaper/<slug>.RPP`, made once and then kept up to date.

Somebody presses the button once. From then on every change of what is in it -- drums, backing
tracks, sections, tempo, video -- goes into that same file, and so does a version somebody saved
in Reaper from an older one. `rambass.rpp.merge` changes only what the app put there. A merge that
changes nothing writes nothing, so saving in Reaper does not start a round of updates.

The paths in it are those of the Drive folder, because that is where it is opened.
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING

from sqlmodel import Session, select

from ..manifest import MANIFEST_NAME, Song
from ..project import ProjectError
from ..rpp import TEMPO_CHANGES, merge, wanted
from .drive import names
from .drive.models import DriveFile
from .errors import ApiError
from .show import length_of

if TYPE_CHECKING:
    from .db.models import FileVersion
    from .jobs import JobRun, Jobs

log = logging.getLogger("live.reaper")

KIND = "reaper_project"
SITE = "The site"
STICKS = "render/sticks.wav"
FOLDERS = ("midi/", "render/", "source/", "stems/", "practice/", "video/")


def needs(song: Song) -> str:
    if song.drums_origin == "a-cappella":
        return "This song is sung without a backing track, so it needs no Reaper project."
    return TEMPO_CHANGES if song.tempo_changes else ""


def in_drive(db: Session, ref: str, path: str) -> str:
    """*path* of a song as its Reaper project sees it: ``../Audio/Stems/bass.wav``.

    Drive's own name for it when it has one: a person may have renamed it, and two files that
    want one name are told apart there (`DriveSync._free_name`, which this follows for a file
    that has not gone up yet)."""
    link = db.exec(select(DriveFile).where(DriveFile.ref == ref, DriveFile.path == path)).first()
    if link is not None:
        folder, name = link.folder.partition("/")[2].partition("/")[2], link.name
    else:
        place = names.drive_place(path)
        if place is None:
            raise ProjectError(f"{path} does not go to Drive, so Reaper cannot find it there.")
        from .drive.engine import DriveSync

        folder = place[0]
        name = DriveSync._free_name(db, f"song:{ref}/{folder}", place[1], path)
    return f"../{folder}/{name}"


def make(run: JobRun) -> str:
    from .jobs import JobFailed

    _dummy(run)
    path = names.project_path(run.ref)
    file = run.store.path(run.ref, path)
    old = file.read_bytes().decode("utf-8", "surrogateescape") if file.is_file() else None
    try:
        with Session(run.engine) as db:
            want = wanted(run.song, ref=run.ref, length=length_of, place=lambda p: in_drive(
                db, run.ref, p.relative_to(run.song.dir).as_posix()))
        new = merge(old, want)
    except ProjectError as exc:
        raise JobFailed(str(exc)) from exc
    left_out = f" Left out, because it cannot be read: {', '.join(want.skipped)}." \
        if want.skipped else ""
    if new == old:
        return "The Reaper project is up to date." + left_out
    run.save(data={path: new.encode("utf-8", "surrogateescape")})
    return ("The Reaper project is ready." if old is None else
            "The Reaper project has the latest changes.") + left_out


def _dummy(run: JobRun) -> None:
    """A song whose count-in is not made yet gets sticks, and they follow the bars and the tempo.
    Sticks somebody uploaded stay as they are."""
    from .gigfile import dummy_count_in

    song = run.song
    if not song.count_in_bars or song.own_count_in_path() or song.drums_origin == "a-cappella":
        return
    rows = run.store.history(run.ref, STICKS, limit=1)
    file = run.store.path(run.ref, STICKS)
    if file.is_file() and not (rows and rows[0].source == "job"):
        return
    data = dummy_count_in(song.timeline())
    if not file.is_file() or file.read_bytes() != data:
        run.save(data={STICKS: data}, note="Sticks for the count-in")


def keep_current(jobs: Jobs, ref: str, author: str) -> None:
    """Only a song that has a project: making the first one is for a person to ask."""
    if jobs.store.version(ref, names.project_path(ref)) is None:
        return
    with contextlib.suppress(ApiError):
        jobs.enqueue(ref, KIND, {}, author or SITE)


def on_change(jobs: Jobs, row: FileVersion) -> None:
    """Store listener. The project itself counts when it came from outside: somebody saved it."""
    mine = row.path == names.project_path(row.ref) and row.source != "job"
    if not (mine or row.path == MANIFEST_NAME or row.path.startswith(FOLDERS)):
        return
    if row.ref in jobs.store.refs():
        keep_current(jobs, row.ref, row.author)


def at_start(jobs: Jobs) -> None:
    """What changed while the site was away, or what a new version of the app puts in."""
    for ref in jobs.store.refs():
        with contextlib.suppress(Exception):
            keep_current(jobs, ref, SITE)


__all__ = ["KIND", "at_start", "in_drive", "keep_current", "make", "needs", "on_change"]
