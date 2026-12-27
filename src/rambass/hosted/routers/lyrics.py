"""The lyrics editor: the words, the timed lines, and files made in another program.

Times here are what `lyrics.srt` holds: seconds on the show clock, count-in included
(docs/hosted.md, "Clocks"). A draft is on the recording's clock and says so; the browser moves it,
because only there does somebody say where bar 1 is. `rambass.lyrics` reads, writes and checks.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, FiniteFloat

from ... import lyrics as cues_of
from ...lyrics import HEARD_NAME, PROMPTER_NAME, LyricLine, LyricsError, load_heard
from ...manifest import Song
from ...pieces import _audio, _cues, inside, untimed_words
from ...reaper import project_length_seconds
from ...songfiles import path_problem, suffix
from ...video import CARD_STYLE, DEFAULT_STYLE, _ass_text, image_segments, parse_lyrics
from ..deps import CurrentUser, StoreDep, require_same_origin
from ..errors import ApiError
from ..lyrics_jobs import TIMED, as_file, chosen, recording_clock, starts_of
from ..page import ref_of
from ..store import Store
from .songs import SongDep

router = APIRouter(prefix="/songs/{album}/{folder}", tags=["lyrics"],
                   dependencies=[Depends(require_same_origin)])

LYRICS, WORDS, DRAFTS = "lyrics.srt", "lyrics.txt", "lyrics.draft."
MAX_CUES = 2000
MAX_TEXT = 1000
MAX_SECONDS = 3600
#: Stays with a saved version in its history, so the next person hears the recording in the
#: same place. Written and read only here.
TIMED_RE = re.compile(r"Timed on (?P<path>.+?)(?:, bar 1 at (?P<bar1>-?[\d.]+) s)?"
                      r", count-in (?P<count_in>[\d.]+) s")


# ── reading ──────────────────────────────────────────────────────────────
@router.get("/lyrics")
def get_lyrics(song: SongDep, store: StoreDep, _user: CurrentUser) -> dict:
    ref = ref_of(song)
    current = inside(song, song.lyrics_path())
    version = store.version(ref, LYRICS)
    cues, broken = _cues(song, current) if current and current.name == LYRICS else ([], "")
    count_in = song.timeline().count_in_seconds
    timed_on = _timed_on(store, ref, version)
    words = _words(store, ref)
    return {
        "version": version, "broken": broken, "cues": _shape(cues),
        "waiting": untimed_words(cues, words["text"]), "words": words,
        "problems": _problems(cues, song), "sources": _sources(song, store, ref),
        "count_in": round(count_in, 3), "timed_on": timed_on,
        "recording": _recording(song, count_in, timed_on),
        "screen": _screen(song), "images": _images(song, store, ref, cues),
        "heard": _heard(song),
    }


def _heard(song: Song) -> list[list]:
    """Every word with the times it is sung, `[start, end, word]` in seconds of the recording."""
    found = load_heard(path) if (path := inside(song, song.path(HEARD_NAME))) else None
    return [[w.start, w.end, w.text] for w in found.words] if found else []


def _shape(cues: list[LyricLine]) -> list[dict]:
    return [{"start": round(c.start, 3), "end": round(c.end, 3), "text": c.text} for c in cues]


def _sources(song: Song, store: Store, ref: str) -> list[dict]:
    """What else the lines could start from: the draft, a bar-based file, another format."""
    out = []
    for path in sorted(song.dir.glob("lyrics.*")):
        name = path.name
        if (name in (LYRICS, WORDS, PROMPTER_NAME) or path_problem(ref, name)
                or not inside(song, path)):
            continue
        cues, broken = _cues(song, path)
        if not cues and not broken:
            continue
        shaped = _shape(cues)
        if suffix(name) == ".md" and shaped:
            timeline = song.timeline()
            for cue in shaped:
                bar, beat = timeline.seconds_to_bar_beat(
                    cue["start"] - timeline.count_in_seconds + 1e-4)
                cue.update(bar=bar, beat=round(beat, 2))
        out.append({"path": name, "version": store.version(ref, name), "broken": broken,
                    "clock": "recording" if name.startswith(DRAFTS) else "show", "cues": shaped})
    return out


def _timed_on(store: Store, ref: str, version: str | None) -> dict | None:
    if version is None:
        return None
    for row in store.history(ref, LYRICS, limit=200):
        if row.sha256 == version and (found := _read_note(row.note or "")):
            return found
    return None


def _read_note(note: str) -> dict | None:
    if not (found := TIMED_RE.search(note)):
        return None
    bar1 = found["bar1"]
    return {"path": found["path"], "bar1": None if bar1 is None else float(bar1),
            "count_in": float(found["count_in"])}


def _recording(song: Song, count_in: float, timed_on: dict | None) -> dict:
    """Pairs of (second in the recording, second in the show). One pair is a plain shift."""
    if pairs := recording_clock(song, count_in):
        return {"pairs": pairs, "how": "measured"}
    if timed_on and timed_on["bar1"] is not None:
        return {"pairs": [[timed_on["bar1"], round(count_in, 3)]], "how": "saved"}
    return {"pairs": [[0.0, round(count_in, 3)]], "how": "guess"}


def _screen(song: Song) -> dict:
    """What the video is drawn with, so the preview cannot drift away from it."""
    keys = ("width", "height", "font", "font_size", "outline_width", "shadow", "margin")
    return {**{k: DEFAULT_STYLE[k] for k in keys}, "title": _ass_text(song.title),
            "card_font_size": CARD_STYLE["font_size"]}


def _images(song: Song, store: Store, ref: str, cues: list[LyricLine]) -> list[dict]:
    path = inside(song, song.path("lyrics.md"))
    if path is None:
        return []
    try:
        marks = [c for c in parse_lyrics(path.read_text(encoding="utf-8-sig")) if c.image]
        end = max(project_length_seconds(song), cues[-1].end + 2 if cues else 0)
        found = image_segments(marks, song.timeline(), end)
    except (OSError, ValueError):
        return []
    out = []
    for name, start, stop in found:
        name = name.replace("\\", "/")
        if path_problem(ref, name) is None and (sha := store.version(ref, name)):
            out.append({"path": name, "sha256": sha, "start": round(start, 3),
                        "end": round(stop, 3)})
    return out


# ── checking ─────────────────────────────────────────────────────────────
def _problems(cues: list[LyricLine], song: Song) -> list[dict]:
    """`rambass.lyrics.problems`, each with the line it is about and in words for that line."""
    if not cues:
        return []
    return [{"cue": _line_of(text, len(cues)), "text": _plain(text)}
            for text in cues_of.problems(cues, duration=_duration(song))]


def _duration(song: Song) -> float | None:
    base = inside(song, song.backing_track_path())
    seconds = _audio(base)[1] if base else None
    if seconds is not None:
        return seconds + song.timeline().count_in_seconds
    return project_length_seconds(song) if song.length_known else None


def _line_of(text: str, count: int) -> int:
    found = re.match(r"cues? (\d+)", text)
    return int(found[1]) - 1 if found else count - 1


def _plain(text: str) -> str:
    text = re.sub(r"^cues \d+ and \d+ overlap.*", "it overlaps the next line", text)
    text = re.sub(r"^cue \d+ at [\d.]+s (is )?", "", text)
    text = re.sub(r"^last cue ends", "it ends", text).replace("the cue", "the line")
    return f"{text[0].upper()}{text[1:]}."


class Cue(BaseModel):
    start: FiniteFloat = Field(ge=0, le=MAX_SECONDS)
    end: FiniteFloat = Field(ge=0, le=MAX_SECONDS)
    text: str = Field(max_length=MAX_TEXT)


class Check(BaseModel):
    cues: list[Cue] = Field(max_length=MAX_CUES)


@router.post("/lyrics/check")
def check_lyrics(body: Check, song: SongDep, _user: CurrentUser) -> dict:
    try:
        lines = [LyricLine(c.start, c.end, c.text) for c in body.cues]
    except LyricsError as exc:
        raise ApiError(422, "invalid", "A line ends before it starts.") from exc
    return {"problems": _problems(lines, song)}


# ── saving ───────────────────────────────────────────────────────────────
class TimedOn(BaseModel):
    path: str = Field(max_length=240)
    bar1: FiniteFloat | None = Field(default=None, ge=-MAX_SECONDS, le=MAX_SECONDS)
    #: The count-in it was timed with, when that has changed since and nobody has settled it.
    count_in: FiniteFloat | None = Field(default=None, ge=0, le=MAX_SECONDS)


class Save(Check):
    base_version: str | None
    timed_on: TimedOn | None = None


@router.put("/lyrics")
def put_lyrics(body: Save, song: SongDep, store: StoreDep, user: CurrentUser) -> dict:
    ref = ref_of(song)
    cues = _clean(body.cues)
    note = "Lyrics"
    if on := body.timed_on:
        if path_problem(ref, on.path):
            raise ApiError(422, "invalid", "That is not a recording of this song.")
        count_in = song.timeline().count_in_seconds if on.count_in is None else on.count_in
        note = TIMED.format(path=on.path, count_in=count_in,
                            bar1="" if on.bar1 is None else f", bar 1 at {on.bar1:.3f} s")
    data = cues_of.format_srt(cues).encode("utf-8")
    with store.lock(ref):
        before = store.version(ref, LYRICS)
        row = store.write(ref, LYRICS, data, author=user.name, base_version=body.base_version,
                          note=note)
        # The same lines, and somebody settled what they were timed on: that is all there is to say.
        if on and before == row.sha256 and _timed_on(store, ref, before) != _read_note(note):
            store.remark(ref, LYRICS, note, author=user.name, base_version=before)
    return {"version": row.sha256, "cues": _shape(cues), "problems": _problems(cues, song)}


def _clean(cues: list[Cue]) -> list[LyricLine]:
    out = []
    for number, cue in enumerate(cues, start=1):
        text = _tidy(cue.text)
        if not text:
            raise ApiError(422, "invalid", f"Line {number} has no words. Write some or remove it.")
        if cue.end <= cue.start:
            raise ApiError(422, "invalid", f"Line {number} ends before it starts.")
        out.append(LyricLine(round(cue.start, 3), round(cue.end, 3), text))
    if not out:
        raise ApiError(422, "invalid", "There are no timed lines to save yet.")
    return sorted(out, key=lambda c: (c.start, c.end))


def _tidy(text: str) -> str:
    """An empty line ends a cue in SRT, and `{ }` and a backslash are orders to the renderer."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x09\x0b-\x1f\x7f\u2028\u2029\ufeff]", " ", text)
    text = text.replace("{", "(").replace("}", ")").replace("\\", "/")
    return "\n".join(line.strip() for line in text.split("\n") if line.strip())


# ── a file from another program ──────────────────────────────────────────
class Import(BaseModel):
    name: str = Field(max_length=240)
    text: str


#: Italics and positions other programs write. A mark ends before the next one begins, or a file
#: of nothing but beginnings would be read once for each of them.
MARKUP = re.compile(r"</?(?:[a-z]|font|ruby|rt)(?:[ .][^<>]*)?>|\{\\[^{}]*\}", re.IGNORECASE)


@router.post("/lyrics/import")
def import_lyrics(body: Import, _song: SongDep, _user: CurrentUser) -> dict:
    """Read a file and give its lines back. Nothing is saved."""
    kind = suffix(body.name)
    text = body.text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    try:
        if kind == ".lrc":
            found = cues_of.parse_lrc(text)
        elif kind in (".srt", ".vtt"):
            found = cues_of.parse_srt(_timed_blocks(text))
        else:
            raise ApiError(422, "invalid", "Choose a .srt, .vtt or .lrc file.")
    except LyricsError as exc:
        raise ApiError(422, "invalid", "This file cannot be read: one of its lines has a time "
                       "that makes no sense.") from exc
    cues = [LyricLine(c.start, c.end, tidy) for c in found
            if (tidy := _tidy(MARKUP.sub("", c.text)))]
    if not cues:
        raise ApiError(422, "invalid", "There are no timed lines in this file.")
    if len(cues) > MAX_CUES:
        raise ApiError(422, "invalid", f"This file has more than {MAX_CUES} lines.")
    if any(len(cue.text) > MAX_TEXT for cue in cues):
        raise ApiError(422, "invalid", "This file cannot be read: one of its lines is too long.")
    return {"cues": _shape(cues)}


def _timed_blocks(text: str) -> str:
    """Only the blocks with a time, each time with its hours: WebVTT may leave them out, and has
    headers, remarks and names for its cues."""
    out = []
    for block in re.split(r"\n[ \t]*\n", text):
        lines = block.strip("\n").split("\n")
        at = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if at is not None:
            lines[at] = re.sub(r"(?<![\d:])(\d{1,2}:\d{2}[.,]\d)", r"00:\1", lines[at])
            out.append("\n".join(lines[at:]))
    return "\n\n".join(out)


# ── the words before they are timed ──────────────────────────────────────
def _words(store: Store, ref: str) -> dict:
    version = store.version(ref, WORDS)
    if version is None:
        return {"version": None, "text": ""}
    handle, version, _stat = store.open(ref, WORDS)
    with handle:
        return {"version": version, "text": handle.read(MAX_WORDS * 4).decode("utf-8-sig",
                                                                              "replace")}


MAX_WORDS = 60_000


class Words(BaseModel):
    base_version: str | None
    text: str = Field(max_length=MAX_WORDS)


@router.get("/words")
def get_words(song: SongDep, store: StoreDep, _user: CurrentUser) -> dict:
    return _words(store, ref_of(song))


@router.put("/words")
def put_words(body: Words, song: SongDep, store: StoreDep, user: CurrentUser) -> dict:
    text = body.text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n")).strip("\n") + "\n"
    ref = ref_of(song)
    row = store.write(ref, WORDS, text.encode("utf-8"), author=user.name,
                      base_version=body.base_version, note="The words")
    return {"version": row.sha256, "text": text}


# ── the teleprompter ─────────────────────────────────────────────────────
@router.get("/teleprompter")
def get_teleprompter(song: SongDep, store: StoreDep, _user: CurrentUser) -> dict:
    """`lines`, each with the `parts` it can be cut at: `[{word, start, end, text}]`. `word` is how
    many words come before it, which is how a new line is asked for."""
    ref = ref_of(song)
    with store.lock(ref):       # the lines and the version they are of
        version = store.version(ref, LYRICS)
        path = inside(song, song.path(LYRICS))
        cues = _cues(song, path)[0] if version and path else []
        by_hand = bool(chosen(store, song, ref))
        starts = starts_of(store, song, ref, cues) if cues else []
    timeline = song.timeline()
    count_in = timeline.count_in_seconds
    return {"lyrics": version, "by_hand": by_hand, "lines": _prompter_shape(cues, starts),
            "count_in": round(count_in, 3), "clicks": song.timeline().count_in_beats(),
            "bar_seconds": round(timeline.bar_length_seconds(1), 6),
            "recording": _recording(song, count_in, _timed_on(store, ref, version))}


def _prompter_shape(cues: list[LyricLine], starts: list[int]) -> list[dict]:
    words = cues_of.words_of(cues)
    cuts, at = set(starts), 0
    for cue in cues:
        cuts.add(at)
        at += len(cue.text.split())
    edges = [*sorted(n for n in cuts if n < len(words)), len(words)]
    lines: list[dict] = []
    for a, b in zip(edges, edges[1:], strict=False):
        part = {"word": a, "start": words[a].start, "end": words[b - 1].end,
                "text": " ".join(w.text for w in words[a:b])}
        if a in starts or not lines:
            lines.append({"start": part["start"], "end": part["end"], "parts": [part]})
        else:
            lines[-1]["parts"].append(part)
            lines[-1]["end"] = part["end"]
    return lines


class PrompterLines(BaseModel):
    #: The version of the lyrics these positions were counted in.
    lyrics: str
    starts: list[int] = Field(max_length=MAX_CUES)


@router.put("/teleprompter")
def put_teleprompter(body: PrompterLines, song: SongDep, store: StoreDep,
                     user: CurrentUser) -> dict:
    ref = ref_of(song)
    with store.lock(ref):
        version = store.version(ref, LYRICS)
        if version != body.lyrics:
            raise ApiError(409, "changed", "The lyrics were changed meanwhile. The lines are shown "
                                           "as they are now: choose again.")
        cues = _cues(song, inside(song, song.path(LYRICS)))[0]
        store.write(ref, PROMPTER_NAME, as_file(cues, body.starts), author=user.name,
                    base_version=store.version(ref, PROMPTER_NAME), note="Teleprompter lines")
    return get_teleprompter(song, store, user)


@router.delete("/teleprompter")
def reset_teleprompter(song: SongDep, store: StoreDep, user: CurrentUser) -> dict:
    """Let the site choose the lines again."""
    ref = ref_of(song)
    with store.lock(ref):
        if (version := store.version(ref, PROMPTER_NAME)) is not None:
            store.remove(ref, PROMPTER_NAME, author=user.name, base_version=version)
    return get_teleprompter(song, store, user)
