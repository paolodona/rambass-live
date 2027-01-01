"""BOSS GX-100 pedalboard control over MIDI.

What the unit does, as tested on the pedal itself (the ``gx100`` repo,
firmware 2.05, 2026-09-06):

* A bare **Program Change** ``n`` loads memory ``n`` (``U01-1`` is 0, ``U32-4``
  is 127), on the unit's play screen with ``MAP SELECT: FIX``. Which of those
  two conditions matters has not been separated.
* **Never send Bank Select** (CC#0 / CC#32). After that pair and a Program
  Change the unit stopped answering SysEx until its power was pulled. So
  nothing past ``U32-4`` can be selected from here.
* Channel voice messages are acted on when their channel matches
  ``MENU:MIDI:MIDI SETTING:RX CHANNEL``. CC#1-31, #33-63 and #64-95 are assign
  sources, and the unit follows MIDI clock when ``SYNC CLOCK`` is not
  ``INTERNAL`` (Roland's *GX-100 MIDI Implementation*, not tested).

``config/gx100.yaml`` can still list which program selects which memory, for a
pedal set to ``MAP SELECT: PROG``. That setting has not been tested.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import mido
import yaml

from .manifest import Song
from .midiio import TICKS_PER_BEAT
from .project import Project, ProjectError

#: Total addressable memories: 200 user (U01-1..U50-4) + 100 preset (P01-1..P25-4).
USER_MEMORIES = 200
PRESET_MEMORIES = 100
TOTAL_MEMORIES = USER_MEMORIES + PRESET_MEMORIES

MAX_BANK = 2          # banks an old list or project may name; only 0 is ever sent
SLOTS_PER_BANK = 128  # program change 0-127

CONFIG_NAME = "gx100.yaml"


def memory_to_index(memory: str) -> int:
    """``"U01-1"`` -> 0, ``"U50-4"`` -> 199, ``"P01-1"`` -> 200."""
    text = memory.strip().upper()
    if len(text) < 4 or text[0] not in "UP" or "-" not in text:
        raise ProjectError(f"not a GX-100 memory name: {memory!r} (expected e.g. U03-2)")
    bank_text, _, slot_text = text[1:].partition("-")
    if not bank_text.isdigit() or not slot_text.isdigit():
        raise ProjectError(f"not a GX-100 memory name: {memory!r}")
    bank, slot = int(bank_text), int(slot_text)
    limit = 50 if text[0] == "U" else 25
    if not 1 <= bank <= limit or not 1 <= slot <= 4:
        raise ProjectError(
            f"{memory!r} is out of range "
            f"({'U01-1..U50-4' if text[0] == 'U' else 'P01-1..P25-4'})"
        )
    base = 0 if text[0] == "U" else USER_MEMORIES
    return base + (bank - 1) * 4 + (slot - 1)


def index_to_memory(index: int) -> str:
    """Inverse of :func:`memory_to_index`."""
    if not 0 <= index < TOTAL_MEMORIES:
        raise ProjectError(f"memory index {index} outside 0-{TOTAL_MEMORIES - 1}")
    prefix = "U" if index < USER_MEMORIES else "P"
    local = index if index < USER_MEMORIES else index - USER_MEMORIES
    return f"{prefix}{local // 4 + 1:02d}-{local % 4 + 1}"


class NeedsBankSelect(ProjectError):
    """A memory only Bank Select could reach, which is never sent."""


@dataclass
class ProgramMap:
    """Which (bank, program change) slot selects which memory.

    ``assignments`` maps ``(bank, program)`` to a memory name. Anything not
    listed falls back to the sequential default — bank 0 slot 0 is ``U01-1``,
    slot 1 is ``U01-2``, and so on — which is the layout ``rambass gx100 map``
    prints for you to enter into the pedal.
    """

    channel: int = 1
    assignments: dict[tuple[int, int], str] = field(default_factory=dict)
    sequential_default: bool = True

    def slot_for(self, memory: str) -> tuple[int, int]:
        """Memory name -> ``(bank, program_change)``. The bank is always 0."""
        wanted = memory.strip().upper()
        for slot, assigned in sorted(self.assignments.items()):
            if assigned.upper() == wanted:
                if slot[0]:
                    raise NeedsBankSelect(
                        f"memory {memory!r} is listed in bank {slot[0]}, which needs Bank "
                        "Select. The pedal does not survive it, so it is never sent"
                    )
                return slot
        if not self.sequential_default:
            raise ProjectError(
                f"memory {memory!r} is not in the GX-100 program map and "
                "sequential_default is off — add it to config/gx100.yaml"
            )
        index = memory_to_index(wanted)
        if index >= SLOTS_PER_BANK:
            raise NeedsBankSelect(
                f"{memory!r} cannot be selected: a Program Change reaches U01-1 to U32-4, "
                "and Bank Select is never sent"
            )
        return 0, index

    def memory_for(self, bank: int, program: int) -> str:
        if (bank, program) in self.assignments:
            return self.assignments[(bank, program)]
        index = bank * SLOTS_PER_BANK + program
        if index >= TOTAL_MEMORIES:
            return "(unassigned)"
        return index_to_memory(index)

    def table(self, limit: int | None = None) -> list[tuple[int, int, str]]:
        """``(bank, program, memory)`` rows that can be sent, for printing or checking."""
        rows = [(0, program, self.memory_for(0, program)) for program in range(SLOTS_PER_BANK)]
        return rows[:limit] if limit else rows


def load_program_map(project: Project | None = None) -> ProgramMap:
    project = project or Project.discover()
    path = project.config_dir / CONFIG_NAME
    if not path.is_file():
        return ProgramMap()
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    assignments: dict[tuple[int, int], str] = {}
    for entry in data.get("assignments") or []:
        bank = int(entry["bank"])
        program = int(entry["pc"])
        if not 0 <= bank <= MAX_BANK:
            raise ProjectError(f"{path}: bank must be 0-{MAX_BANK}, got {bank}")
        if not 0 <= program <= 127:
            raise ProjectError(f"{path}: pc must be 0-127, got {program}")
        assignments[(bank, program)] = str(entry["memory"]).upper()
    return ProgramMap(
        channel=int(data.get("channel", 1)),
        assignments=assignments,
        sequential_default=bool(data.get("sequential_default", True)),
    )


@dataclass(frozen=True)
class PatchEvent:
    """A resolved patch change ready to be written as MIDI."""

    seconds: float
    bar: int
    memory: str
    bank: int
    program: int
    name: str = ""


def resolve_patch_changes(song: Song, program_map: ProgramMap) -> list[PatchEvent]:
    """Turn the manifest's patch changes into program changes."""
    timeline = song.timeline()
    events: list[PatchEvent] = []
    for change in sorted(song.patch_changes, key=lambda c: c.bar):
        bank, program = program_map.slot_for(change.memory)
        events.append(
            PatchEvent(
                seconds=timeline.bar_beat_to_seconds(change.bar, 1.0),
                bar=change.bar,
                memory=change.memory,
                bank=bank,
                program=program,
                name=change.name,
            )
        )
    return events


def write_patch_midi(
    path: str | Path,
    song: Song,
    program_map: ProgramMap,
    *,
    lead_ms: float = 120.0,
    ticks_per_beat: int = TICKS_PER_BEAT,
) -> tuple[Path, list[PatchEvent]]:
    """Write a MIDI file of program changes for one song.

    *lead_ms* pulls every change slightly earlier. Switching a memory is not
    instantaneous and a patch that lands exactly on the downbeat arrives late —
    a hair early is inaudible, a hair late is a missed entry. The first change of
    the song is never pulled before the start of the file.
    """
    events = resolve_patch_changes(song, program_map)
    timeline = song.timeline()
    channel = max(0, min(15, song.gx100_channel - 1))

    midi = mido.MidiFile(type=1, ticks_per_beat=ticks_per_beat)
    track = mido.MidiTrack()
    track.name = f"GX-100 ch{song.gx100_channel}"
    midi.tracks.append(track)
    track.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(song.bpm), time=0))

    cursor = 0
    for event in events:
        seconds = max(0.0, event.seconds - lead_ms / 1000.0)
        tick = max(0, int(round(timeline.seconds_to_quarters(seconds) * ticks_per_beat)))
        track.append(
            mido.Message("program_change", channel=channel, program=event.program,
                         time=tick - cursor)
        )
        cursor = tick

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    midi.save(str(path))
    return path, events


def patch_sheet(songs: list[Song], program_map: ProgramMap) -> str:
    """A printable cheat sheet — the page that gets taped to the pedalboard."""
    lines = [
        "# GX-100 patch sheet — Ramba S.S.",
        "",
        "One row per patch change, in running order. `PC` is what the backing",
        "track sends; `memory` is what should light up on the pedal.",
        "",
    ]
    for index, song in enumerate(songs, start=1):
        events = resolve_patch_changes(song, program_map)
        lines.append(f"## {index:02d}. {song.title}  —  {song.bpm:g} BPM, "
                     f"MIDI ch {song.gx100_channel}")
        if not events:
            lines += ["", "_no patch changes programmed yet_", ""]
            continue
        lines += [
            "",
            "| bar | time | memory | PC | what |",
            "|----:|-----:|:-------|---:|:-----|",
        ]
        timeline = song.timeline()
        for event in events:
            audio = timeline.audio_time(event.bar, 1.0)
            minutes, seconds = divmod(audio, 60)
            lines.append(
                f"| {event.bar} | {int(minutes)}:{seconds:04.1f} | `{event.memory}` | "
                f"{event.program} | {event.name or ''} |"
            )
        lines.append("")
    return "\n".join(lines)
