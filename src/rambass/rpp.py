"""One Reaper project per song, written as a file and **updated in place**.

Pure text in, text out: no Reaper needed. The lines are the ones Reaper 6.82 wrote in the band's
own 2023 projects; nothing here is guessed from a manual. `docs/reaper.md` has the rules.

A project belongs to two parties. The app makes tracks, items, markers and the tempo; the person
adds plugins, levels, routing, recordings and tracks. :func:`merge` changes only the app's side,
and recognises it by id, because Reaper keeps the ids of a file it saves:

* every id the app hands out starts with :data:`OURS`. Anything else is a person's.
* a track's and an item's id (``TRACK {..}``, ``IGUID``) say *which one* it is.
* a take's and a marker's id (``GUID``) also hold a digest of what the app wanted there. While
  that is still what it wants, the item is left exactly as the person has it, trims and fades
  included. Only when the app wants something else are position, length and source written again.

So merging twice changes nothing, and saving in Reaper never sets off an update by itself.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from .manifest import Song
from .project import ProjectError
from .reaper import build_song_script, song_artifacts
from .songfiles import AUDIO, IMAGES, VIDEO

#: "RAMB", the first part of every id the app gives out.
OURS = "{52414D42-"
NOT_OURS = ("This Reaper project was not made by the app, so it is left as it is. Rename it, and "
            "the app makes its own.")
TEMPO_CHANGES = "This song changes tempo on the way, which the Reaper project cannot follow yet."


# ── what the app wants in the project ────────────────────────────────────
@dataclass(frozen=True)
class Track:
    key: str
    name: str
    volume_db: float = 0.0
    color: tuple[int, int, int] = (90, 90, 90)
    muted: bool = False


@dataclass(frozen=True)
class Item:
    track: str
    name: str
    position: float
    length: float
    #: ``WAVE``, ``MP3``, ``VIDEO``... or ``MIDI``.
    source: str
    file: str = ""
    midi: tuple[str, ...] = ()
    offset: float = 0.0
    #: Semitones, done by Reaper: the file keeps the pitch of the record.
    pitch: int = 0
    #: Which one it is, on a track that has more than one.
    role: str = ""


@dataclass(frozen=True)
class Marker:
    position: float
    name: str
    end: float | None = None


@dataclass
class Wanted:
    ref: str
    bpm: float
    signature: tuple[int, int]
    tracks: list[Track] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    #: Files that are there and could not be placed, for the person to read.
    skipped: list[str] = field(default_factory=list)


SOURCES = {".wav": "WAVE", ".aif": "WAVE", ".aiff": "WAVE", ".mp3": "MP3", ".flac": "FLAC",
           ".ogg": "VORBIS", **dict.fromkeys(VIDEO | IMAGES | {".m4a"}, "VIDEO")}
#: The track of the script route that the original recording goes on here.
ORIGINAL = "REF aligned"
#: Its drums, on a track of their own: two items one over the other look like one in Reaper,
#: so the drums could not be muted to hear the new ones with the band.
ORIGINAL_DRUMS = "REF aligned drums"
#: A name the app used to give a track; a project that still has it gets the new one.
OLD_NAMES = ("ORIGINAL (on the grid)",)
PART_COLOR = (120, 200, 160)


def wanted(song: Song, *, ref: str, place: Callable[[Path], str],
           length: Callable[[Path], float | None]) -> Wanted:
    """What the project of *song* should hold.

    *place* gives the path a file is known by in the project, *length* its seconds.
    Bars become seconds in `build_song_script`, through `Timeline`, as for the script route.
    """
    if song.tempo_changes:
        raise ProjectError(TEMPO_CHANGES)
    found = song_artifacts(song)
    own_drums = song.drums_origin not in ("backing-track", "a-cappella")
    script = build_song_script(
        song, sticks_wav=found.get("sticks"), click_wav=found.get("click"),
        backing_wav=found.get("backing"), gx100_midi=found.get("gx100"),
        drum_midi=song.best_drum_midi() if own_drums else None)
    out = Wanted(ref, song.bpm, song.time_signature)
    muted = {r[1] for r in script.records if r[0] == "MUTE"}
    start = song.timeline().count_in_seconds
    parts = _parts(song, found.get("backing"))
    for record in script.records:
        if record[0] == "TRACK":
            _kind, name, volume, _pan, color = record
            track = Track(name, name, float(volume), tuple(map(int, color.split(","))),
                          name in muted)
            if name == ORIGINAL:
                track = replace(track, name="ORIGINAL band (on the grid)")
            if name == "BACKING" and own_drums:
                # The finished stereo file already has these drums and these parts in it.
                track = replace(track, name="BOUNCE (finished mix)", muted=True)
            if name == "STICKS":
                # Plain sticks until the band has made its own (`Song.own_count_in_path`).
                track = replace(track, name="COUNT-IN")
            out.tracks.append(track)
            if name == ORIGINAL:
                out.tracks.append(replace(track, key=ORIGINAL_DRUMS,
                                          name="ORIGINAL drums (on the grid)"))
            if name == "BACKING":
                out.tracks += [Track(key, path.stem, color=PART_COLOR,
                                     muted=not (own_drums and key.startswith("render/")))
                               for key, path in parts]
        elif record[0] in ("ITEM", "MIDI") and record[1] != ORIGINAL:
            _add(out, record[1], Path(record[2]), float(record[3]), place, length)
        elif record[0] == "MARKER":
            out.markers.append(Marker(float(record[1]), record[2]))
        elif record[0] == "REGION":
            out.markers.append(Marker(float(record[1]), record[3], float(record[2])))
    for key, path in parts:
        _add(out, key, path, start, place, length)
    _original(out, song, start, place, length)
    out.tracks.append(Track("VIDEO", "VIDEO", color=(200, 160, 240)))
    if screen := found.get("screen"):
        whole = start + song.timeline().bar_beat_to_seconds(song.total_bars() + 1, 1.0)
        still = screen.suffix.lower() in IMAGES
        _add(out, "VIDEO", screen, 0.0, place, (lambda _path: whole) if still else length)
    return out


def _original(out: Wanted, song: Song, start: float, place: Callable[[Path], str],
              length: Callable[[Path], float | None]) -> None:
    """The record, stretched onto the grid, at the pitch of the gig: its band and its drums, a
    track each, so muting the drums leaves the band alone to hear the new drums with. Drums are
    never shifted (`hosted/pitch.py`)."""
    shift = song.pitch_shift() or 0
    for track, role, what, pitch in ((ORIGINAL, "no_drums", "band", shift),
                                     (ORIGINAL_DRUMS, "drums", "drums", 0)):
        path = song.path("practice", f"{role}-aligned.wav")
        if not path.is_file():
            continue
        before = len(out.items)
        _add(out, track, path, start, place, length)
        if len(out.items) > before:
            moved = f" ({pitch:+d} semitone{'' if abs(pitch) == 1 else 's'})" if pitch else ""
            out.items[-1] = replace(out.items[-1], name=f"Original {what}{moved}", pitch=pitch,
                                    role=role)


def _parts(song: Song, base: Path | None) -> list[tuple[str, Path]]:
    """Every other audio file somebody added: guitars, keys, an older mix. They start at bar 1."""
    known = {p.resolve() for p in (base, song.source_path(), song.own_count_in_path(),
                                   song.final_mix_path()) if p}
    out = []
    for folder in ("render", "source"):
        for path in sorted(song.path(folder).glob("*")):
            if (path.suffix.lower() in AUDIO and path.resolve() not in known
                    and path.name not in ("sticks.wav", "click.wav")):
                out.append((f"{folder}/{path.name}", path))
    return out


def _add(out: Wanted, track: str, path: Path, position: float, place: Callable[[Path], str],
         length: Callable[[Path], float | None]) -> None:
    if path.suffix.lower() in (".mid", ".midi"):
        lines, seconds = midi_source(path)
        out.items.append(Item(track, path.name, position, seconds, "MIDI", midi=lines))
        return
    source, seconds = SOURCES.get(path.suffix.lower()), length(path)
    # A recording that starts before the project does is cut at its head, not moved.
    offset = max(0.0, -position)
    if source is None or not seconds or seconds <= offset:
        out.skipped.append(path.name)
        return
    out.items.append(Item(track, path.name, max(0.0, position), seconds - offset, source,
                          file=place(path), offset=offset))


def midi_source(path: Path) -> tuple[tuple[str, ...], float]:
    """The body of a ``<SOURCE MIDI`` block, and how long it plays."""
    import mido

    midi = mido.MidiFile(path)
    lines, pending = [f"HASDATA 1 {midi.ticks_per_beat} QN"], 0
    for message in mido.merge_tracks(midi.tracks):
        pending += message.time
        if message.is_meta or message.type == "sysex":
            continue
        data = [f"{byte:02x}" for byte in message.bytes()] + ["00", "00"]
        lines.append(f"E {pending} {' '.join(data[:3])}")
        pending = 0
    lines.append(f"E {pending} b0 7b 00")  # all notes off: how Reaper marks the end
    return tuple(lines), midi.length


# ── the file as a tree ───────────────────────────────────────────────────
@dataclass
class Block:
    head: str
    body: list[str | Block] = field(default_factory=list)

    @property
    def tag(self) -> str:
        return self.head[1:].split(" ", 1)[0]

    def blocks(self, tag: str) -> list[Block]:
        return [x for x in self.body if isinstance(x, Block) and x.tag == tag]

    def get(self, word: str) -> str:
        return next((x[len(word) + 1:] for x in self.body
                     if isinstance(x, str) and x.startswith(word + " ")), "")

    def put(self, word: str, value: str) -> None:
        line = f"{word} {value}"
        for i, x in enumerate(self.body):
            if isinstance(x, str) and x.startswith(word + " "):
                self.body[i] = line
                return
        at = next((i for i, x in enumerate(self.body) if isinstance(x, Block)), len(self.body))
        self.body.insert(at, line)


def parse(text: str) -> Block:
    """Every line is kept, only the indentation is not: Reaper makes that from the nesting."""
    stack: list[Block] = []
    for number, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("<"):
            block = Block(line)
            if stack:
                stack[-1].body.append(block)
            elif number > 1:
                break
            stack.append(block)
        elif not stack:
            break
        elif line == ">":
            done = stack.pop()
            if not stack:
                if done.tag != "REAPER_PROJECT":
                    break
                return done
        else:
            stack[-1].body.append(line)
    raise ProjectError("This Reaper project is not complete, so it was left as it is.")


def render(block: Block, depth: int = 0) -> str:
    out: list[str] = []

    def walk(one: Block, deep: int) -> None:
        out.append("  " * deep + one.head)
        for x in one.body:
            if isinstance(x, Block):
                walk(x, deep + 1)
            else:
                out.append("  " * (deep + 1) + x)
        out.append("  " * deep + ">")

    walk(block, depth)
    return "\r\n".join(out) + "\r\n"


# ── writing the app's side into it ───────────────────────────────────────
def make_id(*what: object) -> str:
    digest = hashlib.sha1("\0".join(map(str, what)).encode()).hexdigest().upper()
    return f"{OURS}{digest[:4]}-{digest[4:8]}-{digest[8:12]}-{digest[12:24]}}}"


def merge(existing: str | None, want: Wanted) -> str:
    """*existing* with the app's side as *want* says; a new project when there is none."""
    root = parse(existing) if existing is not None else _new()
    if existing is not None and not any(OURS in t.head for t in root.blocks("TRACK")):
        raise ProjectError(NOT_OURS)
    before = render(root)
    _tempo(root, want)
    _markers(root, want)
    _tracks(root, want)
    after = render(root)
    return existing if existing is not None and after == before else after


def _new() -> Block:
    return Block('<REAPER_PROJECT 0.1 "6.82/win64" 0', [
        "RIPPLE 0", "PANLAW 1", "GRID 3199 8 1 8 1 0 0 0", "TIMEMODE 1 5 -1 30 0 0 -1",
        "CURSOR 0", 'RECORD_PATH "Media" ""', "TIMELOCKMODE 1", "TEMPOENVLOCKMODE 1",
        "TEMPO 120 4 4", "PLAYRATE 1 0 0.25 4", "MASTER_NCH 2 2",
        "MASTER_VOLUME 1 0 -1 -1 1"])


def _tempo(root: Block, want: Wanted) -> None:
    now = root.get("TEMPO").split()
    tempo = [_num(want.bpm), *map(str, want.signature)]
    if now[:3] == tempo or len(now) >= 3 and abs(float(now[0]) - want.bpm) < 1e-6 \
            and now[1:3] == tempo[1:]:
        return
    root.put("TEMPO", " ".join(tempo + now[3:]))
    for envelope in root.blocks("TEMPOENVEX"):  # points would win over the line above
        envelope.body = [x for x in envelope.body
                         if not (isinstance(x, str) and x.startswith("PT "))]


def _markers(root: Block, want: Wanted) -> None:
    wanted_ids = {make_id(want.ref, "marker", i, m): m for i, m in enumerate(want.markers)}
    kept: list[str | Block] = []
    there: set[str] = set()
    used: set[int] = set()
    dropped: str | None = None  # the number of a region just dropped: its end goes too
    at = None
    for x in root.body:
        if isinstance(x, str) and x.startswith("MARKER "):
            at = len(kept) if at is None else at
            number = x.split()[1]
            guid = next((w for w in x.split() if w.startswith(OURS)), None)
            if dropped == number and guid is None:
                dropped = None
                continue
            dropped = None
            if guid is not None and (guid not in wanted_ids or guid in there):
                dropped = number
                continue
            if guid is not None:
                there.add(guid)
            used.add(int(number))
        kept.append(x)
    if at is None:
        at = next((i for i, x in enumerate(kept) if isinstance(x, Block)
                   and x.tag in ("PROJBAY", "TRACK")), len(kept))
    new: list[str | Block] = []
    number = 0
    for guid, marker in wanted_ids.items():
        if guid in there:
            continue
        number += 1
        while number in used:
            number += 1
        region = int(marker.end is not None)
        new.append(f"MARKER {number} {_num(marker.position)} {quote(marker.name)} {region} 0 1 R "
                   f"{guid}")
        if region:
            new.append(f'MARKER {number} {_num(marker.end or 0)} "" 1')
    root.body = kept[:at] + new + kept[at:]


def _tracks(root: Block, want: Wanted) -> None:
    by_id = {_guid(t): t for t in root.blocks("TRACK")}
    ids = {make_id(want.ref, "track", t.key): t for t in want.tracks}
    after: Block | None = None
    for guid, spec in ids.items():
        track = by_id.get(guid)
        if track is None:
            track = _new_track(guid, spec)
            tracks = root.blocks("TRACK")
            if after is not None:
                at = _where(root, after) + 1
            else:
                at = _where(root, tracks[0]) if tracks else len(root.body)
            root.body.insert(at, track)
        elif track.get("NAME") in map(quote, OLD_NAMES):
            track.put("NAME", quote(spec.name))
        after = track
        _items(track, spec, want)
    for guid, track in by_id.items():  # a part that was taken away
        if guid.startswith(OURS) and guid not in ids:
            _items(track, None, want)
            if not track.blocks("ITEM") and not track.blocks("FXCHAIN"):
                del root.body[_where(root, track)]


def _where(root: Block, block: Block) -> int:
    return next(i for i, x in enumerate(root.body) if x is block)


def _guid(block: Block) -> str:
    return block.head.partition(" ")[2].strip()


def _new_track(guid: str, spec: Track) -> Block:
    r, g, b = spec.color
    return Block(f"<TRACK {guid}", [
        f"NAME {quote(spec.name)}", f"PEAKCOL {0x1000000 | b << 16 | g << 8 | r}", "BEAT -1",
        "AUTOMODE 0", f"VOLPAN {_num(10 ** (spec.volume_db / 20))} 0 -1 -1 1",
        f"MUTESOLO {int(spec.muted)} 0 0", "IPHASE 0", "PLAYOFFS 0 1", "ISBUS 0 0",
        "BUSCOMP 0 0 0 0 0", "SHOWINMIX 1 0.6667 0.5 1 0.5 0 0 0", "SEL 0",
        "REC 0 0 1 0 0 0 0 0", "VU 2", "TRACKHEIGHT 0 0 0 0 0 0", "INQ 0 0 0 0.5 100 0 0 100",
        "NCHAN 2", "FX 1", f"TRACKID {guid}", "PERF 0", "MIDIOUT -1", "MAINSEND 1 0"])


def _items(track: Block, spec: Track | None, want: Wanted) -> None:
    wanted_items = {make_id(want.ref, "item", item.track, item.role): item
                    for item in want.items if spec and item.track == spec.key}
    body: list[str | Block] = []
    for x in track.body:
        if isinstance(x, Block) and x.tag == "ITEM" and x.get("IGUID").startswith(OURS):
            item = wanted_items.pop(x.get("IGUID"), None)
            if item is None:
                continue
            _refresh(x, item, want)
        body.append(x)
    for guid, item in wanted_items.items():
        block = Block("<ITEM", [
            "POSITION 0", "SNAPOFFS 0", "LENGTH 0", "LOOP 0", "ALLTAKES 0",
            "FADEIN 1 0 0 1 0 0 0", "FADEOUT 1 0 0 1 0 0 0", "MUTE 0 0", "SEL 0",
            f"IGUID {guid}", 'NAME ""', "VOLPAN 1 0 1 -1", "SOFFS 0",
            "PLAYRATE 1 1 0 -1 0 0.0025", "CHANMODE 0", "GUID {}"])
        _refresh(block, item, want)
        body.append(block)
    track.body = body


def _refresh(block: Block, item: Item, want: Wanted) -> None:
    # The digest leaves the drawing of the ids out and everything the app decides in.
    guid = make_id(want.ref, "take", item)
    if block.get("GUID") == guid:
        return
    block.put("POSITION", _num(item.position))
    block.put("LENGTH", _num(item.length))
    block.put("NAME", quote(item.name))
    block.put("SOFFS", _num(item.offset))
    rate = block.get("PLAYRATE").split()
    rate[2] = str(item.pitch)
    block.put("PLAYRATE", " ".join(rate))
    block.put("GUID", guid)
    source = Block(f"<SOURCE {item.source}",
                   list(item.midi) if item.midi else [f"FILE {quote(item.file)}"])
    block.body = [x for x in block.body if not (isinstance(x, Block) and x.tag == "SOURCE")]
    block.body.append(source)


def _num(value: float) -> str:
    return f"{value:.12f}".rstrip("0").rstrip(".") or "0"


def quote(text: str) -> str:
    """Reaper's own way: the first kind of quote that is not in the text."""
    text = " ".join(text.split())
    for mark in '"\'`':
        if mark not in text:
            return f"{mark}{text}{mark}"
    return "`" + text.replace("`", "'") + "`"
