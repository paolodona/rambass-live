"""The drum grid: the part by section, what to hear it against, and what somebody changed.

Bars come in and go out as musical bars. `GET /drums` shows the part `song.yaml` describes *now*
(`drum_jobs.build`), not the MIDI file from before the last change; `drums_rebuild` writes that
file. So there is nothing on the grid that a rebuild would take away again.
"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

import yaml
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ...align import AlignMap, load_align
from ...audio import AudioError, ffmpeg_path
from ...drummap import CANONICAL, load_drum_map
from ...manifest import MANIFEST_NAME, Section, Song
from ...midiio import DrumPerformance, split_by_drum
from ...pieces import applicable
from ...project import ProjectError
from ...restore import bar_beat
from ...review import (
    ALIGNED_BED,
    NOTE_KINDS,
    PROMOTABLE,
    ClipSpan,
    Note,
    clip_offsets,
    clip_sources,
    clip_spans,
    demote_note,
    is_done,
    merge_notes,
    note_key,
    notes_payload,
    on_the_grid,
    promote_notes,
    warp_state,
)
from .. import media
from ..align_jobs import band
from ..deps import CurrentUser, StoreDep, require_same_origin
from ..drum_edits import (
    Edit,
    Ledger,
    and_nothing_else,
    apply,
    file_note,
    read_ledger,
    save_ledger,
    tick,
)
from ..drum_jobs import RESTORED, Built, build, can_even_out, take_behind
from ..errors import ApiError
from ..page import ref_of
from ..pitch import clip_shift
from ..previews import FORMATS, pitch_filter
from ..store import UNREADABLE, Invalid, Store
from .songs import SongDep, _conditions

log = logging.getLogger("live.drums")
router = APIRouter(prefix="/songs/{album}/{folder}/drums", tags=["drums"],
                   dependencies=[Depends(require_same_origin)])

MAX_EDITS = 3000
Side = Literal["ref", "ref-band", "cand", "cand-band"]
Instrument = Literal[tuple(CANONICAL)]  # type: ignore[valid-type]


def own_part(song: SongDep, _user: CurrentUser) -> Song:
    if "drums" not in applicable(song) or song.drums_origin in ("backing-track", "a-cappella"):
        raise ApiError(404, "not_found", "This song has no drum part of its own.")
    return song


OwnPart = Depends(own_part)


# ── how loud the grid is heard ───────────────────────────────────────────
#: A listening setting, one for everybody who opens the song. Its own file, not `song.yaml`:
#: moving a slider changes nothing of the part, so it must not date it or clash with an edit.
LEVELS = "qa/drum-levels.yaml"
MAX_LEVEL = 1.5
#: Each drum of the grid, and one for all of them together, against the band.
LEVEL_NAMES = ("master", *CANONICAL)
LEVELS_HEAD = ("# How loud each drum of the grid sounds on the site, for everyone.\n"
               "# 1 is full and is not written. The drum part and Reaper are not changed.\n")
Level = Annotated[float, Field(ge=0, le=MAX_LEVEL, allow_inf_nan=False)]


def read_levels(store: Store, ref: str) -> dict[str, float] | None:
    """The song's volumes, or None when nobody has set any (or the file cannot be read)."""
    try:
        data = yaml.safe_load(store.path(ref, LEVELS).read_text(encoding="utf-8"))["levels"]
        return {drum: float(level) for drum, level in data.items()
                if drum in LEVEL_NAMES and 0 <= float(level) <= MAX_LEVEL}
    except (OSError, KeyError, AttributeError, *UNREADABLE):
        return None


class LevelsIn(BaseModel):
    levels: dict[Literal[LEVEL_NAMES], Level]
    #: All of them, not only the ones that moved: what is not named goes back to full.
    replace: bool = False


@router.put("/levels")
def put_levels(body: LevelsIn, store: StoreDep, user: CurrentUser, song: Song = OwnPart) -> dict:
    ref = ref_of(song)
    with store.lock(ref):
        levels = {} if body.replace else read_levels(store, ref) or {}
        for drum, level in body.levels.items():
            if level == 1:
                levels.pop(drum, None)
            else:
                levels[drum] = round(level, 2)
        data = LEVELS_HEAD + yaml.safe_dump({"levels": levels}, sort_keys=True)
        store.write(ref, LEVELS, data.encode("utf-8"), author=user.name,
                    base_version=store.version(ref, LEVELS))
    return {"levels": levels}


# ── reading ──────────────────────────────────────────────────────────────
class _NoMap:
    """Nothing says where the bars are in the recording. The spans still are what they are."""

    mode = "offset"

    def source_at(self, seconds: float, _timeline: object) -> float:
        return seconds


def _map(song: Song) -> AlignMap | None:
    try:
        found = load_align(song.path("practice", "align.yaml"))
        if found.mode != "none":
            return found
    except (OSError, *UNREADABLE):
        pass
    return None


def _spans(song: Song, lined_up: AlignMap | None, built: Built | None) -> list[ClipSpan]:
    """The console's spans, and what plays before the first section when that is not bar 1. While
    nobody has said how long the song is, it goes at least to its last hit: one that is not on
    the grid is one nobody can correct."""
    if not song.bars and built:
        last = max((hit[0] for hit in _placed(built)), default=0)
        song = replace(song, bars=max(song.total_bars(), last))
    sections = sorted(song.sections, key=lambda s: s.position)
    if sections and sections[0].position > (1, 1.0):
        song = replace(song, sections=[Section("Start", 1), *sections])
    return [span for span in clip_spans(song, lined_up or _NoMap()) if span.duration > 0]


def _clip_key(sha: str, start: float, duration: float) -> str:
    return hashlib.sha256(f"{sha} {start:.4f} {duration:.4f}".encode()).hexdigest()


def _whole(spans: list[ClipSpan]) -> ClipSpan:
    """From the first section to the end of the last, as one: the grid's "All"."""
    first, last = spans[0], spans[-1]
    return replace(
        first, name="All", end_bar=last.end_bar, end_beat=last.end_beat,
        duration=last.candidate_start + last.duration - first.candidate_start,
        reference_duration=(last.reference_start + last.reference_duration
                            - first.reference_start))


def _clips(sources: dict, span: ClipSpan, grid: bool) -> dict[str, str]:
    return {side: _clip_key(found["sha"], *clip_offsets(span, side, warped=grid))[:16]
            for side, found in sources.items()}


def _on_grid(song: Song, lined_up: AlignMap | None) -> bool:
    """Does every side play on the grid's clock? With the band and the original drums both
    stretched with a current map (`review.on_the_grid`), and only then."""
    return lined_up is not None and on_the_grid(song)


def _sources(store: Store, song: Song, grid: bool = False) -> dict[str, dict]:
    """`{side: {path, sha}}`: what can be heard. The original is the stretched drum stem over the
    stretched band (`grid`) or nothing: nothing on a clock of its own stands in for it."""
    ref, out = ref_of(song), {}
    for side, source in clip_sources(song, warped=grid).items():
        if side.startswith("ref") and not grid:
            continue
        if side == "cand-band" and warp_state(
                song, ALIGNED_BED).state != "current":
            continue  # a band that fell behind drifts too; align_jobs makes it again
        if source.available:
            path = source.path.relative_to(song.dir).as_posix()
            if not (side == "cand" and not path.startswith("qa/")):  # a base is not the drums
                out[side] = {"path": path, "sha": store.version(ref, path)}
    return {side: found for side, found in out.items() if found["sha"]}


def _why_silent(song: Song, side: str) -> str:
    if side.startswith("ref"):
        if song.source_path() is None and not song.stem_path("drums"):
            return "There is no recording of this song on the site yet."
        return band(song)["why"] or (
            "The original is not lined up with the click yet, so it is not played here.")
    if side == "cand-band":
        return band(song)["why"] or (
            "The band without drums, lined up with the click, is not here yet. The band from the "
            "original does not stand in for it, because it drifts away from the click.")
    return "Nobody has played this part through the studio drum kit yet."


def _original(span: ClipSpan, grid: bool) -> dict | None:
    """Where the original plays this section, which is only ever on the grid's clock."""
    if not grid:
        return None
    return {"start": round(span.candidate_start, 5), "duration": round(span.duration, 5),
            "clock": "grid"}


def _sections(song: Song, built: Built | None, spans: list[ClipSpan], sources: dict,
              done: list[dict], grid: bool = False) -> list[dict]:
    timeline = song.timeline()
    marked = {s.position: s for s in song.sections}
    declared = {(a.bar, round(a.beat, 2), a.instrument) for a in song.drum_additions}
    hits = _placed(built) if built else []
    out = []
    for span in spans:
        section = marked.get((span.start_bar, span.start_beat))
        lo, hi = (span.start_bar, span.start_beat), (span.end_bar, span.end_beat)
        last = span.end_bar if span.end_beat > 1 else span.end_bar - 1
        out.append({
            "name": span.name, "bar": lo[0], "beat": lo[1], "end_bar": hi[0], "end_beat": hi[1],
            "start": round(span.candidate_start, 5), "duration": round(span.duration, 5),
            "marked": section is not None,
            "hats": section.hats if section else "", "voicing": section.voicing if section else {},
            "backbeat": section.backbeat if section else "",
            "bars": [{"bar": bar, "start": round(timeline.bar_beat_to_seconds(bar), 5),
                      "beats": timeline.time_signature_at(bar)[0],
                      "keep": bar in song.drum_keep or bar in song.drum_held,
                      "beat_seconds": round(timeline.bar_beat_to_seconds(bar, 2)
                                            - timeline.bar_beat_to_seconds(bar), 6)}
                     for bar in range(lo[0], last + 1)],
            "original": _original(span, grid),
            "clips": _clips(sources, span, grid),
            "done": is_done(done, *lo),
            "hits": [[*hit, 1] if (hit[0], round(hit[1], 2), hit[2]) in declared else list(hit)
                     for hit in hits if lo <= (hit[0], hit[1] + 0.002) and
                     (hit[0], hit[1] + 0.002) < hi],
        })
    return out


def _placed(built: Built) -> list[tuple[int, float, str, int]]:
    """Every hit as bar, beat, drum, loudness. Beat 5 of 4 is what rounding makes of the next 1."""
    timeline = built.performance.timeline
    return [(*bar_beat(timeline, hit.time), hit.instrument, hit.velocity)
            for hit in built.performance.sorted_hits()]


def _needs(song: Song) -> dict | None:
    """What has to happen before there is a part to correct: which button, and why."""
    if song.stem_path("drums"):
        return {"kind": "drums_transcribe", "message": "The drums of the recording are here on "
                "their own. The next step is to write them out as notes, which Paolo's computer "
                "does. After that you can listen and correct them here."}
    if song.source_path():
        return {"kind": "stems", "message": "The recording is here. First the drums have to be "
                "split from the rest of the band, then they are written out as notes. Paolo's "
                "computer does both."}
    return {"kind": None, "message": "This drum part comes from a recording, and there is no "
            "recording here yet. Upload one, or start with an empty grid and write the part "
            "yourself."}


NOT_EVENED = ("The sections were evened out before. With only one section that would make the "
              "whole song one bar, repeated, so the part is as it was played again. It is evened "
              "out when the sections are marked.")


def _built_if_open(store: Store, song: Song) -> Built | None:
    """The part, where the end of the song is not known without it."""
    return None if song.bars else build(song, store.project)


def _payload(store: Store, song: Song, built: Built | None, ledger: Ledger) -> dict:
    ref = ref_of(song)
    lined_up = _map(song)
    grid = _on_grid(song, lined_up)
    sources = _sources(store, song, grid)
    spans = _spans(song, lined_up, built)
    recording = song.source_path() or song.stem_path("drums")
    midi, candidate = song.path(RESTORED), song.path("qa", "candidate.wav")
    fresh = bool(built and not built.files and "cand" in sources and midi.is_file()
                 and candidate.stat().st_mtime >= midi.stat().st_mtime)
    return {
        "version": store.version(ref, MANIFEST_NAME),
        "origin": song.drums_origin, "start": built.start if built else None,
        "needs": None if built else _needs(song),
        "count_in_bars": song.count_in_bars, "bars": song.bars, "bpm": song.bpm,
        "subdivision": song.drum_subdivision,
        "instruments": list(CANONICAL),
        "sections": _sections(song, built, spans, sources, ledger.done, grid),
        "whole": {"clips": _clips(sources, _whole(spans), grid) if spans else {}},
        "notes": notes_payload(ledger.notes),
        "keeps_notes": song.drums_origin == "extracted",
        "audio": {side: {"available": side in sources,
                         "why": "" if side in sources
                         else _why_silent(song, side)}
                  for side in ("ref", "ref-band", "cand", "cand-band")},
        "band": band(song),
        "recording": recording.relative_to(song.dir).as_posix() if recording else None,
        "studio_kit": fresh,
        "rebuild": bool(built and built.files), "by_hand": built.by_hand if built else "",
        "can_even_out": bool(built and built.start == "recording" and not built.before_vote
                             and can_even_out(song)),
        "can_backbeat": bool(built and built.start == "recording" and not built.by_hand
                             and song.path("midi", "drums-raw.mid").is_file()),
        "not_evened": NOT_EVENED if built and built.not_evened else "",
        "take_behind": bool(built and built.start == "recording" and take_behind(song)),
        "levels": read_levels(store, ref),
    }


def _show(store: Store, song: Song) -> dict:
    return _payload(store, song, build(song, store.project), read_ledger(store, ref_of(song)))


@router.get("")
def get_drums(store: StoreDep, song: Song = OwnPart, scratch: bool = False) -> dict:
    """`scratch`: show an empty grid for a song that waits for a recording."""
    built = build(song, store.project)
    if built is None and scratch:
        built = build(replace(song, drums_origin="programmed"), store.project)
    return _payload(store, song, built, read_ledger(store, ref_of(song)))


# ── changing ─────────────────────────────────────────────────────────────
class EditIn(BaseModel):
    kind: Literal["missing-hit", "extra-hit", "swap-hit", "velocity"]
    bar: int = Field(ge=1, le=2000)
    beat: float = Field(ge=1, lt=65, allow_inf_nan=False)
    instrument: Instrument
    swap_to: Instrument | None = None
    velocity: int = Field(default=0, ge=0, le=127)
    comment: str = Field(default="", max_length=500)


class SectionPart(BaseModel):
    """How a section is played as a whole. What is left out stays as it is."""

    bar: int
    beat: float = 1.0
    hats: str | None = Field(default=None, max_length=300)
    voicing: dict[Instrument, Instrument] | None = None
    backbeat: Literal["", "sidestick", "snare"] | None = None


class Edits(BaseModel):
    base_version: str
    edits: list[EditIn] = Field(default_factory=list, max_length=MAX_EDITS)
    sections: list[SectionPart] = Field(default_factory=list, max_length=200)


class Preview(BaseModel):
    sections: list[SectionPart] = Field(max_length=200)


def _declare(song: Song, wanted: list[SectionPart]) -> None:
    for item in wanted:
        found = next((s for s in song.sections if s.bar == item.bar
                      and abs(s.beat - item.beat) < 1e-6), None)
        if found is None:
            raise Invalid("One of the sections is not there any more. Load the page again.")
        if item.hats is not None:
            found.hats = item.hats
        if item.voicing is not None:
            found.voicing = {a: b for a, b in item.voicing.items() if a != b}
        if item.backbeat is not None:
            found.backbeat = item.backbeat


def _part_or_empty(store: Store, song: Song) -> Built:
    built = build(song, store.project)
    if built is None:
        raise Invalid("There is no drum part to correct yet.")
    return built


@router.post("/preview")
def preview(body: Preview, store: StoreDep, song: Song = OwnPart) -> dict:
    """The grid as it would be with these section settings. Nothing is saved."""
    _declare(song, body.sections)
    try:
        song.validate()
        return _payload(store, song, _part_or_empty(store, song), Ledger("", [], []))
    except ProjectError as exc:
        raise Invalid(str(exc)) from exc


@router.put("/edits")
def put_edits(body: Edits, store: StoreDep, user: CurrentUser, song: Song = OwnPart) -> dict:
    """Everything somebody changed, together or not at all. Starting to write a part in a song
    that waits for a recording makes it a part that is written here."""
    ref = ref_of(song)
    keep = song.drums_origin == "extracted" and build(song, store.project) is not None
    edits = [Edit(e.kind, e.bar, e.beat, e.instrument, e.swap_to or "", e.velocity, e.comment)
             for e in body.edits]
    with store.lock(ref):
        ledger = read_ledger(store, ref)
        before = notes_payload(ledger.notes)

        def change(song: Song) -> None:
            if not keep:
                song.drums_origin = "programmed"
            _declare(song, body.sections)
            song.validate()
            apply(song, ledger, edits, keep_notes=keep,
                  part=lambda song: _part_or_empty(store, song).performance)

        store.edit_song(ref, change, author=user.name, base_version=body.base_version,
                        note=_what(edits, body.sections))
        song = store.song(*ref.split("/"))
        if keep and notes_payload(ledger.notes) != before:
            save_ledger(store, song, ref, ledger, author=user.name, note="Drum corrections")
        return _show(store, song)


class Keep(BaseModel):
    base_version: str
    bar: int = Field(ge=1, le=2000)
    keep: bool
    #: Keep the bar as the drummer played it, not as it is on screen now.
    as_played: bool = False


@router.put("/keep")
def put_keep(body: Keep, store: StoreDep, user: CurrentUser, song: Song = OwnPart) -> dict:
    """Hold a bar exactly as it is now (`drums.held`), have it as it was played, or let it go.

    Before the sections are evened out the bar also gets no vote and nothing stamped into it
    (`drums.keep`). After, it only gets held: taking a vote away would change other bars."""
    ref = ref_of(song)

    def part(song: Song) -> DrumPerformance:
        return _part_or_empty(store, song).performance

    def change(song: Song) -> None:
        bar = body.bar
        keep = set(song.drum_keep) - {bar}
        held = {other: hits for other, hits in song.drum_held.items() if other != bar}
        if body.keep and body.as_played:
            keep.add(bar)
        elif body.keep:
            built = _part_or_empty(store, song)
            held[bar] = [(beat, drum, loud)
                         for at, beat, drum, loud in _placed(built) if at == bar]
            if built.before_vote is None:
                keep.add(bar)

        def put() -> None:
            song.drum_keep, song.drum_held = sorted(keep), held

        and_nothing_else(song, part, put)

    note = ("Drum part: a bar as it was played" if body.keep and body.as_played
            else "Drum part: a bar kept as it is" if body.keep
            else "Drum part: a bar no longer kept")
    with store.lock(ref):
        store.edit_song(ref, change, author=user.name, base_version=body.base_version, note=note)
        return _show(store, store.song(*ref.split("/")))


def _what(edits: list[Edit], sections: list) -> str:
    parts = [f"{count} drum hit{'' if count == 1 else 's'}" if count else ""
             for count in (len(edits),)]
    if sections:
        parts.append("how sections are played")
    return "Drum part: " + " and ".join(p for p in parts if p)


# ── notes and progress ───────────────────────────────────────────────────
class NoteIn(BaseModel):
    kind: Literal[NOTE_KINDS]  # type: ignore[valid-type]
    bar: int = Field(ge=1, le=2000)
    beat: float = Field(default=1, ge=1, lt=65, allow_inf_nan=False)
    instrument: Instrument | None = None
    swap_to: Instrument | None = None
    comment: str = Field(default="", max_length=500)


class NoteAction(BaseModel):
    key: str = Field(max_length=800)
    action: Literal["promote", "demote", "dismiss", "reopen", "remove"]
    #: Needed for promote and demote, which change the part itself.
    base_version: str | None = None


class Done(BaseModel):
    bar: int
    beat: float = 1.0
    done: bool


@router.post("/notes", status_code=201)
def add_note(body: NoteIn, store: StoreDep, user: CurrentUser, song: Song = OwnPart) -> dict:
    """Something heard that nobody has decided about yet. It changes nothing in the part."""
    if body.kind not in PROMOTABLE and not body.comment.strip():
        raise Invalid("Write what you heard.")
    note = Note(bar=body.bar, beat=body.beat, kind=body.kind, instrument=body.instrument or "",
                swap_to=body.swap_to or "", comment=body.comment.strip(),
                created=date.today().isoformat())
    return _on_ledger(store, song, user.name, lambda ledger: file_note(song, ledger, note),
                      "Drum note")


def _named(ledger: Ledger, key: str) -> Note:
    for note in ledger.notes:
        if note_key(note) == key:
            return note
    raise ApiError(404, "not_found", "This note is gone. Load the page again.")


@router.post("/notes/act")
def act_on_note(body: NoteAction, store: StoreDep, user: CurrentUser,
                song: Song = OwnPart) -> dict:
    """Notes are named by what they say, so two people working on different ones do not clash."""
    if body.action in ("dismiss", "reopen", "remove"):
        def change(ledger: Ledger) -> None:
            note = _named(ledger, body.key)
            if note.status == "promoted":  # as `review.remove_note`: the edit would stay behind
                raise ApiError(409, "in_the_part", "This note is in the drum part. Take it back "
                               "first.")
            if body.action == "remove":
                ledger.notes.remove(note)
            else:
                note.status = "dismissed" if body.action == "dismiss" else "open"
        return _on_ledger(store, song, user.name, change, "Drum note")

    ref = ref_of(song)
    with store.lock(ref):
        ledger = read_ledger(store, ref)
        note = _named(ledger, body.key)

        def part(song: Song):
            return _part_or_empty(store, song).performance

        def edit(song: Song) -> None:
            if body.action == "demote":
                if note.status != "promoted":
                    raise Invalid("This note is not in the drum part. Load the page again.")
                and_nothing_else(song, part, lambda: demote_note(song, ledger.notes, body.key))
                return
            done: list = []
            and_nothing_else(song, part, lambda: done.append(promote_notes(song, [note])[0]))
            if not done[0]:
                raise Invalid("The site cannot tell from this note what to change. Change the "
                              "hit on the grid instead.")

        store.edit_song(ref, edit, author=user.name, base_version=body.base_version,
                        note="Drum note taken back" if body.action == "demote" else
                        "Drum note put into the part")
        ledger.notes, _merged = merge_notes(ledger.notes)
        song = store.song(*ref.split("/"))
        save_ledger(store, song, ref, ledger, author=user.name, note="Drum note")
        return _show(store, song)


@router.put("/done")
def put_done(body: Done, store: StoreDep, user: CurrentUser, song: Song = OwnPart) -> dict:
    """Tick a section off, or take the tick back. Two people doing this at once both count."""
    if body.done and not any(span.start_bar == body.bar and abs(span.start_beat - body.beat) < 1e-6
                             for span in _spans(song, None, None)):
        raise ApiError(404, "not_found", "This section is not there any more. Load the page "
                       "again.")
    return _on_ledger(store, song, user.name,
                      lambda ledger: tick(song, ledger, body.bar, body.beat, body.done),
                      "Section checked" if body.done else "Section to check again")


def _on_ledger(store: Store, song: Song, author: str, change: Callable[[Ledger], None],
               note: str) -> dict:
    """Answers with the notes and the ticks; the part has not moved."""
    ref = ref_of(song)
    with store.lock(ref):
        ledger = read_ledger(store, ref)
        change(ledger)
        save_ledger(store, song, ref, ledger, author=author, note=note)
    return {"notes": notes_payload(ledger.notes),
            "done": sorted([item["bar"], item["beat"]] for item in ledger.done)}


# ── listening ────────────────────────────────────────────────────────────
CLIPS_KEEP = 1024**3
_one_at_a_time = threading.Lock()


def cut_flac(source: Path, target: Path, start: float, duration: float,
             speed: int = 100, shift: int = 0) -> None:
    """A section, to the sample. FLAC because m4a adds a few hundredths of silence in front, a
    different few in every browser, and two takes have to start together.

    `speed` under 100 stretches it at the same pitch, which changing the browser's playback rate
    would not. `shift` moves it by semitones at the same length, the filter of the previews:
    first the pitch, then the speed, so each does only its own job."""
    wait = max(0.0, -start)
    moved = f",{pitch_filter(shift)}" if shift else ""
    slow = f",atempo={speed / 100}" if speed != 100 else ""
    done = subprocess.run(
        [ffmpeg_path(), "-v", "error", "-nostdin", "-y", "-threads", "1",
         "-protocol_whitelist", "file", "-format_whitelist", FORMATS,
         "-ss", f"{max(start, 0.0):.4f}", "-i", str(source), "-map", "0:a:0", "-vn",
         "-af", f"adelay={wait * 1000:.1f}:all=1,apad{moved}{slow}", "-t",
         f"{duration * 100 / speed:.4f}",
         "-ac", "1", "-ar", "44100", "-sample_fmt", "s16", "-f", "flac", str(target)],
        capture_output=True, check=False, timeout=120)
    if done.returncode != 0:
        raise AudioError("ffmpeg could not cut the section")


@router.get("/by-drum.mid")
def get_by_drum(store: StoreDep, song: Song = OwnPart) -> Response:
    """The drum part with one track for each drum, to mix the final version from."""
    part = song.best_drum_midi()
    if not part.is_file():
        raise ApiError(404, "not_found", "There is no drum part to download yet.")
    try:
        data = split_by_drum(part, load_drum_map(song.drum_map, store.project))
    except Exception as exc:  # noqa: BLE001 -- mido raises whatever it trips over
        raise ApiError(422, "bad_part", "The drum part is not a MIDI file the site can read."
                       ) from exc
    name = f"{song.slug}-drums-by-drum.mid"
    return Response(data, media_type="audio/midi", headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "X-Content-Type-Options": "nosniff"})


@router.api_route("/clip", methods=["GET", "HEAD"])
def get_clip(request: Request, side: Side, bar: int, store: StoreDep, song: Song = OwnPart,
             beat: float = 1.0, v: str = "", whole: bool = False,
             speed: int = 100, shift: Annotated[int, Query(ge=-12, le=12)] = 0) -> Response:
    """One section of one side (`whole`: all of them as one), on that side's clock
    (`review.clip_offsets`): the grid's for all four when the song is warped. `shift` not 0 asks
    for the pitch of the gig: only a side taken from the recording moves (`pitch.py`)."""
    if speed not in (100, 75, 50):
        raise ApiError(422, "bad_speed", "It plays at 100, 75 or 50 percent.")
    lined_up = _map(song)
    grid = _on_grid(song, lined_up)
    found = _sources(store, song, grid).get(side)
    spans = _spans(song, lined_up, _built_if_open(store, song))
    span = (_whole(spans) if whole and spans else
            next((s for s in spans if s.start_bar == bar and abs(s.start_beat - beat) < 1e-6),
                 None))
    if found is None or span is None:
        raise ApiError(404, "not_found", "This is not here to listen to.")
    start, duration = clip_offsets(span, side, warped=grid)
    key = _clip_key(found["sha"], start, duration)
    if v and v != key[:16]:
        raise ApiError(404, "gone", "This was replaced by a newer one. Load the page again.")
    how: dict = {}
    if speed != 100:
        how["speed"] = speed
    if moved := clip_shift(song, found["path"], shift):
        how["shift"] = moved
    if how:  # each speed and pitch is a file of its own; plain is the name it always had
        extra = f" {speed}" if speed != 100 else ""
        key = _clip_key(f"{found['sha']}{extra}{f' shift{moved}' if moved else ''}", start,
                        duration)
    folder = Path(request.app.state.previews.folder) / "clips"
    path = folder / f"{key}.flac"
    with _one_at_a_time:
        if not path.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            room = request.app.state.previews.room
            if room and not room.fits(int(duration * 8_820_000 / speed) + 4096, CLIPS_KEEP):
                raise ApiError(507, "full", "The disk is almost full. Tell Paolo.")
            tmp = folder / f".{uuid4().hex}.tmp"
            try:
                cut_flac(store.path(ref_of(song), found["path"]), tmp, start, duration, **how)
                os.replace(tmp, path)
            except (AudioError, OSError, subprocess.SubprocessError) as exc:
                log.warning("no clip of %s: %s", found["path"], exc)
                raise ApiError(422, "clip_failed", "This part of the recording cannot be played. "
                               "The file may be damaged.") from exc
            finally:
                tmp.unlink(missing_ok=True)
            _trim(folder)
        handle = path.open("rb")
    return media.send(handle, path.stat().st_size, name="clip.flac", etag=key,
                      cache=media.IMMUTABLE if v else media.REVALIDATE, **_conditions(request))


def _trim(folder: Path) -> None:
    total = 0
    for path in sorted(folder.glob("*.flac"), key=lambda p: p.stat().st_mtime, reverse=True):
        total += path.stat().st_size
        if total > CLIPS_KEEP:
            try:
                path.unlink(missing_ok=True)
            except OSError:  # being played right now (Windows); next time
                log.info("kept %s for now", path.name)

