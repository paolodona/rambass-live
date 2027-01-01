"""The gig file: everything the player on stage needs, in one zip called `<setlist>.rambashow`.

Every place in it is in seconds from the first click of the count-in, worked out here through
`Timeline` and nowhere in the player: changing a tempo or a count-in means downloading it again.
The count-in is the band's own when there is one (`render/count-in.*`), and else sticks made fresh
from the song's own numbers; a final bounce (`render/final.*`) has it in it and is played alone. The
words come as text, so a count-in changed after a rehearsal needs nothing rendered.
docs/gig-player.md describes the format.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import wave
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from sqlmodel import Session, select

from ..click import render_sticks
from ..gx100 import ProgramMap, load_program_map, resolve_patch_changes
from ..lyrics import LyricLine, prompter_lines
from ..manifest import Song
from ..pieces import _backing, _behind, _cues, inside
from ..project import ProjectError
from .drive.models import DriveFile, DriveFolder
from .lyrics_jobs import DRAFT, LYRICS, starts_of
from .page import ref_of
from .show import Show, the_show
from .store import Store
from .zipstream import Entry, ZipStream

log = logging.getLogger("live.gigfile")

FORMAT = 1
RATE = 48000
SUFFIX = ".rambashow"


def gig_file(store: Store, chosen: str | None) -> tuple[ZipStream, str] | None:
    """The zip and what to call it, or None when there is no such setlist. Every file is opened
    now, so somebody replacing one while it is on its way changes nothing about this zip."""
    found = the_show(store, chosen)
    if found is None:
        return None
    show, _lists = found
    entries: list[Entry] = []
    try:
        data = describe(store, show, entries)
        first = Entry.of("show.json", json.dumps(data, ensure_ascii=False, indent=1).encode())
        return ZipStream([first, *entries]), f"{show.setlist.path.stem}{SUFFIX}"
    except BaseException:
        for entry in entries:
            entry.file.close()
        raise


def describe(store: Store, show: Show, entries: list[Entry],
             sticks: list[tuple[Song, bytes]] | None = None) -> dict:
    """`show.json`. The files to pack are added to *entries*; *sticks*, when given, gets the
    count-ins made here, which are in no song folder."""
    try:
        programs = load_program_map(store.project)
    except (ProjectError, ValueError, KeyError, TypeError):
        programs = None
    used: list[tuple[Song, Path]] = []
    made = [] if sticks is None else sticks
    songs = [_song(store, show, slot.song, slot.index, slot.found, programs, entries, used, made)
             for slot in show.slots]
    # The same show is the same id, whenever it is downloaded: the player keeps its levels by song
    # and knows a file it has already prepared.
    same = hashlib.sha256(json.dumps(songs, sort_keys=True).encode()).hexdigest()
    return {"format": FORMAT, "id": same[:16], "setlist": show.setlist.path.stem,
            "name": show.setlist.name,
            "venue": show.setlist.venue, "date": show.setlist.date,
            "made": datetime.now(UTC).isoformat(timespec="seconds"), "songs": songs,
            "drive": _in_drive(store, used),
            "problems": [f"{ref} is on the list, but the site does not have this song."
                         for ref in show.unknown]}


def _song(store: Store, show: Show, song: Song, number: int, found: dict[str, Path],
          programs: ProgramMap | None, entries: list[Entry],
          used: list[tuple[Song, Path]], sticks: list[tuple[Song, bytes]]) -> dict:
    ref = ref_of(song)
    folder = f"media/{number:02d}-{song.slug}"
    timeline = song.timeline()
    count_in = timeline.count_in_seconds
    sung = song.drums_origin == "a-cappella"
    problems: list[str] = []
    files: dict[str, dict] = {}

    def add(role: str, path: Path, **more: object) -> None:
        name = f"{folder}/{role}{path.suffix.lower()}"
        try:
            handle = path.open("rb")
        except OSError:
            problems.append(f"The {role} is not there.")
            return
        stat = os.fstat(handle.fileno())
        entries.append(Entry(name, handle, stat.st_size, stat.st_mtime))
        files[role] = {"path": name, "bytes": stat.st_size, "sha256": _sha(store, song, path),
                       **more}
        used.append((song, path))

    final, own = inside(song, song.final_mix_path()), inside(song, song.own_count_in_path())
    if not sung:
        # `at`: where in the show's seconds the file starts.
        if final:
            add("backing", final, at=0)
        elif "backing" in found:
            add("backing", found["backing"], at=round(count_in, 4))
        else:
            problems.append("There is no backing track.")
        if not final:      # what the song page says of it; a final bounce is played instead
            problems += [f"Backing track: {warning}" for warning in _backing(song).warnings]
        if count_in and own and not final and "backing" in files:
            add("count", own, at=0)
        elif count_in and not final and "backing" in files:
            data = dummy_count_in(timeline)
            name = f"{folder}/count.wav"
            entries.append(Entry.of(name, data))
            sticks.append((song, data))
            files["count"] = {"path": name, "bytes": len(data),
                              "sha256": hashlib.sha256(data).hexdigest(), "at": 0}
    cues, _broken = _cues(song, inside(song, song.path(LYRICS)))
    if cues:
        used.append((song, song.path(LYRICS)))
    video = found.get("video")
    # One file per song, whoever made it: what was watched at home is what is on the wall. It can
    # be behind the words, so that is said; with no video the player writes the words itself.
    if video is not None:
        add("video", video)
        problems += _behind(song, video, "The video")
    elif cues:
        problems.append("There is no video yet, so the words show as plain text.")
    card = song.path("video", f"{song.slug}-card.png")
    if inside(song, card) and card.is_file():
        add("card", card)
    if not cues and not song.no_words:
        problems.append("The words are a draft nobody has used yet."
                        if song.path(DRAFT).is_file() else "There are no timed words.")
    out = {
        "ref": ref, "number": number, "title": song.title, "bpm": song.bpm, "key": song.key,
        # Nothing to play: sung without instruments, or the backing track is still missing.
        "silent": "backing" not in files,
        "run_on": show.setlist.runs_on(ref),
        "count_in": round(count_in, 4), "clicks": timeline.count_in_beats(),
        "bar_seconds": round(timeline.bar_length_seconds(1), 4),
        "beats": _beats(song, count_in),
        "sections": [{"name": s.name, "bar": s.bar,
                      "at": round(timeline.bar_beat_to_seconds(s.bar, s.beat) + count_in, 4)}
                     for s in song.sections],
        "wall": [_line(c) for c in cues],
        "prompter": [_line(c) for c in prompter_lines(cues, starts_of(store, song, ref, cues))]
        if cues else [],
        "words": _words(song) if not cues else "",
        "pedal": _pedal(song, programs, count_in, problems),
        "channel": song.gx100_channel, "files": files, "problems": problems,
    }
    return out


def _in_drive(store: Store, used: list[tuple[Song, Path]]) -> list[dict] | None:
    """Where Drive keeps every file the show was made from, so the player can compare the folder
    Google synced to its computer. None when the site has no Drive. `path` is inside Rambass Live,
    by the names Drive has now, and null for a file Drive does not have in this version yet."""
    with Session(store.engine) as db:
        rows = db.exec(select(DriveFolder).where(DriveFolder.made == 1))
        folders = {f.folder_id: f for f in rows}
        links = {(x.ref, x.path): x for x in db.exec(select(DriveFile))}
    if not any(f.key == "root" for f in folders.values()):
        return None
    by_key = {f.key: f for f in sorted(folders.values(), key=lambda f: f.ours)}

    def place(link: DriveFile) -> str | None:
        parts, folder = [link.name], by_key.get(link.folder)
        for _ in range(20):
            if folder is None:
                return None
            if folder.key == "root":
                return "/".join(reversed(parts))
            parts.append(folder.name)
            folder = folders.get(folder.parent_id or "")
        return None

    out = []
    for song, path in used:
        name = path.relative_to(song.dir).as_posix()
        sha = _sha(store, song, path)
        link = links.get((ref_of(song), name))
        there = link is not None and link.file_id and sha and link.synced_sha == sha
        out.append({"song": song.title, "file": name, "path": place(link) if there else None,
                    "bytes": path.stat().st_size, "sha256": sha})
    return out


def _line(cue: LyricLine) -> dict:
    return {"start": round(cue.start, 3), "end": round(cue.end, 3), "text": cue.text}


def _beats(song: Song, count_in: float) -> list[list[float]]:
    """`[seconds, bar, beat]` of the song itself, for the beat light and the bars left."""
    bars = song.bars or max((s.bar for s in song.sections), default=0) + 8
    return [[round(at + count_in, 4), bar, beat]
            for bar, beat, at in song.timeline().beats_between(1, bars + 1)]


def _words(song: Song) -> str:
    path = inside(song, song.path("lyrics.txt"))
    try:
        return path.read_text(encoding="utf-8-sig").strip() if path else ""
    except (OSError, ValueError):
        return ""


def _pedal(song: Song, programs: ProgramMap | None, count_in: float,
           problems: list[str]) -> list[dict]:
    if not song.patch_changes:
        if not song.gx100_not_needed and song.drums_origin != "a-cappella":
            problems.append("There are no pedal changes, and nobody said it needs none.")
        return []
    try:
        if programs is None:
            raise ProjectError("the pedal's list of sounds cannot be read")
        return [{"at": round(max(0.0, e.seconds + count_in), 4), "bank": e.bank,
                 "program": e.program, "memory": e.memory, "name": e.name}
                for e in resolve_patch_changes(song, programs)]
    except (ProjectError, ValueError, KeyError, TypeError) as exc:
        problems.append(f"The pedal changes cannot be sent: {exc}")
        return []


def dummy_count_in(timeline) -> bytes:
    """Plain sticks, until the band has made a count-in of its own."""
    samples = render_sticks(timeline, sample_rate=RATE)
    out = io.BytesIO()
    with wave.open(out, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


def _sha(store: Store, song: Song, path: Path) -> str:
    return store.version(ref_of(song), path.relative_to(song.dir).as_posix()) or ""


__all__ = ["FORMAT", "SUFFIX", "gig_file"]
