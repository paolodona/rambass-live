"""Lyrics as timed subtitle cues: read, write, convert, check, transcribe.

Why lyrics are the one thing not anchored to bars
-------------------------------------------------
Everything else in this repo is positioned in bars, and for good reason. Lyric
cues are the deliberate exception, and they are stored in **SRT**.

The reason is that the existing hand-timed cue files for this band run to well
over a hundred cues in a four-minute song — a short phrase at a time, timed to
the millisecond against a specific master recording, with the shouted words in
caps and the held notes trailing off in ellipses. That is a performance
transcription, not a musical anchor. Quantising it to a bar grid would throw
away the author's timing and buy nothing, because the video is rendered against
the same audio the cues were written against.

So: SRT is the canonical store, `lyrics.srt` per song, in git. Songs authored
from scratch can still be written in the bar-cue `lyrics.md` format and
converted with :func:`from_bar_cues` — and if a song's timing base ever moves,
:func:`shift` and :func:`scale` move the cues with it.

SRT is also simply what subtitle software wants, which is the point.
"""

from __future__ import annotations

import difflib
import functools
import json
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import yaml

from .timeline import Timeline

#: `1` then `00:00:02,850 --> 00:00:07,039` then one or more text lines.
SRT_TIME = re.compile(
    r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{1,3})"
    r"\s*-->\s*"
    r"(?P<h2>\d{1,2}):(?P<m2>\d{2}):(?P<s2>\d{2})[,.](?P<ms2>\d{1,3})"
)
LRC_LINE = re.compile(r"^\[(?P<m>\d{1,3}):(?P<s>\d{2})([.:](?P<cs>\d{1,3}))?\]\s*(?P<text>.*)$")

#: Subtitle conventions worth enforcing — a line the audience cannot read in
#: time is worse than no line at all.
#:
#: The floor is deliberately low: the band's existing hand-timed files run
#: rapid-fire syllable cues down to about 0.29 s ("Ad ogni / donna / che vedo /
#: toccherei / una TETTA!"), and that is a style choice, not a mistake. Anything
#: under ~0.2 s really is unreadable.
MIN_DURATION = 0.20          # seconds on screen
MAX_CHARS_PER_LINE = 42      # per rendered line, before wrapping
MAX_LINES = 3


class LyricsError(ValueError):
    """Raised for malformed cue files."""


@dataclass(frozen=True)
class LyricLine:
    """One subtitle cue: a span of time and the text shown during it."""

    start: float
    end: float
    text: str

    def __post_init__(self) -> None:
        if self.start < 0:
            raise LyricsError(f"cue starts before zero: {self.start}")
        if self.end < self.start:
            raise LyricsError(f"cue ends before it starts: {self.start} -> {self.end}")

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def lines(self) -> list[str]:
        return self.text.split("\n")

    def shifted(self, seconds: float) -> LyricLine:
        return replace(self, start=max(0.0, self.start + seconds),
                       end=max(0.0, self.end + seconds))

    def scaled(self, factor: float) -> LyricLine:
        return replace(self, start=self.start * factor, end=self.end * factor)


# ── SRT ──────────────────────────────────────────────────────────────────
def parse_srt(text: str) -> list[LyricLine]:
    """Parse SRT. Tolerates CRLF, BOM, missing indices and dotted decimals."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    out: list[LyricLine] = []
    for block in re.split(r"\n\s*\n", text):
        block = block.strip("\n")
        if not block.strip():
            continue
        lines = block.split("\n")
        # An optional numeric index line comes first.
        if lines and lines[0].strip().isdigit() and len(lines) > 1:
            lines = lines[1:]
        if not lines:
            continue
        match = SRT_TIME.search(lines[0])
        if not match:
            raise LyricsError(f"no timecode in SRT block:\n{block[:120]}")
        body = "\n".join(lines[1:]).strip("\n")
        out.append(LyricLine(_srt_seconds(match, ""), _srt_seconds(match, "2"), body))
    return sorted(out, key=lambda c: (c.start, c.end))


def _srt_seconds(match: re.Match, suffix: str) -> float:
    hours = int(match.group("h" + suffix))
    minutes = int(match.group("m" + suffix))
    seconds = int(match.group("s" + suffix))
    millis = match.group("ms" + suffix).ljust(3, "0")
    return hours * 3600 + minutes * 60 + seconds + int(millis) / 1000.0


def format_srt(cues: list[LyricLine], *, newline: str = "\r\n") -> str:
    """Write SRT. Indices are renumbered from 1.

    CRLF by default: it is what the SRT convention says, what every subtitle
    editor emits, and what the band's existing hand-timed files already use, so
    a regenerated file diffs cleanly against them.
    """
    blocks = []
    for index, cue in enumerate(cues, start=1):
        blocks.append(
            f"{index}{newline}"
            f"{_srt_time(cue.start)} --> {_srt_time(cue.end)}{newline}"
            f"{cue.text}{newline}"
        )
    return newline.join(blocks)


def _srt_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    millis = int(round(seconds * 1000))
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


# ── WebVTT ───────────────────────────────────────────────────────────────
def format_vtt(cues: list[LyricLine]) -> str:
    """WebVTT — what browser-based and online subtitle editors usually want."""
    parts = ["WEBVTT", ""]
    for index, cue in enumerate(cues, start=1):
        parts.append(str(index))
        parts.append(f"{_vtt_time(cue.start)} --> {_vtt_time(cue.end)}")
        parts.append(cue.text)
        parts.append("")
    return "\n".join(parts)


def _vtt_time(seconds: float) -> str:
    return _srt_time(seconds).replace(",", ".")


# ── LRC ──────────────────────────────────────────────────────────────────
def format_lrc(cues: list[LyricLine], *, title: str = "", artist: str = "") -> str:
    """LRC — one timestamp per line, for karaoke players.

    LRC has no end times, so a cue's end is only represented when it is
    followed by a gap, which is written as an empty line. Multi-line cues are
    flattened to one line each, sharing the cue's start.
    """
    parts = []
    if title:
        parts.append(f"[ti:{title}]")
    if artist:
        parts.append(f"[ar:{artist}]")
    for index, cue in enumerate(cues):
        for line in cue.lines:
            parts.append(f"[{_lrc_time(cue.start)}]{line}")
        following = cues[index + 1] if index + 1 < len(cues) else None
        if following is None or following.start - cue.end > 0.5:
            parts.append(f"[{_lrc_time(cue.end)}]")
    return "\n".join(parts) + "\n"


def _lrc_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    centis = int(round(seconds * 100))
    minutes, rest = divmod(centis, 6000)
    secs, centis = divmod(rest, 100)
    return f"{minutes:02d}:{secs:02d}.{centis:02d}"


def parse_lrc(text: str) -> list[LyricLine]:
    """Parse LRC, deriving each cue's end from the next timestamp."""
    stamped: list[tuple[float, str]] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        match = LRC_LINE.match(raw.strip())
        if not match:
            continue
        centis = int((match.group("cs") or "0").ljust(2, "0")[:2])
        seconds = int(match.group("m")) * 60 + int(match.group("s")) + centis / 100.0
        stamped.append((seconds, match.group("text").strip()))
    stamped.sort(key=lambda item: item[0])

    out: list[LyricLine] = []
    for index, (start, text_line) in enumerate(stamped):
        if not text_line:                      # a bare timestamp ends the previous cue
            continue
        end = stamped[index + 1][0] if index + 1 < len(stamped) else start + 3.0
        out.append(LyricLine(start, max(end, start + MIN_DURATION), text_line))
    return out


# ── ASS ──────────────────────────────────────────────────────────────────
def format_ass(
    cues: list[LyricLine],
    *,
    style: dict | None = None,
    title: str = "",
    card_seconds: float = 0.0,
    card_subtitle: str = "",
) -> str:
    """ASS, sharing the styling used by ``rambass video render``.

    ``card_seconds`` puts a title card on screen from the start of the video
    until that time — normally the count-in, which is otherwise blank, since
    cues start at bar 1. That is what the audience reads while the band is
    counted in, and what the projector shows when the show project is parked at
    the head of the song between numbers.
    """
    from .video import DEFAULT_STYLE, card_event, card_style_line

    settings = {**DEFAULT_STYLE, **(style or {})}
    styles = [
        f"Style: Lyrics,{settings['font']},{settings['font_size']},"
        f"{settings['primary']},&H000000FF,{settings['outline']},{settings['back']},"
        f"-1,0,0,0,100,100,0,0,1,{settings['outline_width']},{settings['shadow']},"
        f"{settings['alignment']},{settings['margin']},{settings['margin']},"
        f"{settings['margin']},1",
    ]
    if card_seconds > 0:
        styles.append(card_style_line(style))
    lines = [
        "[Script Info]",
        f"Title: {title}",
        "ScriptType: v4.00+",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        f"PlayResX: {settings['width']}",
        f"PlayResY: {settings['height']}",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        *styles,
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if card_seconds > 0:
        lines.append(card_event(
            title, subtitle=card_subtitle, end=card_seconds, style=style,
        ))
    for cue in cues:
        body = cue.text.replace("\n", r"\N")
        lines.append(
            f"Dialogue: 0,{_ass_time(cue.start)},{_ass_time(cue.end)},Lyrics,,0,0,0,,{body}"
        )
    return "\n".join(lines) + "\n"


def _ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours)}:{int(minutes):02d}:{secs:05.2f}"


# ── plain text ───────────────────────────────────────────────────────────
def format_text(cues: list[LyricLine]) -> str:
    """Just the words — for the sleeve, the band's chat, or proof-reading."""
    return "\n".join(cue.text for cue in cues) + "\n"


# ── bar-cue bridge ───────────────────────────────────────────────────────
def from_bar_cues(text: str, timeline: Timeline, *, end_seconds: float) -> list[LyricLine]:
    """Convert the bar-anchored ``lyrics.md`` format into timed cues."""
    from .video import parse_lyrics

    cues = [c for c in parse_lyrics(text) if c.lines or c.blank]
    out: list[LyricLine] = []
    for index, cue in enumerate(cues):
        if cue.blank and not cue.lines:
            continue
        start = timeline.audio_time(cue.bar, cue.beat)
        following = cues[index + 1] if index + 1 < len(cues) else None
        stop = timeline.audio_time(following.bar, following.beat) if following else end_seconds
        if stop > start:
            out.append(LyricLine(start, stop, "\n".join(cue.lines)))
    return out


def to_bar_cues(cues: list[LyricLine], timeline: Timeline) -> str:
    """Convert timed cues back to the bar-anchored format.

    Lossy by definition — cue times are snapped to the nearest beat. Useful when
    a song's lyrics were drafted against one recording and now need to follow a
    tempo that is still being decided; not a round trip.
    """
    parts = []
    for cue in cues:
        musical = cue.start - timeline.count_in_seconds
        bar, beat = timeline.seconds_to_bar_beat(musical)
        beat_rounded = max(1, int(round(beat)))
        marker = f"[bar {bar}]" if beat_rounded == 1 else f"[bar {bar}.{beat_rounded}]"
        parts.append(marker)
        parts.extend(cue.lines)
        parts.append("")
    return "\n".join(parts)


# ── editing ──────────────────────────────────────────────────────────────
def shift(cues: list[LyricLine], seconds: float) -> list[LyricLine]:
    """Move every cue later (positive) or earlier (negative).

    This is what you need after adding a count-in, or when the cues were timed
    against the album master and the backing track starts somewhere else.
    """
    return [cue.shifted(seconds) for cue in cues]


def scale(cues: list[LyricLine], factor: float) -> list[LyricLine]:
    """Stretch or compress the whole cue list about time zero."""
    if factor <= 0:
        raise LyricsError("scale factor must be positive")
    return [cue.scaled(factor) for cue in cues]


def retime(cues: list[LyricLine], from_bpm: float, to_bpm: float) -> list[LyricLine]:
    """Rescale cues for a tempo change — 124 BPM cues onto a 128 BPM render."""
    if from_bpm <= 0 or to_bpm <= 0:
        raise LyricsError("tempos must be positive")
    return scale(cues, from_bpm / to_bpm)


def wrap_lines(cues: list[LyricLine], max_chars: int = MAX_CHARS_PER_LINE) -> list[LyricLine]:
    """Break over-long cue text onto extra lines at word boundaries."""
    out: list[LyricLine] = []
    for cue in cues:
        wrapped: list[str] = []
        for line in cue.lines:
            if len(line) <= max_chars:
                wrapped.append(line)
                continue
            current = ""
            for word in line.split():
                candidate = f"{current} {word}".strip()
                if len(candidate) > max_chars and current:
                    wrapped.append(current)
                    current = word
                else:
                    current = candidate
            if current:
                wrapped.append(current)
        out.append(replace(cue, text="\n".join(wrapped)))
    return out


# ── checking ─────────────────────────────────────────────────────────────
def problems(cues: list[LyricLine], *, duration: float | None = None) -> list[str]:
    """Everything wrong with a cue list that a renderer would not tell you."""
    out: list[str] = []
    if not cues:
        return ["no cues at all"]

    for index, cue in enumerate(cues, start=1):
        if cue.duration < MIN_DURATION:
            out.append(f"cue {index} at {cue.start:.2f}s is on screen for only "
                       f"{cue.duration * 1000:.0f} ms")
        if not cue.text.strip():
            out.append(f"cue {index} at {cue.start:.2f}s has no text")
        if len(cue.lines) > MAX_LINES:
            out.append(f"cue {index} at {cue.start:.2f}s has {len(cue.lines)} lines "
                       f"(more than {MAX_LINES} is wallpaper, not something anyone reads)")
        for line in cue.lines:
            if len(line) > MAX_CHARS_PER_LINE:
                out.append(f"cue {index} at {cue.start:.2f}s has a {len(line)}-character "
                           f"line; wrap it or split the cue")

    for index in range(len(cues) - 1):
        current, following = cues[index], cues[index + 1]
        if following.start < current.end - 0.001:
            out.append(f"cues {index + 1} and {index + 2} overlap "
                       f"({current.end:.3f}s > {following.start:.3f}s)")

    if duration is not None and cues[-1].end > duration + 1.0:
        out.append(f"last cue ends at {cues[-1].end:.1f}s, after the {duration:.1f}s "
                   "the song lasts")
    return out


#: Keys :func:`stats` always returns, so callers can format without guarding.
STAT_KEYS = (
    "cues", "first", "last", "words", "mean_duration", "shortest",
    "longest_line", "largest_gap",
)


def stats(cues: list[LyricLine]) -> dict:
    """Summary numbers, printed by ``rambass lyrics check``.

    Always returns every key in :data:`STAT_KEYS`, zeroed for an empty cue list —
    an empty ``lyrics.md`` template is the normal state of a song nobody has
    started yet, and that should not be a crash.
    """
    if not cues:
        return dict.fromkeys(STAT_KEYS, 0)
    durations = [c.duration for c in cues]
    characters = [len(line) for c in cues for line in c.lines]
    gaps = [cues[i + 1].start - cues[i].end for i in range(len(cues) - 1)]
    return {
        "cues": len(cues),
        "first": round(cues[0].start, 2),
        "last": round(cues[-1].end, 2),
        "words": sum(len(c.text.split()) for c in cues),
        "mean_duration": round(sum(durations) / len(durations), 2),
        "shortest": round(min(durations), 2),
        "longest_line": max(characters) if characters else 0,
        "largest_gap": round(max(gaps), 2) if gaps else 0.0,
    }


# ── words, each with the time it is sung ─────────────────────────────────
@dataclass(frozen=True)
class Word:
    """One word as it was heard, in seconds of the recording."""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Heard:
    recording: str
    words: list[Word]


#: What `lyrics transcribe` keeps next to the draft. Seconds of an immutable recording, as in
#: `practice/align.yaml` and `midi/drums-detected.yaml`, and so not bars.
HEARD_NAME = "lyrics-heard.yaml"


def save_heard(path: str | Path, words: list[Word], *, recording: str) -> Path:
    path = Path(path)
    rows = "".join(f"- [{w.start:.3f}, {w.end:.3f}, {json.dumps(w.text, ensure_ascii=False)}]\n"
                   for w in words)
    path.write_text("# Every word as the computer heard it, in seconds of the recording. Made by\n"
                    "# `rambass lyrics transcribe`; the editor splits a line at these times.\n"
                    f"recording: {json.dumps(recording)}\n"
                    f"words:{'' if rows else ' []'}\n{rows}",
                    encoding="utf-8", newline="\n")
    return path


def load_heard(path: str | Path) -> Heard | None:
    """None when there is none or it cannot be used: everything works without it."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig"))
        words = [Word(float(s), float(e), str(t)) for s, e, t in data["words"]]
        return Heard(str(data["recording"]), words)
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError):
        return None


#: The house style of the video: two to five words at a time. The browser cuts pasted words by the
#: same rules (web/editors/lyrics-model.js).
MAX_WORDS = 5
#: A silence this long inside a sentence ends the phrase.
PHRASE_PAUSE = 0.45
#: How long a phrase stays up after its last word when nothing follows.
LINGER = 0.4
#: A phrase does not end on one of these: the next word belongs to it.
WEAK = frozenset(
    "il lo la i gli le un uno una di a da in con su per tra fra e ed o ma che se non mi ti si ci "
    "vi ne del dello della dei degli delle al allo alla ai agli alle dal dalla nel nella sul "
    "sulla mio mia tuo tua suo sua come quando perché più the an of to and or but my your his "
    "her i you we my in on at for with".split())


def phrases(words: list[Word], *, max_words: int = MAX_WORDS,
            max_chars: int = MAX_CHARS_PER_LINE,
            breaks: Sequence[int] = ()) -> list[LyricLine]:
    """Short phrases for the video, each up from its first word: a joke is not on the wall before
    it is sung. *breaks* are the words that begin a line somebody wrote."""
    groups: list[list[Word]] = [[]]
    begins = set(breaks)
    for n, word in enumerate(words):
        before = groups[-1][-1] if groups[-1] else None
        if before and (n in begins or word.start - before.end >= PHRASE_PAUSE
                       or re.search(r"[.!?…:;][\"'”»)]*$", before.text)):
            groups.append([])
        groups[-1].append(word)
    parts = [part for group in groups if group for part in _cut(group, max_words, max_chars)]
    out = []
    for n, part in enumerate(parts):
        following = parts[n + 1][0].start if n + 1 < len(parts) else None
        end = max(part[-1].end + LINGER, part[0].start + MIN_DURATION)
        if following is not None:
            end = min(end, max(following - 0.001, part[0].start + 0.001))
        out.append(LyricLine(part[0].start, round(end, 3), " ".join(w.text for w in part)))
    return out


def _cut(group: list[Word], max_words: int, max_chars: int) -> list[list[Word]]:
    """The cheapest way to cut a long phrase: parts of about the same size, on a strong word, and
    rather where the singer breathes."""
    best: list[tuple[float, int]] = [(0.0, 0)]
    for end in range(1, len(group) + 1):
        options = []
        for start in range(max(0, end - max_words), end):
            part = group[start:end]
            length = sum(len(w.text) + 1 for w in part) - 1
            cost = best[start][0] + 3 + (len(part) - 4) ** 2 * 0.6 + (8 if len(part) == 1 else 0)
            if end < len(group):
                last = re.sub(r"[^\w]", "", part[-1].text.lower())
                cost += 6 if last in WEAK else 0
                cost -= 2 if part[-1].text.endswith(",") else 0
                cost -= min(3.0, 10 * max(0.0, group[end].start - part[-1].end))
            options.append((cost + (50 if length > max_chars else 0), start))
        best.append(min(options))
    out, end = [], len(group)
    while end:
        start = best[end][1]
        out.insert(0, group[start:end])
        end = start
    return out


#: How far a word may move to where the voice comes in, before and after, in seconds. After a
#: pause the listener gives part of the silence to the next word, so there it looks further on.
SNAP_BEFORE, SNAP_AFTER, SNAP_AFTER_PAUSE = 0.12, 0.12, 0.5
#: The voice comes in where it gets this much louder within 60 ms; less is singing that goes on.
SNAP_RISE_DB = 9.0


def snap_words(words: list[Word], samples: np.ndarray, rate: int) -> list[Word]:
    """Each word from where the voice really comes in, when that can be heard near it."""
    hop = max(1, rate // 100)
    count = len(samples) // hop
    if count < 8 or not words:
        return list(words)
    power = np.square(np.asarray(samples[:count * hop], dtype=np.float64)).reshape(count, hop)
    level = 10 * np.log10(power.mean(axis=1) + 1e-10)
    floor = level.max() - 45
    level = np.maximum(level, floor)
    rise = np.zeros(count)
    rise[3:-3] = level[6:] - level[:-6]
    out: list[Word] = []
    for n, word in enumerate(words):
        before = out[-1].end if out else 0.0
        paused = not out or word.start - words[n - 1].end >= 0.2
        limit = words[n + 1].start if n + 1 < len(words) else word.end
        low = max(word.start - SNAP_BEFORE, out[-1].start + 0.03 if out else 0.0)
        high = min(word.start + (SNAP_AFTER_PAUSE if paused else SNAP_AFTER),
                   max(word.end, limit) - 0.03)
        first, last = max(0, round(low * 100)), min(count - 1, round(high * 100))
        start = word.start
        if last > first:
            at = first + int(np.argmax(rise[first:last + 1]))
            if rise[at] >= SNAP_RISE_DB:
                start = at / 100
        start = max(start, out[-1].start + 0.02 if out else 0.0)
        if out and before > start:
            out[-1] = replace(out[-1], end=start)
        out.append(Word(round(start, 3), round(max(word.end, start + 0.02), 3), word.text))
    return out


# ── the teleprompter ─────────────────────────────────────────────────────
#: The singer reads whole lines; the wall shows phrases.
PROMPTER_NAME = "lyrics.teleprompter.srt"
PROMPTER_CHARS = 48
PROMPTER_PAUSE = 0.8


def words_of(cues: list[LyricLine]) -> list[Word]:
    """The words of timed lines. A line's first word is where the line starts; the others share
    its time, which is only used where a teleprompter line starts inside a subtitle."""
    out = []
    for cue in cues:
        parts = cue.text.split()
        step = cue.duration / max(1, len(parts))
        out += [Word(round(cue.start + n * step, 3), round(cue.start + (n + 1) * step, 3), part)
                for n, part in enumerate(parts)]
    return out


def prompter_starts(cues: list[LyricLine], *, sections: Sequence[float] = (),
                    previous: list[LyricLine] | None = None) -> list[int]:
    """Which words begin a teleprompter line, as positions in :func:`words_of`.

    *previous* are lines somebody chose: they stay, found again by their words, whatever happened
    to the times, the spelling or the subtitles since.
    """
    if previous:
        return _kept_starts(words_of(previous), previous, words_of(cues))
    starts, at, length = [], 0, 0
    before: LyricLine | None = None
    for cue in cues:
        text = " ".join(cue.text.split())
        if not text:
            continue
        if (before is None or cue.start - before.end >= PROMPTER_PAUSE
                or re.search(r"[.!?…][\"'”»)]*$", before.text.strip())
                or length + 1 + len(text) > PROMPTER_CHARS
                or any(before.start + 0.05 < s <= cue.start + 0.05 for s in sections)):
            starts.append(at)
            length = len(text)
        else:
            length += 1 + len(text)
        at += len(text.split())
        before = cue
    return starts


def _kept_starts(old: list[Word], lines: list[LyricLine], new: list[Word]) -> list[int]:
    if not new:
        return []

    def plain(words: list[Word]) -> list[str]:
        return [re.sub(r"[^\w]", "", w.text.lower()) or w.text for w in words]

    begins, at = [], 0
    for line in lines:
        begins.append(at)
        at += len(line.text.split())
    found = {0}
    match = difflib.SequenceMatcher(None, plain(old), plain(new), autojunk=False)
    for tag, a1, a2, b1, b2 in match.get_opcodes():
        for begin in begins:
            if a1 <= begin < a2 and tag != "delete":
                found.add(min(b2 - 1, b1 + begin - a1))
            elif a1 <= begin < a2:
                found.add(b1)
    return sorted(n for n in found if n < len(new))


def prompter_lines(cues: list[LyricLine], starts: Sequence[int]) -> list[LyricLine]:
    words = words_of(cues)
    edges = [*sorted({0, *(n for n in starts if 0 <= n < len(words))}), len(words)]
    return [LyricLine(words[a].start, words[b - 1].end, " ".join(w.text for w in words[a:b]))
            for a, b in zip(edges, edges[1:], strict=False) if b > a]


def prompter(cues: list[LyricLine], *, sections: Sequence[float] = (),
             previous: list[LyricLine] | None = None) -> list[LyricLine]:
    """The same words as *cues*, in the longer lines a singer reads."""
    return prompter_lines(cues, prompter_starts(cues, sections=sections, previous=previous))


# ── the band's own words, timed by what was heard ────────────────────────
#: Below this two words are different words, not one heard badly.
SAME_WORD = 0.6
#: What a jump over words costs, whichever side they are on. Without it a chorus written once and
#: sung twice is matched half here and half there.
GAP_OPEN, GAP_STEP = 0.9, 0.02
#: How fast somebody sings a word nobody heard, when nothing says better.
GUESSED_WORD = 0.35


@dataclass(frozen=True)
class Fit:
    """The written words with times. `guessed` are the lines (from 0, empty ones not counted) of
    which less than half was heard, `extra` what was sung and is not written, and `breaks` the
    words that begin a line."""

    words: list[Word]
    breaks: list[int]
    guessed: list[int]
    extra: list[LyricLine]


def written_words(text: str) -> tuple[list[str], list[int]]:
    """The words of a text and the line each is on. A mark without letters is no word: it stays
    with the one before it, or the one after at the start of a line."""
    words: list[str] = []
    lines: list[int] = []
    line = 0
    for raw in text.splitlines():
        row: list[str] = []
        lead = ""
        for part in raw.split():
            if _plain(part):
                row.append(lead + part)
                lead = ""
            elif row:
                row[-1] += " " + part
            else:
                lead += part + " "
        if row:
            words += row
            lines += [line] * len(row)
            line += 1
    return words, lines


def _plain(word: str) -> str:
    letters = unicodedata.normalize("NFKD", word.lower())
    return "".join(c for c in letters if c.isalnum())


def fit_words(text: str, heard: list[Word]) -> Fit:
    """The words somebody wrote, exactly as written, at the times they were heard.

    The listener mangles this band's words but hears *when* they are sung, so its words are only
    used to find where each written one belongs."""
    written, lines = written_words(text)
    sung = [w for w in heard if _plain(w.text)]
    if not written or not sung:
        return Fit([], [], [], [])
    times: list[tuple[float, float] | None] = [None] * len(written)
    used: set[int] = set()
    for i, wide, j, many in _pairs([_plain(w) for w in written], [_plain(w.text) for w in sung]):
        used.update(range(j, j + many))
        times[i:i + wide] = _share(written[i:i + wide], [(sung[j].start, sung[j + many - 1].end)])
    known = [t is not None for t in times]
    extra: list[LyricLine] = []
    _fill(written, lines, times, sung, used, extra)
    words: list[Word] = []
    for word, at in zip(written, times, strict=True):
        assert at is not None
        start = max(at[0], words[-1].start + 0.02 if words else 0.0)
        if words and words[-1].end > start:
            words[-1] = replace(words[-1], end=round(start, 3))
        words.append(Word(round(start, 3), round(max(at[1], start + 0.02), 3), word))
    breaks = [n for n, line in enumerate(lines) if n and line != lines[n - 1]]
    guessed = [line for line in range(lines[-1] + 1)
               if 2 * sum(k for k, at in zip(known, lines, strict=True) if at == line)
               < lines.count(line)]
    return Fit(words, breaks, guessed, extra)


def _pairs(a: list[str], b: list[str]) -> list[tuple[int, int, int, int]]:
    """Which written words are which heard ones, as (first, how many, first, how many): one and
    one, or one that was heard as two, or two heard as one."""
    @functools.cache
    def worth(x: str, y: str) -> float:
        match = difflib.SequenceMatcher(None, x, y, autojunk=False)
        if match.quick_ratio() < SAME_WORD or match.ratio() < SAME_WORD:
            return -1.0
        return (0.25 + 0.75 * min(len(x), 6) / 6) * (2 * match.ratio() - 1)

    n, m = len(a), len(b)
    low = float("-inf")
    # on[i][j]: the best that ends with a pair at i, j. off[i][j]: the best up to there in all,
    # when the next thing is a jump that is paid for already.
    on = [[low] * (m + 1) for _ in range(n + 1)]
    off = [[0.0] * (m + 1) for _ in range(n + 1)]
    on[0][0], off[0][0] = 0.0, -GAP_OPEN      # a jump at the start costs what one at the end does
    came: dict[tuple[int, int], tuple[int, int]] = {}
    back: dict[tuple[int, int], tuple[int, int] | None] = {}
    for i in range(n + 1):
        for j in range(m + 1):
            if i and j:
                for wide, many in ((1, 1), (1, 2), (2, 1)):
                    if i < wide or j < many:
                        continue
                    value = worth("".join(a[i - wide:i]), "".join(b[j - many:j]))
                    if value <= 0:
                        continue
                    if (wide, many) != (1, 1):
                        value -= 0.05
                    p, q = i - wide, j - many
                    value += max(on[p][q], off[p][q])
                    if value > on[i][j]:
                        on[i][j] = value
                        came[i, j] = (wide, many)
            if i or j:
                best, step = on[i][j] - GAP_OPEN, None
                if i and off[i - 1][j] - GAP_STEP > best:
                    best, step = off[i - 1][j] - GAP_STEP, (i - 1, j)
                if j and off[i][j - 1] - GAP_STEP > best:
                    best, step = off[i][j - 1] - GAP_STEP, (i, j - 1)
                off[i][j], back[i, j] = best, step
    out = []
    i, j = n, m
    paired = on[n][m] > off[n][m] + 1e-9      # as good twice: the first time it was sung
    while i or j:
        if paired:
            wide, many = came[i, j]
            i, j = i - wide, j - many
            out.append((i, wide, j, many))
            paired = on[i][j] >= off[i][j]
        else:
            step = back[i, j]
            if step is None:
                paired = True
            else:
                i, j = step
    return out[::-1]


def _share(words: list[str], spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The time in *spans* shared out over *words* by their length."""
    sizes = [len(_plain(w)) + 1 for w in words]
    total = sum(e - s for s, e in spans)

    def at(part: float, *, end: bool = False) -> float:
        left = part * total
        for s, e in spans:
            if left < e - s or (end and left <= e - s + 1e-9):
                return s + left
            left -= e - s
        return spans[-1][1]

    out, done = [], 0
    for size in sizes:
        out.append((at(done / sum(sizes)), at((done + size) / sum(sizes), end=True)))
        done += size
    return out


def _fill(written: list[str], lines: list[int], times: list, sung: list[Word], used: set[int],
          extra: list[LyricLine]) -> None:
    """Times for the words nobody heard, and what was sung where nothing is written."""
    edges = [-1, *(n for n, t in enumerate(times) if t), len(written)]
    for a, b in zip(edges, edges[1:], strict=False):
        after = times[a][1] if a >= 0 else 0.0
        before = times[b][0] if b < len(written) else float("inf")
        between = [w for k, w in enumerate(sung)
                   if k not in used and w.start >= after - 0.01 and w.end <= before + 0.01]
        missing = list(range(a + 1, b))
        if not missing:
            if len(between) > 2:
                extra.append(LyricLine(between[0].start, between[-1].end,
                                       " ".join(w.text for w in between)))
            continue
        words = [written[k] for k in missing]
        # Heard wrong: the singing is there, only the words are not.
        if len(between) * 3 >= len(missing) and sum(w.end - w.start for w in between) >= (
                0.08 * len(missing)):
            times[a + 1:b] = _share(words, [(w.start, max(w.end, w.start + 0.02))
                                            for w in between])
            continue
        # Not heard at all: the rest of a line follows it, the rest goes before what comes next.
        room = max(0.0, before - after)
        pace = min(GUESSED_WORD, room / len(missing))
        first = [k for k in missing if a >= 0 and lines[k] == lines[a]]
        rest = missing[len(first):]
        if b == len(written) or not rest:
            first, rest = missing, []
        for n, k in enumerate(first):
            times[k] = (after + n * pace, after + (n + 1) * pace)
        for n, k in enumerate(rest):
            at = before - (len(rest) - n) * pace
            times[k] = (at, at + pace)


# ── automatic transcription ──────────────────────────────────────────────
def listen(
    audio,
    *,
    language: str = "it",
    model: str = "medium",
    prompt: str = "",
    device: str = "auto",
    progress: Callable[[float], None] = lambda _part: None,
) -> tuple[list[Word], dict]:
    """The words in *audio* with their times, from Whisper.

    This is a **drafting aid**, not a transcriber of record. Sung Italian over a
    full band mix is close to the hardest case there is for speech recognition:
    expect it to get the shape and rough timing of each phrase and to mangle
    invented words, dialect, shouted asides and anything buried in the mix —
    which, for this band, is a lot of the funniest lines.

    Run it on a separated **vocal stem** rather than the full mix (``rambass stems`` makes one),
    and give the real words, when there are any, to :func:`fit_words` afterwards. *prompt* is no
    substitute: Whisper forgets it after its first half minute.

    Then read every line against the audio and fix it. The point is to skip the
    typing, not the listening.
    """
    from .audio import AudioError, install_hint

    try:
        from faster_whisper import WhisperModel  # noqa: PLC0415 - optional extra
    except ImportError:
        try:
            import whisper  # noqa: PLC0415 - optional fallback
        except ImportError as exc:
            raise AudioError(
                "automatic lyric transcription needs a Whisper implementation.\n"
                f"  install it with:  {install_hint('lyrics')}\n"
                "  (that brings in faster-whisper, which runs well on CPU)"
            ) from exc
        result = whisper.load_model(model).transcribe(
            str(audio), language=language, initial_prompt=prompt or None, verbose=False,
            word_timestamps=True)
        words = [w for s in result.get("segments", []) for w in _words_in(
            s["start"], s["end"], s["text"],
            [(w["start"], w["end"], w["word"]) for w in s.get("words") or []])]
        return words, {"engine": f"openai-whisper {model}",
                       "language": result.get("language", language), "words": len(words)}

    engine = WhisperModel(
        model,
        device=device,
        compute_type="int8" if device in ("cpu", "auto") else "float16",
    )
    segments, info = engine.transcribe(
        str(audio),
        language=language,
        initial_prompt=prompt or None,
        word_timestamps=True,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    words, total = [], float(getattr(info, "duration", 0) or 0)
    for segment in segments:        # each is worked out when it is asked for
        words += _words_in(segment.start, segment.end, segment.text,
                           [(w.start, w.end, w.word) for w in segment.words or []])
        if total:
            progress(min(1.0, float(segment.end) / total))
    return words, {
        "engine": f"faster-whisper {model}",
        "language": getattr(info, "language", language),
        "language_probability": round(float(getattr(info, "language_probability", 0.0)), 3),
        "words": len(words),
    }


def _words_in(start: float, end: float, text: str, timed: list) -> list[Word]:
    """The words of one segment; one without word times has its time shared out."""
    if timed:
        words: list[Word] = []
        for s, e, raw in timed:
            if not (t := str(raw).strip()):
                continue
            end = round(max(float(e), float(s) + 0.02), 3)
            # "l" and "'esercito" come on their own: a new word has a space before it.
            if words and re.match(r"['’.,][^\W_]", str(raw)):
                words[-1] = replace(words[-1], end=end, text=words[-1].text + t)
            else:
                words.append(Word(round(float(s), 3), end, t))
        return words
    if not (text or "").strip():
        return []
    return words_of([LyricLine(float(start), max(float(end), float(start) + 0.02), text.strip())])


# ── file IO ──────────────────────────────────────────────────────────────
#: Extension -> writer.
WRITERS = {
    "srt": lambda cues, **kw: format_srt(cues),
    "vtt": lambda cues, **kw: format_vtt(cues),
    "lrc": lambda cues, **kw: format_lrc(cues, title=kw.get("title", "")),
    "ass": lambda cues, **kw: format_ass(cues, title=kw.get("title", "")),
    "txt": lambda cues, **kw: format_text(cues),
}


def load(path: str | Path) -> list[LyricLine]:
    """Read a cue file, picking the parser from the extension."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix in (".srt", ".vtt"):
        return parse_srt(_strip_vtt_header(text) if suffix == ".vtt" else text)
    if suffix == ".lrc":
        return parse_lrc(text)
    raise LyricsError(
        f"do not know how to read {path.name}; expected .srt, .vtt or .lrc"
    )


def _strip_vtt_header(text: str) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[0].lstrip("﻿").startswith("WEBVTT"):
        lines = lines[1:]
    return "\n".join(lines)


def save(path: str | Path, cues: list[LyricLine], *, title: str = "") -> Path:
    path = Path(path)
    suffix = path.suffix.lower().lstrip(".")
    if suffix not in WRITERS:
        raise LyricsError(f"cannot write {suffix!r}; known: {', '.join(sorted(WRITERS))}")
    path.parent.mkdir(parents=True, exist_ok=True)
    # newline="" so the CRLF that format_srt emits is written through verbatim
    # instead of being translated again on Windows.
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(WRITERS[suffix](cues, title=title))
    return path
