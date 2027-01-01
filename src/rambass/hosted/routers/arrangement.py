"""Where the parts of a song start, and which pedal sound goes with them.

Bars come in and go out as musical bars. Only the sentences say Reaper bars, which is what the
person reading them has on screen.
"""

from __future__ import annotations

import logging
import math
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ...align import AlignMap, Anchor, load_align, save_align
from ...audio import AudioError
from ...bar_one import find_bar_one
from ...beats import stem_envelope
from ...gx100 import (
    CONFIG_NAME,
    NeedsBankSelect,
    ProgramMap,
    index_to_memory,
    load_program_map,
    memory_to_index,
)
from ...manifest import MANIFEST_NAME, PatchChange, Section, Song
from ...pieces import applicable
from ...project import ProjectError
from ..align_jobs import FIT, fit_needs
from ..deps import CurrentUser, Db, StoreDep, require_same_origin
from ..errors import ApiError
from ..page import ref_of, song_page
from ..store import Store, StoreError
from .songs import SongDep, drums_follow

log = logging.getLogger("live.arrangement")
router = APIRouter(prefix="/songs/{album}/{folder}", tags=["arrangement"],
                   dependencies=[Depends(require_same_origin)])

MAX_BAR = 2000


def _needs(song: Song, piece: str) -> None:
    if piece not in applicable(song):
        raise ApiError(404, "not_found", "This song does not need that piece.")


# ── words, or none ───────────────────────────────────────────────────────
class NoWords(BaseModel):
    base_version: str
    no_words: bool


@router.put("/no-words")
def put_no_words(request: Request, body: NoWords, song: SongDep, store: StoreDep, db: Db,
                 user: CurrentUser) -> dict:
    """This song has nothing to sing, so a title card is enough. Or it has after all."""
    _needs(song, "lyrics")

    def edit(song: Song) -> None:
        song.no_words = body.no_words

    return _save(request, song, store, db, user, edit, body.base_version,
                 "No words in this song" if body.no_words else "This song has words")


# ── sections ─────────────────────────────────────────────────────────────
class Position(BaseModel):
    bar: int
    beat: float = 1.0


class SectionIn(BaseModel):
    name: str = Field(max_length=60)
    bar: int = Field(ge=1, le=MAX_BAR)
    beat: float = Field(default=1.0, ge=1, lt=65, allow_inf_nan=False)
    #: Where this section was in the version being edited, so what the page does not show (how
    #: its drums are played, its note) moves with it. None for a new one.
    was: Position | None = None


class Sections(BaseModel):
    base_version: str
    sections: list[SectionIn] = Field(max_length=200)


def _placed(song: Song, wanted: list[SectionIn]) -> list[Section]:
    before = {s.position: s for s in song.sections}
    out: dict[tuple[int, float], Section] = {}
    for item in sorted(wanted, key=lambda s: (s.bar, s.beat)):
        name, position = item.name.strip(), (item.bar, item.beat)
        ruler = item.bar + song.count_in_bars
        beats = song.timeline().time_signature_at(item.bar)[0]
        if not name:
            raise ProjectError(f"The section at bar {ruler} needs a name.")
        if position in out:
            raise ProjectError(f"{out[position].name} and {name} both start at bar {ruler} "
                               f"beat {item.beat:g}. Move one of them.")
        if item.beat >= beats + 1:
            raise ProjectError(f"{name} starts at beat {item.beat:g}, but bar {ruler} has "
                               f"{beats} beats.")
        if song.bars and item.bar > song.bars:
            raise ProjectError(f"{name} starts after the last bar the band plays, bar "
                               f"{song.bars + song.count_in_bars}.")
        section = Section(name, item.bar, item.beat)
        if item.was is not None:
            old = before.pop((item.was.bar, item.was.beat), None)
            if old is None:
                raise ProjectError(f"{name} is not where this page thought. Load the page again.")
            section.note, section.backbeat = old.note, old.backbeat
            section.voicing, section.hats = old.voicing, old.hats
        out[position] = section
    return list(out.values())


@router.put("/sections")
def put_sections(request: Request, body: Sections, song: SongDep, store: StoreDep, db: Db,
                 user: CurrentUser) -> dict:
    _needs(song, "facts")

    def edit(song: Song) -> None:
        song.sections = _placed(song, body.sections)

    page = _save(request, song, store, db, user, edit, body.base_version, "Sections")
    # The drum part is built section by section, so it is made again without being asked.
    remaking = drums_follow(request, store, ref_of(song), song, user.name)
    return {**page, "remaking": ["drums"] if remaking else []}


def _save(request: Request, song: Song, store: Store, db: Db, user: CurrentUser, edit,
          base_version: str, note: str) -> dict:
    ref = ref_of(song)
    store.edit_song(ref, edit, author=user.name, base_version=base_version, note=note)
    return song_page(request.app, db, store.song(*ref.split("/")), user)


# ── what is known about the recording ────────────────────────────────────
def _recording(song: Song) -> dict | None:
    """`practice/align.yaml`: where bars and beats are in the original recording. It is made by
    measuring the recording; the site only reads it."""
    try:
        found = load_align(song.path("practice", "align.yaml"))
        anchors = [{"bar": a.bar, "beat": a.beat, "at": a.at}
                   for a in sorted(found.anchors, key=lambda a: a.position)
                   if math.isfinite(a.at) and math.isfinite(a.beat) and a.beat >= 1]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, yaml.YAMLError):
        log.warning("%s: practice/align.yaml cannot be read", ref_of(song))
        return None
    return {"source": found.source, "anchors": anchors} if anchors else None


@router.get("/arrangement")
def get_arrangement(song: SongDep, _user: CurrentUser) -> dict:
    """What placing things by ear needs and the song page does not have."""
    return {"recording": _recording(song),
            "tempo_changes": [change.to_dict() for change in song.tempo_changes]}


# ── bar 1 in the recording ───────────────────────────────────────────────
MAP = "practice/align.yaml"
#: What a recording was found to say, by the files listened to: it takes some seconds to hear.
_guesses: dict[tuple, float | None] = {}


class BarOne(BaseModel):
    at: float = Field(ge=0, le=3600, allow_inf_nan=False)


def _guess(song: Song) -> float | None:
    paths = [p for p in map(song.stem_path, ("drums", "bass", "other")) if p]
    paths = paths or [p for p in [song.source_path()] if p]
    if not paths or song.tempo_changes:
        return None
    key = (song.bpm, *((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths))
    if key not in _guesses:
        try:
            _guesses[key] = find_bar_one([stem_envelope(p) for p in paths], song.bpm)
        except (AudioError, OSError):
            log.warning("%s: bar 1 could not be looked for", ref_of(song), exc_info=True)
            return None
    return _guesses[key]


@router.get("/bar-one")
def get_bar_one(song: SongDep, _user: CurrentUser) -> dict:
    """A suggestion for a finished base nobody has marked, to be confirmed by ear. Never saved
    by itself, and not offered where the drum work measures bar 1."""
    if song.drums_origin != "backing-track" or _recording(song):
        return {"guess": None}
    found = _guess(song)
    return {"guess": None if found is None else round(found, 3)}


@router.put("/bar-one")
def put_bar_one(request: Request, body: BarOne, song: SongDep, store: StoreDep,
                user: CurrentUser) -> dict:
    """Bar 1 as somebody heard it. **The ear wins over the measurement**: where the beats were
    measured, bar 1 moves, and they are measured again from it (the fit keeps bar 1)."""
    ref = ref_of(song)
    version = store.version(ref, MAP)
    found = load_align(song.path("practice", "align.yaml"))
    measured = len(found.anchors) > 1
    if measured and (why := fit_needs(song)):
        raise ApiError(409, "conflict", why)
    one = Anchor(bar=1, at=body.at)
    if measured:
        # The other beats stay until the new measurement: the recording is still the same.
        later = [a for a in found.anchors if a.position > one.position and a.at > body.at]
        made_map = replace(found, anchors=[one, *later])
    else:
        made_map = AlignMap(anchors=[one], source=song.source_audio or "",
                            detected_bpm=song.bpm, note="bar 1 set by ear on the site")
    with tempfile.TemporaryDirectory() as folder:
        made = Path(folder) / "align.yaml"
        save_align(made, made_map)
        data = made.read_bytes()
    store.write(ref, MAP, data, author=user.name, base_version=version)
    if measured:
        # Asked for in so many words: the site never measures over a changed map by itself.
        request.app.state.jobs.enqueue(ref, FIT, {"replace": True}, user.name)
    return get_arrangement(store.song(*ref.split("/")), user)


# ── the pedal ────────────────────────────────────────────────────────────
class ChangeIn(BaseModel):
    bar: int = Field(ge=1, le=MAX_BAR)
    memory: str = Field(max_length=10)
    name: str = Field(default="", max_length=60)


class Pedal(BaseModel):
    base_version: str
    changes: list[ChangeIn] = Field(max_length=200)
    not_needed: bool = False


def _pedal_map(store: Store) -> tuple[ProgramMap | None, list[dict], str | None]:
    """The program map, the sounds written down with it, and what is wrong with the file."""
    try:
        path = store.project.config_dir / CONFIG_NAME
        found = load_program_map(store.project)
        data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
        sounds = [{"memory": str(entry["memory"]).upper(), "name": str(entry.get("note") or "")}
                  for entry in (data or {}).get("assignments") or []]
    except (ProjectError, OSError, ValueError, TypeError, KeyError, AttributeError,
            yaml.YAMLError):
        log.exception("%s cannot be read", CONFIG_NAME)
        return None, [], "The list of the band's pedal sounds cannot be read. Tell Paolo."
    return found, sounds, None


def _unmapped(found: ProgramMap | None, memory: str) -> str | None:
    if found is None:
        return None
    try:
        found.slot_for(memory)
    except NeedsBankSelect:
        return f"The site cannot select {memory}. Use a sound from U01-1 to U32-4."
    except ProjectError:
        return f"{memory} is not in the pedal's program map, so the site cannot send it."
    return None


def _named_elsewhere(store: Store) -> Iterator[PatchChange]:
    """What the band calls its sounds in every song. Reading all the songs takes a second, so the
    ones that list no change are not even parsed."""
    for ref in store.refs():
        try:
            if "memory:" in store.path(ref, MANIFEST_NAME).read_text(encoding="utf-8"):
                yield from store.song(*ref.split("/")).patch_changes
        except (StoreError, ProjectError, OSError, ValueError, TypeError, KeyError,
                AttributeError, yaml.YAMLError):
            log.warning("%s cannot be read", ref)


@router.get("/pedal")
def get_pedal(song: SongDep, store: StoreDep, _user: CurrentUser) -> dict:
    _needs(song, "pedal")
    found, sounds, problem = _pedal_map(store)
    known = {sound["memory"] for sound in sounds}
    for change in _named_elsewhere(store):  # the first name wins
        if change.name and change.memory not in known:
            known.add(change.memory)
            sounds.append({"memory": change.memory, "name": change.name})
    return {
        "version": store.version(ref_of(song), MANIFEST_NAME),
        "not_needed": song.gx100_not_needed and not song.patch_changes,
        "changes": [{"bar": c.bar, "memory": c.memory, "name": c.name,
                     "problem": _unmapped(found, c.memory)}
                    for c in sorted(song.patch_changes, key=lambda c: c.bar)],
        "sounds": sorted(sounds, key=lambda s: s["memory"]),
        "map_problem": problem,
    }


def _changes(song: Song, wanted: list[ChangeIn]) -> list[PatchChange]:
    out: dict[int, PatchChange] = {}
    for item in sorted(wanted, key=lambda c: c.bar):
        ruler = item.bar + song.count_in_bars
        if item.bar in out:
            raise ProjectError(f"There are two pedal changes at bar {ruler}. Keep one of them.")
        if song.bars and item.bar > song.bars:
            raise ProjectError(f"The change at bar {ruler} is after the last bar the band plays, "
                               f"bar {song.bars + song.count_in_bars}.")
        try:
            memory = index_to_memory(memory_to_index(item.memory))  # u3-2 is U03-2
        except (ProjectError, ValueError):
            raise ProjectError(f"{item.memory.strip() or 'An empty name'} is not a sound on the "
                               "pedal. They are called U01-1 to U50-4 and P01-1 to P25-4."
                               ) from None
        out[item.bar] = PatchChange(item.bar, memory, item.name.strip())
    return list(out.values())


@router.put("/pedal")
def put_pedal(request: Request, body: Pedal, song: SongDep, store: StoreDep, db: Db,
              user: CurrentUser) -> dict:
    _needs(song, "pedal")
    if body.not_needed and body.changes:
        raise ApiError(422, "invalid", "Take the pedal changes out before saying that this song "
                       "needs none.")

    def edit(song: Song) -> None:
        song.patch_changes = _changes(song, body.changes)
        song.gx100_not_needed = body.not_needed

    return _save(request, song, store, db, user, edit, body.base_version, "Pedal changes")
