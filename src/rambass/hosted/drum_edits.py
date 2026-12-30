"""What somebody changed on the drum grid, written down where the band's rules want it.

A change on the grid is an observation (`rambass.review.Note`): a hit is missing, one is too
many, or it is the wrong drum. For a part that came out of a recording it goes into the notes
ledger and is promoted at once, by the console's own functions, so the ledger, `song.yaml` and
the console on Paolo's PC all tell the same story. A part written from nothing has no ledger to
keep: nobody *heard* two hundred missing kicks.

What the console does not have to deal with is somebody changing their mind on the grid. Taking a
change back is `demote`, not a second change on top of the first.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import yaml

from ..drummap import CANONICAL
from ..manifest import Addition, Removal, Song
from ..midiio import DrumPerformance
from ..restore import _section_at
from ..review import (
    Note,
    demote_note,
    merge_notes,
    note_key,
    observation_of,
    promote_notes,
    write_ledger,
)
from .store import UNREADABLE, Invalid, Store

LEDGER, LEDGER_TEXT = "qa/review.yaml", "qa/review.md"
#: Two hits closer than this are one hit: half of what `restore.apply_edits` looks around.
SAME = 0.015
#: Beats are kept to three decimals, so the same place can be this far off itself.
NEAR = 0.005


@dataclass(frozen=True)
class Edit:
    """One change: `missing-hit`, `extra-hit`, `swap-hit` (`instrument` is what plays now, `to`
    what it should be) or `velocity`. Musical bars."""

    kind: str
    bar: int
    beat: float
    instrument: str
    to: str = ""
    velocity: int = 0
    comment: str = ""


# ── the ledger, through the store ────────────────────────────────────────
@dataclass
class Ledger:
    version: str
    notes: list[Note]
    done: list[dict]


def read_ledger(store: Store, ref: str) -> Ledger:
    """`review.load_review` and `load_done` in one go, with yaml's fast reader: a song that went
    through a few passes has hundreds of notes, and the slow one needs half a second."""
    path = store.path(ref, LEDGER)
    if not path.is_file():
        return Ledger("", [], [])
    try:
        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        text = path.read_text(encoding="utf-8")
        if any(isinstance(event, yaml.AliasEvent) for event in yaml.parse(text, Loader=loader)):
            raise ValueError("it refers to another part of itself")
        data = yaml.load(text, Loader=loader) or {}  # noqa: S506 -- a safe loader
        done = [{"bar": int(d["bar"]), "beat": float(d.get("beat", 1.0)),
                 "section": str(d.get("section", "")), "at": str(d.get("at", ""))}
                for d in data.get("done") or []]
        return Ledger(str(data.get("version", "")),
                      [Note.from_dict(item) for item in data.get("notes") or []],
                      sorted(done, key=lambda d: (d["bar"], d["beat"])))
    except (OSError, *UNREADABLE) as exc:
        raise Invalid("The review notes of this song cannot be read. Tell Paolo.") from exc


def save_ledger(store: Store, song: Song, ref: str, ledger: Ledger, *, author: str,
                note: str = "") -> None:
    """Both halves, as `review.write_ledger` makes them, but through the store. Hold the lock."""
    with tempfile.TemporaryDirectory(prefix="ledger-") as folder:
        aside = replace(song, directory=Path(folder))
        (aside.dir / "qa").mkdir()
        write_ledger(aside, ledger.notes, version=ledger.version, done=ledger.done)
        for path in (LEDGER, LEDGER_TEXT):
            data = aside.path(*path.split("/")).read_bytes().replace(b"\r\n", b"\n")
            store.write(ref, path, data, author=author, base_version=store.version(ref, path),
                        note=note)


def file_note(song: Song, ledger: Ledger, note: Note) -> None:
    """`review.add_note`, except that what somebody writes about a place that has a remark
    already is added to it. There it is dropped."""
    note.section = note.section or _section_at(song.sections, note.bar, note.beat)
    same = next((n for n in ledger.notes if observation_of(n) == observation_of(note)), None)
    if same is None:
        ledger.notes.append(note)
    else:
        if same.status == "dismissed":
            same.status = "open"
        if note.comment and note.comment not in same.comment:
            same.comment = f"{same.comment}\n{note.comment}".strip()
    ledger.notes, _merged = merge_notes(ledger.notes)


def tick(song: Song, ledger: Ledger, bar: int, beat: float, done: bool) -> None:
    """`review.set_section_done`: by position, the name is only for whoever reads the file."""
    ledger.done = [d for d in ledger.done if not (d["bar"] == bar and abs(d["beat"] - beat) < 1e-6)]
    if done:
        name = next((s.name for s in song.sections
                     if s.bar == bar and abs(s.beat - beat) < 1e-6),
                    "" if song.sections else "song")
        ledger.done.append({"bar": bar, "beat": beat, "section": name,
                            "at": date.today().isoformat()})


def after_restore(store: Store, ref: str, before: Song, after: Song, *, author: str,
                  part: Callable[[Song], DrumPerformance]) -> None:
    """An earlier `song.yaml` is back. A note that was in the part and is not any more says so: it
    goes when the grid made it, and is open again when somebody heard it."""
    ledger = read_ledger(store, ref)
    promoted = [n for n in ledger.notes if n.status == "promoted" and n.kind in
                ("missing-hit", "extra-hit", "swap-hit")]
    if not promoted or (before.drum_additions == after.drum_additions
                        and before.drum_removals == after.drum_removals):
        return
    then, now = _plays(before, part), _plays(after, part)
    undone = [n for n in promoted if _is_so(n, then) and not _is_so(n, now)]
    if not undone:
        return
    for note in undone:
        if note.comment.startswith("from the grid"):
            ledger.notes.remove(note)
        else:
            note.status = "open"
    save_ledger(store, after, ref, ledger, author=author, note="Drum corrections taken back")


def _plays(song: Song, part: Callable[[Song], DrumPerformance]) -> Callable[..., bool]:
    timeline = song.timeline()
    found: dict[str, list[float]] = {}
    for hit in part(song).hits:
        found.setdefault(hit.instrument, []).append(hit.time)

    def plays(note: Note, drum: str) -> bool:
        at = timeline.bar_beat_to_seconds(note.bar, note.beat)
        return any(abs(at - time) < SAME for time in found.get(drum, ()))
    return plays


def _is_so(note: Note, plays: Callable[..., bool]) -> bool:
    if note.kind == "missing-hit":
        return plays(note, note.instrument)
    return not plays(note, note.instrument) and (
        note.kind == "extra-hit" or plays(note, note.swap_to))


# ── the changes ──────────────────────────────────────────────────────────
def apply(song: Song, ledger: Ledger, edits: Iterable[Edit], *, keep_notes: bool,
          part: Callable[[Song], DrumPerformance]) -> None:
    """Change `song` (and `ledger`) so that the part `part(song)` has what the edits ask for."""
    edits = [_checked(song, edit) for edit in edits]
    notes = ledger.notes if keep_notes else []
    before = [*song.drum_additions, *song.drum_removals] if not keep_notes else []

    def change() -> None:
        for edit in edits:
            _one(song, notes, edit)
        _insist(song, edits, part)

    and_nothing_else(song, part, change)
    if keep_notes:
        ledger.notes, _merged = merge_notes(notes)
    else:  # hundreds of lines that all say where they came from say nothing
        song.drum_additions = [a if a in before else replace(a, note="")
                               for a in song.drum_additions]
        song.drum_removals = [r if r in before else replace(r, note="")
                              for r in song.drum_removals]


def and_nothing_else(song: Song, part: Callable[[Song], DrumPerformance],
                     change: Callable[[], None]) -> None:
    """Run `change`, and leave every other hit as loud as it was. A declared hit without a
    loudness plays at the median of its drum, so taking out one tom of Manlio made four toms 45
    bars away louder. Those get the loudness they had written down."""
    quiet = {(a.bar, a.beat, a.instrument) for a in song.drum_additions if not a.velocity}
    if not quiet:
        change()
        return
    timeline = song.timeline()

    def loudness() -> dict[tuple[int, float, str], int]:
        found: dict[str, list[tuple[float, int]]] = {}
        for hit in part(song).hits:
            found.setdefault(hit.instrument, []).append((hit.time, hit.velocity))
        out = {}
        for bar, beat, drum in quiet:
            at = timeline.bar_beat_to_seconds(bar, beat)
            near = [v for time, v in found.get(drum, ()) if abs(at - time) < SAME]
            if near:
                out[bar, beat, drum] = near[0]
        return out

    before = loudness()
    change()
    after = loudness()
    song.drum_additions = [
        replace(a, velocity=before[place])
        if (place := (a.bar, a.beat, a.instrument)) in before and not a.velocity
        and after.get(place, before[place]) != before[place] else a
        for a in song.drum_additions]


def _checked(song: Song, edit: Edit) -> Edit:
    timeline, last = song.timeline(), song.bars or 2000
    ruler = edit.bar + song.count_in_bars
    if not 1 <= edit.bar <= last:
        raise Invalid(f"Bar {ruler} is outside the song.")
    beats = timeline.time_signature_at(edit.bar)[0]
    if not 1 <= edit.beat < beats + 1:
        raise Invalid(f"Bar {ruler} has {beats} beats, so there is no beat {edit.beat:g}.")
    for name in (edit.instrument, *([edit.to] if edit.kind == "swap-hit" else [])):
        if name not in CANONICAL:
            raise Invalid(f"“{name}” is not a drum the site knows.")
    if edit.kind == "swap-hit" and edit.to == edit.instrument:
        raise Invalid("A hit cannot be changed into the drum it already is.")
    if edit.kind == "velocity" and not edit.velocity:
        raise Invalid("Say how loud the hit should be.")
    return replace(edit, beat=_known_beat(song, edit))


def _known_beat(song: Song, edit: Edit) -> float:
    """The grid shows three decimals; the line in `song.yaml` may have more. They have to be the
    same number, or a removal is written against a hit the song itself declares."""
    for line in (*song.drum_additions, *song.drum_removals):
        if line.bar == edit.bar and abs(line.beat - edit.beat) < NEAR:
            return line.beat
    return edit.beat


def _one(song: Song, notes: list[Note], edit: Edit) -> None:
    if edit.kind == "velocity":
        _set_velocity(song, edit)
        return
    if (back := _opposite(notes, edit)) is not None:
        demote_note(song, notes, note_key(back))
        notes.remove(back)
    elif not _changed_in_place(song, edit):
        note = _file(song, notes, edit)
        promote_notes(song, [note])
        if note.status == "open" and _is_written(song, edit):
            note.status = "promoted"  # song.yaml said so already, without a note about it
    else:
        _file(song, notes, edit).status = "promoted"
    wanted = {"missing-hit": edit.instrument, "swap-hit": edit.to}.get(edit.kind)
    if wanted and edit.velocity and _addition(song, edit, wanted):
        _set_velocity(song, replace(edit, instrument=wanted))


def _opposite(notes: list[Note], edit: Edit) -> Note | None:
    """The promoted note this change takes back, so that it leaves nothing behind."""
    for note in notes:
        if (note.status != "promoted" or note.bar != edit.bar or note.phase != "drums"
                or abs(note.beat - edit.beat) >= NEAR):
            continue
        if ((edit.kind, note.kind) in (("missing-hit", "extra-hit"), ("extra-hit", "missing-hit"))
                and note.instrument == edit.instrument):
            return note
        if (edit.kind == note.kind == "swap-hit" and note.swap_to == edit.instrument
                and note.instrument == edit.to):
            return note
    return None


def _changed_in_place(song: Song, edit: Edit) -> bool:
    """A hit whose loudness was set by hand is a removal and an addition at one place, a pair
    `promote_notes` takes for a job already done. Only its addition has to move or go."""
    line = _addition(song, edit, edit.instrument)
    if line is None or edit.kind == "missing-hit" or not any(
            _here(r, edit) and r.instrument == edit.instrument for r in song.drum_removals):
        return False
    rest = [a for a in song.drum_additions if a is not line]
    if edit.kind == "swap-hit" and _addition(song, edit, edit.to) is None:
        rest.append(replace(line, instrument=edit.to, velocity=edit.velocity))
    song.drum_additions = rest
    return True


def _file(song: Song, notes: list[Note], edit: Edit) -> Note:
    """`review.add_note` for a list in memory: one observation, one note. It comes back open even
    if it was promoted once, because on the grid it is visibly not so."""
    note = Note(bar=edit.bar, beat=edit.beat, kind=edit.kind, instrument=edit.instrument,
                swap_to=edit.to, velocity=edit.velocity,
                section=_section_at(song.sections, edit.bar, edit.beat),
                comment=edit.comment or
                f"from the grid at {edit.bar + song.count_in_bars}.{edit.beat:g}",
                created=date.today().isoformat())
    same = next((n for n in notes if observation_of(n) == observation_of(note)), None)
    if same is None:
        notes.append(note)
        return note
    same.status = "open"
    same.velocity = edit.velocity or same.velocity
    same.comment = same.comment or note.comment
    return same


def _set_velocity(song: Song, edit: Edit) -> None:
    line = _addition(song, edit, edit.instrument)
    if line is not None:
        song.drum_additions = [replace(a, velocity=edit.velocity) if a is line else a
                               for a in song.drum_additions]
        return
    # The one way to say it that `restore.apply_edits` knows: out, and in again at this loudness.
    song.drum_removals = [*song.drum_removals, Removal(
        bar=edit.bar, beat=edit.beat, instrument=edit.instrument, note="loudness set on the site")]
    song.drum_additions = [*song.drum_additions, Addition(
        bar=edit.bar, beat=edit.beat, instrument=edit.instrument, velocity=edit.velocity,
        note="loudness set on the site")]


def _here(line: Addition | Removal, edit: Edit) -> bool:
    return line.bar == edit.bar and abs(line.beat - edit.beat) < NEAR


def _addition(song: Song, edit: Edit, instrument: str) -> Addition | None:
    return next((a for a in song.drum_additions
                 if _here(a, edit) and a.instrument == instrument), None)


def _is_written(song: Song, edit: Edit) -> bool:
    if edit.kind == "extra-hit":
        return any(_here(r, edit) and r.instrument in ("", edit.instrument)
                   for r in song.drum_removals)
    return _addition(song, edit, edit.to or edit.instrument) is not None


def _insist(song: Song, edits: list[Edit],
            part: Callable[[Song], DrumPerformance]) -> None:
    """Look at the part that comes out. A hit can be both declared and found (`drums missing
    --propose` does that). Then taking back the declaration alone leaves it playing, and its
    loudness is the found one's."""
    final: dict[tuple[int, float, str], int] = {}  # -1: gone, 0: there, else how loud
    for edit in edits:  # the last word about each place counts
        out = edit.kind in ("extra-hit", "swap-hit")
        final[edit.bar, edit.beat, edit.instrument] = -1 if out else edit.velocity
        if edit.kind == "swap-hit":
            final[edit.bar, edit.beat, edit.to] = edit.velocity
    timeline = song.timeline()
    found: dict[str, list[tuple[float, int]]] = {}
    for hit in part(song).hits:
        found.setdefault(hit.instrument, []).append((hit.time, hit.velocity))
    removals = list(song.drum_removals)
    for (bar, beat, instrument), wanted in final.items():
        at = timeline.bar_beat_to_seconds(bar, beat)
        here = [velocity for time, velocity in found.get(instrument, ()) if abs(at - time) < SAME]
        place = Edit("extra-hit", bar, beat, instrument)
        if wanted < 0:
            if not here:
                continue
            song.drum_additions = [a for a in song.drum_additions
                                   if not (_here(a, place) and a.instrument == instrument)]
        elif here and wanted in (0, here[0]):
            continue
        else:  # it has to be there, and so loud: taking an old removal back may not be enough
            line = _addition(song, place, instrument)
            if line is None:
                song.drum_additions = [*song.drum_additions, Addition(
                    bar=bar, beat=beat, instrument=instrument, velocity=wanted,
                    note="loudness set on the site" if here else "put in on the site")]
            elif wanted:
                song.drum_additions = [replace(a, velocity=wanted) if a is line else a
                                       for a in song.drum_additions]
            if not here:
                continue
        if not _is_written(song, place):
            removals.append(Removal(bar=bar, beat=beat, instrument=instrument,
                                    note="taken out on the site" if wanted < 0 else
                                    "loudness set on the site"))
    song.drum_removals = removals
