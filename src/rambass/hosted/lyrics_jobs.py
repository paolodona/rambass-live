"""The lyrics files the site keeps in step: the subtitles and the teleprompter's lines.

`lyrics.srt` (short phrases, for the video) is the one people correct. `lyrics.teleprompter.srt`
is made from it, the same words in the longer lines a singer reads, again after every change.
Where a line starts can be chosen by hand; those choices are the file itself, and they are found
again by their words when the subtitles change (`rambass.lyrics.prompter_starts`).

When a listener has written a draft for a song that never had lyrics, and bar 1 of the recording is
known, the draft becomes the first `lyrics.srt`. Nothing here ever writes over lyrics that exist.
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING

import yaml

from .. import lyrics as cues_of
from ..lyrics import HEARD_NAME, PROMPTER_NAME, LyricLine
from ..manifest import MANIFEST_NAME, Song
from ..pieces import _cues, inside
from .errors import ApiError
from .store import Store

if TYPE_CHECKING:
    from .db.models import FileVersion
    from .jobs import JobRun, Jobs

log = logging.getLogger("live.lyrics")

KIND = "lyrics_files"
SITE = "The site"
LYRICS, DRAFT, MAP = "lyrics.srt", "lyrics.draft.srt", "practice/align.yaml"
FIELDS = ("tempo", "count_in", "sections")
TIMED = "Timed on {path}{bar1}, count-in {count_in:.3f} s"
WATCHED = frozenset({LYRICS, DRAFT, HEARD_NAME, MAP, MANIFEST_NAME})


def recording_clock(song: Song, count_in: float) -> list[list[float]] | None:
    """Pairs of (second in the recording, second in the show) where the recording was measured."""
    try:
        from ..align import load_align, smooth_anchors  # numpy: only when there is a map
        path = inside(song, song.path(MAP))
        timeline = song.timeline()
        anchors = smooth_anchors(load_align(path).anchors, timeline) if path else []
        # The edges and the bar lines are plenty for words.
        kept = [a for i, a in enumerate(anchors) if a.beat == 1.0 or i in (0, len(anchors) - 1)]
        pairs = [[round(float(a.at), 3), round(a.grid_seconds(timeline) + count_in, 3)]
                 for a in kept]
        if pairs and all(a[0] < b[0] and a[1] < b[1]
                         for a, b in zip(pairs, pairs[1:], strict=False)):
            return pairs
    except (OSError, ValueError, TypeError, AttributeError, OverflowError, yaml.YAMLError):
        log.warning("%s: practice/align.yaml cannot be used", song.slug)
    return None


def to_show(pairs: list[list[float]], at: float) -> float:
    """As `clockMap` in web/editors/lyrics-model.js: straight between pairs, on past them."""
    if len(pairs) < 2:
        return at - pairs[0][0] + pairs[0][1]
    after = next((i for i, p in enumerate(pairs) if p[0] > at), len(pairs) - 1)
    p, q = pairs[max(0, after - 1)], pairs[max(1, after)]
    return p[1] + (at - p[0]) * (q[1] - p[1]) / (q[0] - p[0])


# ── the teleprompter ─────────────────────────────────────────────────────
def chosen(store: Store, song: Song, ref: str) -> list[LyricLine] | None:
    """The lines there are, when a person chose where they start; None when the site did."""
    if store.version(ref, PROMPTER_NAME) is None:
        return None
    for row in store.history(ref, PROMPTER_NAME, limit=200):
        if row.source == "job" and not row.removed:
            continue
        if row.removed or row.note == "Already there":
            return None
        return _cues(song, inside(song, song.path(PROMPTER_NAME)))[0] or None
    return None


def section_times(song: Song) -> list[float]:
    timeline = song.timeline()
    return [timeline.bar_beat_to_seconds(s.bar, s.beat) + timeline.count_in_seconds
            for s in song.sections]


def starts_of(store: Store, song: Song, ref: str, cues: list[LyricLine]) -> list[int]:
    return cues_of.prompter_starts(cues, sections=section_times(song),
                                   previous=chosen(store, song, ref))


def as_file(cues: list[LyricLine], starts: list[int]) -> bytes:
    return cues_of.format_srt(cues_of.prompter_lines(cues, starts), newline="\n").encode("utf-8")


# ── the job ──────────────────────────────────────────────────────────────
def needs(song: Song) -> str:
    if song.path(LYRICS).is_file() or song.path(HEARD_NAME).is_file():
        return ""
    return "There are no timed lyrics yet."


def make(run: JobRun) -> str:
    song = run.work(LYRICS, DRAFT, HEARD_NAME, MAP, PROMPTER_NAME)
    first = _first_lyrics(run, song)
    cues, broken = (first, "") if first else _cues(song, inside(song, song.path(LYRICS)))
    if broken or not cues:
        return ("The draft is ready. Say where bar 1 of the recording is, and it can be used."
                if song.path(DRAFT).is_file() else "There are no timed lyrics yet.")
    data = as_file(cues, starts_of(run.store, song, run.ref, cues))
    file = song.path(PROMPTER_NAME)
    if not file.is_file() or file.read_bytes().replace(b"\r\n", b"\n") != data:
        run.save(data={PROMPTER_NAME: data}, note="The teleprompter's lines, from the lyrics")
    return "The lyrics and the teleprompter are ready."


def _first_lyrics(run: JobRun, song: Song) -> list[LyricLine]:
    """The draft as `lyrics.srt`, for a song that never had any. [] when that is not so."""
    heard = cues_of.load_heard(song.path(HEARD_NAME))
    if heard is None or song.no_words or run.store.history(run.ref, LYRICS, limit=1):
        return []
    count_in = song.timeline().count_in_seconds
    pairs = recording_clock(song, count_in)
    draft, _broken = _cues(song, inside(song, song.path(DRAFT)))
    if pairs is None or not draft:
        return []
    cues = []
    for cue in draft:
        start, end = to_show(pairs, cue.start), to_show(pairs, cue.end)
        if start >= 0:                      # sung before the first click: not part of the show
            cues.append(LyricLine(round(start, 3), round(max(end, start + 0.001), 3), cue.text))
    if cues:
        run.save(data={LYRICS: cues_of.format_srt(cues).encode("utf-8")},
                 note="Written by the computer. " + TIMED.format(
                     path=heard.recording, bar1="", count_in=count_in))
    return cues


def keep_current(jobs: Jobs, ref: str, author: str) -> None:
    store = jobs.store
    if store.version(ref, LYRICS) is None and store.version(ref, HEARD_NAME) is None:
        return
    with contextlib.suppress(ApiError):
        jobs.enqueue(ref, KIND, {}, author or SITE)


def on_change(jobs: Jobs, row: FileVersion) -> None:
    mine = row.path == PROMPTER_NAME and row.source != "job"
    if (mine or row.path in WATCHED) and row.ref in jobs.store.refs():
        keep_current(jobs, row.ref, row.author)


def at_start(jobs: Jobs) -> None:
    for ref in jobs.store.refs():
        with contextlib.suppress(Exception):
            keep_current(jobs, ref, SITE)


__all__ = ["KIND", "as_file", "at_start", "chosen", "keep_current", "make", "needs", "on_change",
           "recording_clock", "starts_of", "to_show"]
