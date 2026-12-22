"""The show as a whole: what still stops the gig, and everything of it in one zip for Reaper.

The zip holds the build script `rambass reaper setlist` would write, with paths inside the zip, so
it works wherever somebody unpacks it. A `.RPP` is never written (docs/reaper.md): Reaper builds
its own project from the script.
"""

from __future__ import annotations

import html
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from ..audio import AudioError, duration_seconds
from ..gx100 import load_program_map, resolve_patch_changes
from ..manifest import Song
from ..pieces import _audio
from ..project import ProjectError
from ..reaper import ShowSlot, build_setlist_script, plan_show
from ..setlist import Setlist
from .page import SETLIST, People, _pieces, ref_of
from .store import Store
from .zipstream import Entry, ZipStream

log = logging.getLogger("live.show")

GAP_S = 4.0
#: Without these a song cannot be played. The rest only waits for somebody's yes.
NEEDED = ("backing", "count_in", "video", "pedal")
FOLDER = "Ramba show"
SCRIPT = "rambass_build_song.lua"
READ_ME = "READ ME FIRST.txt"


# ── which show ───────────────────────────────────────────────────────────
def setlists(store: Store) -> list[Setlist]:
    """The gig first, then the others by name, those already played last."""
    found = []
    for path in sorted(store.project.setlists_dir.glob("*.yaml")):
        try:
            found.append(Setlist.load(path))
        except (ProjectError, ValueError, AttributeError, TypeError):
            log.warning("setlist %s cannot be read", path.name)
    return sorted(found, key=lambda s: (s.path.name != SETLIST, s.historical, s.name))


@dataclass
class Show:
    setlist: Setlist
    songs: list[Song]
    #: On the list and not on the site.
    unknown: list[str]
    #: On the list and cut from the show.
    cut: list[Song]
    slots: list[ShowSlot]


def the_show(store: Store, chosen: str | None) -> tuple[Show, list[Setlist]] | None:
    """None when there is no such setlist (or none at all)."""
    lists = setlists(store)
    setlist = next((s for s in lists if chosen in (None, s.path.stem)), None)
    if setlist is None:
        return None
    there = {ref_of(song): song for song in store.songs()}
    refs = list(dict.fromkeys(setlist.songs))
    songs = [there[r] for r in refs if r in there and not there[r].excluded]
    return Show(setlist, songs, [r for r in refs if r not in there],
                [there[r] for r in refs if r in there and there[r].excluded],
                plan_show(songs, gap_seconds=GAP_S, measure=length_of)), lists


_lengths: dict[tuple[str, int, int], float | None] = {}


def length_of(path: Path) -> float | None:
    """Seconds of a rendered file: out of the header for a WAV, else asked of ffprobe once."""
    try:
        stat = path.stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        if key not in _lengths:
            seconds = _audio(path)[1]
            if seconds is None and path.suffix.lower() != ".wav":
                seconds = duration_seconds(path)
            if len(_lengths) > 500:
                _lengths.clear()
            _lengths[key] = seconds
        return _lengths[key]
    except (AudioError, OSError, ValueError):
        return None


# ── what stops it ────────────────────────────────────────────────────────
def show_page(store: Store, people: People, chosen: str | None) -> dict | None:
    found = the_show(store, chosen)
    if found is None:
        return None
    show, lists = found
    songs = [_song(slot, people) for slot in show.slots]
    files = [path for slot in show.slots for path in _files(slot, click=True).values()]
    return {
        "setlists": [{"id": s.path.stem, "name": s.name, "date": s.date, "venue": s.venue,
                      "played": s.historical} for s in lists],
        "chosen": show.setlist.path.stem, "title": show.setlist.name, "gap_seconds": GAP_S,
        "songs": songs,
        "seconds": round(_total(songs), 1),
        "unknown": show.unknown, "cut": [song.title for song in show.cut],
        "export": {"files": len(files), "bytes": sum(_size(p) for p in files)},
    }


def _song(slot: ShowSlot, people: People) -> dict:
    song, stops, waits = slot.song, [], []
    problem = None
    try:
        for piece in _pieces(song, people):
            line = {"piece": piece.key, "title": piece.title, "summary": piece.summary,
                    "next_action": piece.next_action}
            if piece.key in NEEDED and piece.state in ("missing", "in_progress"):
                stops.append(line)
            elif piece.state != "approved":
                waits.append(line)
    except Exception:  # noqa: BLE001 -- one odd song must not hide the others
        log.exception("%s cannot be shown", ref_of(song))
        problem = "The site cannot read this song. Tell Paolo."
    return {"ref": ref_of(song), "title": song.title, "position": slot.index, "bpm": song.bpm,
            # Nobody has counted the bars and there is nothing to measure: say so, not eight bars.
            "seconds": (round(slot.length, 1) if slot.measured or song.length_known else None),
            "measured": slot.measured,
            "stops": stops, "waits": waits, "problem": problem}


def _total(songs: list[dict]) -> float:
    return sum(s["seconds"] or 0 for s in songs)


def _length(songs: list[dict]) -> str:
    unknown = sum(s["seconds"] is None for s in songs)
    text = f"{len(songs)} songs, {'at least' if unknown else 'about'} " \
           f"{round(_total(songs) / 60)} minutes of music"
    return text + (f", with {unknown} not measured yet." if unknown else ".")


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


# ── the zip ──────────────────────────────────────────────────────────────
#: Role of a file in the show, and what it is called in the zip.
NAMES = {"backing": "backing", "sticks": "count-in", "click": "click", "gx100": "pedal",
         "screen": "screen"}


def _files(slot: ShowSlot, *, click: bool) -> dict[str, Path]:
    """`{path in the zip: file}` for one song."""
    folder = f"media/{slot.index:02d}-{slot.song.slug}"
    return {f"{folder}/{name}{slot.found[role].suffix.lower()}": slot.found[role]
            for role, name in NAMES.items()
            if role in slot.found and (click or role != "click")}


def export(store: Store, people: People, chosen: str | None, scripts: Path,
           click: bool = True) -> tuple[ZipStream, str] | None:
    """The zip and what to call it. Every file is opened now, so somebody replacing one while it
    is on its way changes nothing about this zip."""
    found = the_show(store, chosen)
    if found is None:
        return None
    show, _lists = found
    songs = [_song(slot, people) for slot in show.slots]
    entries: list[Entry] = []
    moved: dict[str, str] = {}
    try:
        for slot in show.slots:
            for name, path in _files(slot, click=click).items():
                try:
                    handle = path.open("rb")
                except OSError:  # removed this very moment: the list will say it is missing
                    continue
                stat = os.fstat(handle.fileno())
                entries.append(Entry(f"{FOLDER}/{name}", handle, stat.st_size, stat.st_mtime))
                moved[str(path.resolve())] = name
        texts = {
            READ_ME: _read_me(show, songs, click).replace("\n", "\r\n"),
            "Running order.html": _running_order(show, songs),
            "Pedal sheet.html": _pedal_sheet(store, show),
            "show.rbs": _script(show.songs, moved),
            SCRIPT: (scripts / SCRIPT).read_text(encoding="utf-8"),
        }
        first = [Entry.of(f"{FOLDER}/{name}", text.encode("utf-8")) for name, text in texts.items()]
        return ZipStream(first + entries), f"{show.setlist.path.stem}-show.zip"
    except BaseException:
        for entry in entries:
            entry.file.close()
        raise


def _script(songs: list[Song], moved: dict[str, str]) -> str:
    script = build_setlist_script(songs, gap_seconds=GAP_S, measure=length_of)
    records = []
    for record in script.records:
        if record[0] in ("ITEM", "MIDI"):
            if record[2] not in moved:  # left out on purpose
                continue
            record = (*record[:2], moved[record[2]], *record[3:])
        records.append(record)
    script.records = records
    return script.render("made by the band site; files are looked for beside this one")


def _clock(seconds: float | None) -> str:
    if seconds is None:
        return ""
    whole = round(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def _missing(show: Show, songs: list[dict]) -> list[str]:
    out = [f"{s['position']:02d} {s['title']}: {line['title']}. {line['summary']}"
           for s in songs for line in s["stops"]]
    out += [f"{s['position']:02d} {s['title']}: {s['problem']}" for s in songs if s["problem"]]
    out += [f"{ref}: on the list, but the site does not have this song." for ref in show.unknown]
    return out


def _read_me(show: Show, songs: list[dict], click: bool) -> str:
    missing = _missing(show, songs)
    waiting = [f"{s['position']:02d} {s['title']}: " + ", ".join(w["title"] for w in s["waits"])
               for s in songs if s["waits"]]
    guessed = [s["title"] for s in songs if not s["measured"]]
    parts = [
        show.setlist.name.upper(),
        _length(songs),
        "WHAT IS MISSING\n" + ("\n".join(f"  - {line}" for line in missing) if missing else
                               "  Nothing. Every song has all its files."),
    ]
    if waiting:
        parts.append("NOBODY HAS SAID YES TO THESE YET\n"
                     + "\n".join(f"  - {line}" for line in waiting))
    if guessed:
        parts.append("These have no backing track to measure, so their place in Reaper is only as "
                     "long as\nthe bars filled in on the site, or a few bars:\n  "
                     + ", ".join(guessed))
    if show.cut:
        parts.append("On the list but cut from the show, so left out:\n  "
                     + ", ".join(song.title for song in show.cut))
    parts += [
        "HOW TO OPEN THE SHOW IN REAPER (Windows or Mac)\n"
        "  1. Unpack this zip first. Do not open the files from inside it.\n"
        "     Keep everything in this folder together: Reaper plays the files from here.\n"
        "  2. Open Reaper. File > New project.\n"
        "  3. Save the empty project into this folder: File > Save project as.\n"
        "  4. Actions > Show action list > New action > Load ReaScript.\n"
        f"     Choose {SCRIPT} in this folder, then press Run.\n"
        "  5. Reaper builds the whole show: one region per song. A window lists anything it\n"
        "     could not find.\n"
        "  6. Save the project again.",
        "BEFORE THE GIG\n"
        "  - Track GX-100 MIDI: choose the output the pedal is plugged into.\n"
        "  - Track VIDEO: open View > Video and put it full screen on the projector.\n"
        "  - Track STICKS is the count-in the band hears.\n"
        + ("  - Track CLICK is muted. It is for the drummer's ears or a rehearsal, never for the\n"
           "    loudspeakers.\n" if click else "")
        + "  - Play the start of every region once.",
        "The site is the place to change something. Then download the show again: running the\n"
        "script again in the same project keeps your volumes and outputs.",
    ]
    return "\n\n".join(parts) + "\n"


STYLE = """body{font:16px/1.45 Arial,sans-serif;margin:2rem;color:#000;background:#fff}
h1{font-size:1.75rem;margin:0 0 .25rem}h2{font-size:1.25rem;margin:1.5rem 0 .25rem}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.3rem .75rem .3rem 0;
border-bottom:1px solid #999;vertical-align:top}td.n{text-align:right;width:2.5rem}
.big td{font-size:1.5rem;font-weight:bold}.big td.s{font-size:1rem;font-weight:normal}
section{break-inside:avoid}@media print{body{margin:0}}"""


def _sheet(title: str, *body: str) -> str:
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width\"><title>{_h(title)}</title>"
            f"<style>{STYLE}</style></head><body>\n" + "\n".join(body) + "\n</body></html>\n")


def _h(value: object) -> str:
    return html.escape(str(value))


def _running_order(show: Show, songs: list[dict]) -> str:
    rows = "\n".join(
        f"<tr><td class=\"n\">{s['position']}</td><td>{_h(s['title'])}</td>"
        f"<td class=\"s\">{s['bpm']:g} BPM</td><td class=\"s\">{_clock(s['seconds'])}</td>"
        f"<td class=\"s\">{'' if not s['stops'] else 'Not complete'}</td></tr>" for s in songs)
    where = ", ".join(filter(None, (show.setlist.venue, show.setlist.date)))
    return _sheet(show.setlist.name, f"<h1>{_h(show.setlist.name)}</h1>",
                  f"<p>{_h(where)}</p>" if where else "",
                  f"<p>{_h(_length(songs))}</p>",
                  f"<table class=\"big\"><tbody>\n{rows}\n</tbody></table>")


def _pedal_sheet(store: Store, show: Show) -> str:
    try:
        programs = load_program_map(store.project)
    except (ProjectError, ValueError, KeyError, TypeError):
        programs = None
    out = ["<h1>Pedal sounds</h1>",
           "<p>Bars count the way Reaper shows them, with the count-in. The show sends these "
           "changes by itself; this sheet is for checking the pedal.</p>"]
    for slot in show.slots:
        song = slot.song
        out.append(f"<section><h2>{slot.index}. {_h(song.title)}</h2>")
        if not song.patch_changes:
            out.append("<p>One sound for the whole song.</p></section>" if song.gx100_not_needed
                       or song.drums_origin == "a-cappella" else
                       "<p>No pedal changes listed yet.</p></section>")
            continue
        sent = {}
        if programs:
            try:
                sent = {e.bar: f"bank {e.bank}, program {e.program + 1}"
                        for e in resolve_patch_changes(song, programs)}
            except (ProjectError, ValueError, KeyError, TypeError):
                pass
        rows = "".join(
            f"<tr><td class=\"n\">{c.bar + song.count_in_bars}</td><td><b>{_h(c.memory)}</b></td>"
            f"<td>{_h(c.name)}</td><td>{_h(sent.get(c.bar, ''))}</td></tr>"
            for c in sorted(song.patch_changes, key=lambda c: c.bar))
        out.append("<table><thead><tr><th>Bar</th><th>Memory</th><th>Sound</th><th>MIDI</th></tr>"
                   f"</thead><tbody>{rows}</tbody></table></section>")
    return _sheet("Pedal sounds", *out)
