"""What each song still needs: eight pieces, read off the files that exist.

``status:`` in ``song.yaml`` is what somebody once typed, and it goes on saying
"done" after the file it was about has gone. Nothing here reads it. A piece is
in the state its own files and its own manifest fields put it in, and "somebody
listened and said yes" is kept by the caller as the *fingerprint* that was
approved, so an approval stops counting by itself when the thing changes.

Core tier and read-only: no ffmpeg, no numpy audio, no writes. A file that is
corrupt or still being copied is an ordinary state for a folder four people
upload to, so it ends up in ``warnings`` and never as an exception.

The rules are written down in ``docs/hosted.md``.
"""

from __future__ import annotations

import hashlib
import json
import struct
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import lyrics as lyric_files
from . import provenance
from .manifest import DRUM_VARIANT_ORDER, Song
from .reaper import existing_card, song_artifacts
from .songfiles import SMALL, TEXT
from .video import parse_lyrics

TITLES = {
    "facts": "Song facts",
    "drums": "Drums",
    "backing": "Backing track",
    "count_in": "Count-in",
    "lyrics": "Lyrics",
    "video": "Video",
    "pedal": "Pedal changes",
    "rehearsed": "Rehearsed",
}

#: Every piece, in the order a song page shows them.
PIECES = tuple(TITLES)

#: What each piece rests on. A change there means listening here again.
RESTS_ON = {
    "facts": (),
    "drums": ("facts",),
    "backing": ("drums",),
    "count_in": ("facts",),
    "lyrics": ("backing",),
    "video": ("lyrics",),
    "pedal": ("facts",),
    "rehearsed": ("backing", "lyrics", "pedal"),
}

AUDIO = {".wav", ".mp3", ".flac", ".m4a", ".aif", ".aiff", ".ogg", ".opus"}
KINDS = {
    **dict.fromkeys(AUDIO, "audio"),
    **dict.fromkeys((".mp4", ".mov", ".webm", ".mkv"), "video"),
    **dict.fromkeys((".mid", ".midi"), "midi"),
    **dict.fromkeys((".srt", ".vtt", ".lrc", ".md", ".txt", ".ass"), "text"),
    **dict.fromkeys((".png", ".jpg", ".jpeg", ".webp", ".gif"), "image"),
}

#: The placeholder words `rambass new` and `songs/_template` leave in lyrics.md.
LEFTOVERS = {"prima riga del testo", "seconda riga", "seconda riga del testo"}
TEMPLATE_LINES = LEFTOVERS | {
    "ritornello", "ritornello con la foto dietro",
    "cues are anchored to bars, like everything else. a cue holds until the next",
    "one. `[bar 17.3]` means bar 17 beat 3, for a line that comes in on an upbeat.",
}

#: Files that are read whole to draw a page are read only up to this size, and a file is given
#: up on after this many parts: somebody can upload anything under any name.
MAX_READ = SMALL
MAX_PARTS = 10_000

#: What `Song` falls back to, so on its own it is not a tempo anybody measured.
DEFAULT_BPM = 120.0

VARIANT_LABELS = {
    "restored": "Drum part, finished version",
    "consolidated": "Drum part, sections evened out",
    "quantized": "Drum part, on the grid",
    "raw": "Drum part, first take",
}


@dataclass(frozen=True)
class Piece:
    """One piece of one song. ``blocked_by`` and ``warnings`` are sentences."""

    key: str
    title: str
    state: str
    check_again: bool
    fingerprint: str
    summary: str
    blocked_by: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    next_action: str = ""
    outputs: list[dict] = field(default_factory=list)


@dataclass
class _Found:
    """What one rule saw, before approvals are looked at."""

    state: str                                   # missing | in_progress | complete
    summary: str
    next_action: str
    fields: object = None
    files: dict[str, Path] = field(default_factory=dict)
    blocked_by: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    outputs: list[dict] = field(default_factory=list)


def applicable(song: Song) -> tuple[str, ...]:
    """Which pieces this song has at all."""
    if song.excluded:
        return ()
    if song.drums_origin == "a-cappella":
        return ("video", "rehearsed")
    if song.drums_origin == "backing-track":
        return tuple(key for key in PIECES if key != "drums")
    return PIECES


def pieces_for(song: Song, approvals: dict[str, str] | None = None) -> list[Piece]:
    """Every piece of *song*, given ``{piece key: approved fingerprint}``."""
    approvals = approvals or {}
    prints: dict[str, str] = {}
    out: list[Piece] = []
    for key in applicable(song):
        found = RULES[key](song)
        # PIECES is in dependency order, so what this rests on is already here.
        prints[key] = _digest({
            "piece": key,
            "fields": _canonical(found.fields),
            "files": {role: _sha256(path) for role, path in found.files.items()},
            "rests_on": {up: prints[up] for up in RESTS_ON[key] if up in prints},
        })
        out.append(_judge(key, found, prints[key], approvals.get(key)))
    return out


def progress(pieces: list[Piece]) -> tuple[int, int]:
    """``(approved, total)``."""
    return sum(piece.state == "approved" for piece in pieces), len(pieces)


def _judge(key: str, found: _Found, print_: str, approved: str | None) -> Piece:
    state, action, again = found.state, found.next_action, False
    warnings = list(found.warnings)
    summary = found.summary
    if key == "rehearsed":
        # No files: a click is all the evidence there will ever be.
        if approved:
            state, summary = "complete", "Played through with the whole band."
            action = "Something changed since you rehearsed it. Play it through again."
    elif approved and state != "complete":
        warnings.append("This was done before, but it is not complete any more.")
    if state == "complete":
        if approved == print_:
            state, action = "approved", ""
        else:
            state, again = "needs_listen", bool(approved)
            if again and key != "rehearsed":
                action = f"Something changed since this was marked as done. {action}"
    return Piece(key=key, title=TITLES[key], state=state, check_again=again,
                 fingerprint=print_, summary=summary,
                 blocked_by=found.blocked_by, warnings=warnings,
                 next_action=action, outputs=found.outputs)


# ── the rules, one per piece ─────────────────────────────────────────────
def _facts(song: Song) -> _Found:
    sections = [{"name": s.name, "bar": s.bar, "beat": s.beat}
                for s in sorted(song.sections, key=lambda s: s.position)]
    real_sections = not _default_sections(song)
    found = _Found(
        "missing", "", "",
        # `notes`, and the note on each section, are left out on purpose: fixing
        # a comment must not send four people back to listen to seven pieces.
        fields={**_tempo_fields(song), "key": song.key.strip(), "bars": song.bars,
                "count_in_bars": song.count_in_bars, "sections": sections,
                # Only when set, so approvals given before the field existed still stand.
                **({"tuning": song.tuning} if song.tuning else {})},
        outputs=_outputs(song, [(song.source_path(), "Original recording")]),
    )
    tempo = f"{song.bpm:g} BPM in {song.time_signature[0]}/{song.time_signature[1]}"
    named = f", {len(sections)} sections" if real_sections else ""
    in_key = f", key {song.key.strip()}" if song.key.strip() else ""
    if song.tuning:
        steps = abs(song.tuning) / 2
        much = "half a step" if steps == 0.5 else f"{steps:g} step{'s' if steps > 1 else ''}"
        in_key += f", tuned {much} {'down' if song.tuning < 0 else 'up'}"
    if song.bars > 0:
        found.state = "complete"
        found.summary = f"{tempo}{in_key}, {song.bars} bars{named}."
        found.next_action = "Check the tempo, the length and the sections, then mark it as done."
        if not real_sections:
            found.warnings.append("The sections (intro, verse, chorus) are not marked yet.")
    elif (song.bpm != DEFAULT_BPM or song.tempo_changes or song.key.strip()
          or song.tuning or real_sections or song.time_signature != (4, 4)):
        found.state = "in_progress"
        found.summary = f"{tempo}{in_key}{named}. The length is not set."
        found.next_action = "Count how many bars the band plays and fill that in."
    else:
        # Some songs really are at 120, and the file cannot say which.
        found.summary = f"{tempo}, which may only be the starting value."
        found.next_action = "Check the tempo and fill in how many bars the band plays."
    return found


def _drums(song: Song) -> _Found:
    midi = _files(song, "midi", {".mid", ".midi"})
    raw = song.drum_midi_path("raw")
    best = song.best_drum_midi()
    others = [p for p in midi if p.name != "gx100.mid"]
    known = {song.drum_midi_path(variant): label
             for variant, label in VARIANT_LABELS.items()}
    # One MIDI file is the one to take away; the earlier steps go last and say what they are.
    earlier = [(path, f"Working file: {label.removeprefix('Drum part, ')}")
               for path, label in known.items() if path != best]
    found = _Found(
        "missing", "No drum part yet.", "",
        fields={
            "origin": song.drums_origin, "kit": song.drum_kit, "map": song.drum_map,
            "subdivision": song.drum_subdivision,
            "cymbal_subdivision": song.drum_cymbal_subdivision,
            "backbeat_velocity": song.drum_backbeat_velocity,
            "accents": song.drum_accents, "downbeat_boost": song.drum_downbeat_boost,
            "additions": [[a.bar, a.beat, a.instrument, a.velocity]
                          for a in song.drum_additions],
            "removals": [[r.bar, r.beat, r.instrument] for r in song.drum_removals],
            # How a section is *played* is drums; where it starts is facts.
            "sections": [[s.bar, s.beat, s.backbeat, s.hats, s.voicing]
                         for s in sorted(song.sections, key=lambda s: s.position)
                         if s.backbeat or s.hats or s.voicing],
        },
        outputs=_outputs(song, [
            (song.path("qa", "candidate.wav"), "New drums, to listen to"),
            (song.path("qa", "in-context.wav"), "New drums in the mix"),
            (best, "Drum MIDI to use in Reaper"),
            *((path, f"MIDI file {path.name}") for path in others if path not in known),
            (song.stem_path("drums"), "Drums from the recording"),
            (song.stem_path("no_drums"), "The recording without drums"),
            *((path, f"From the recording: {path.stem}")
              for path in _files(song, "stems/parts", AUDIO)),
            (song.path("practice", "no_drums-aligned.wav"),
             "The band without drums, moved onto the click"),
            (song.path("qa", "missing-hits.md"), "Hits that may be missing"),
            (song.path("qa", "review.md"), "Review notes"),
            *earlier,
        ]),
    )
    if best.is_file():
        found.files = {"part": best}
        broken = _midi_problem(best)
        if broken:
            return _unreadable(found, broken, "Upload the drum MIDI again.")
        found.state = "complete"
        variant = next(v for v in DRUM_VARIANT_ORDER if song.drum_midi_path(v) == best)
        found.summary = f"{VARIANT_LABELS[variant]}."
        found.next_action = "Listen to the drums, note what is wrong, then mark it as done."
        if song.drums_origin == "extracted" and variant != "restored":
            found.warnings.append(
                "This drum part has not been through the final corrections yet.")
        found.warnings += _behind(song, best, "The drum part")
        if silent := _silent_sections(song):
            found.warnings.append(f"Nothing is played yet in {_and(silent)}.")
    elif raw.is_file():
        found.state, found.files = "in_progress", {"part": raw}
        found.summary = "There is a first take, not on the grid yet."
        found.next_action = "Put the first take on the grid, then listen to it."
        broken = _midi_problem(raw)
        if broken:
            found.warnings.append(broken)
    elif others:
        found.state, found.files = "in_progress", {p.name: p for p in others}
        found.summary = "There is a MIDI file, but not the drum part for the show."
        found.next_action = "Check the MIDI file and save it as the song's drum part."
        found.warnings += filter(None, map(_midi_problem, others))
    elif song.drums_origin == "extracted":
        found.next_action = "Get the drum part out of the recording."
        if song.stem_path("drums"):
            found.summary = "The drums are separated, but the part is not written out."
            found.next_action = "Turn the separated drums into a drum part."
    else:
        found.next_action = "Write the drum part, or upload one as a MIDI file."
    return found


def studio_recording(song: Song) -> str:
    """How the drum part played on the studio kit stands: "current", "old" (the part changed
    since), "none", or "" for a song with no part to record."""
    if song.drums_origin in ("backing-track", "a-cappella"):
        return ""
    part = song.best_drum_midi()
    if not part.is_file():
        return ""
    recording = song.path("qa", "candidate.wav")
    if not recording.is_file():
        return "none"
    return "old" if recording.stat().st_mtime < part.stat().st_mtime else "current"


def _silent_sections(song: Song) -> list[str]:
    """Sections of a part written hit by hit that nobody has got to. A part from a file or a
    recording is not judged: there a silent section may be how the song goes."""
    if song.drums_origin != "programmed" or not song.drum_additions or not song.sections:
        return []
    try:
        stamps = provenance.read_stamps(song)
        step = stamps.get("midi/drums-consolidated.mid", {}).get("step")
    except (OSError, ValueError, AttributeError, yaml.YAMLError):
        return []
    if step != "drums from scratch":
        return []
    ordered = sorted(song.sections, key=lambda s: s.position)
    played = set()
    for hit in song.drum_additions:
        before = [i for i, s in enumerate(ordered) if s.position <= (hit.bar, hit.beat)]
        played.add(before[-1] if before else -1)
    return list(dict.fromkeys(s.name for i, s in enumerate(ordered)
                              if i not in played and not s.hats and not s.backbeat))


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _backing(song: Song) -> _Found:
    base = inside(song, song.backing_track_path())
    final = inside(song, song.final_mix_path())
    apart = (base, final, song.own_count_in_path())
    mixes = [p for p in _files(song, "render", AUDIO)
             if p not in apart and p.name not in ("sticks.wav", "click.wav")]
    has_drums = "drums" in applicable(song)
    stems = [(path, f"From the recording: {path.stem}")
             for path in _files(song, "stems", AUDIO)
             if not (has_drums and path.stem in ("drums", "no_drums"))]
    found = _Found(
        "missing", "No backing track yet.", "Mix the backing track and upload it.",
        # The base is audio at one tempo. With no drums piece in between (a
        # finished base), this is the only thing that notices the tempo moving.
        fields={"origin": song.drums_origin, **_tempo_fields(song)},
        outputs=_outputs(song, [
            (base, "Backing track"),
            (final, "Final mix for the gig, with the count-in"),
            *((path, f"Mix {path.name}") for path in mixes),
            (song.source_path(), "Original recording"),
            *((path, f"Practice: {path.stem}")
              for path in _files(song, "practice", AUDIO)),
            *stems,
            *((path, f"Reaper project {path.name}")
              for path in _files(song, "reaper", {".rpp"})),
        ]),
    )
    if base is not None:
        found.files = {"base": base}
        broken, seconds = _audio(base)
        if broken:
            return _unreadable(found, broken, "Upload the backing track again.")
        found.state = "complete"
        found.summary = f"{base.name}{_clock(seconds)}."
        found.next_action = "Listen to the backing track from start to end, then mark it as done."
        if seconds and song.bars:
            timeline = song.timeline()
            wanted = timeline.bar_beat_to_seconds(song.bars + 1, 1.0)
            if seconds < wanted - timeline.bar_length_seconds(song.bars):
                found.warnings.append(
                    f"It is shorter than the {song.bars} bars of the song"
                    f"{_clock(wanted)}. One of the two is wrong.")
        return found
    if song.backing_track:
        found.warnings.append(f"The finished mix “{song.backing_track}” is not here yet.")
        found.next_action = f"Upload the finished mix “{song.backing_track}”."
    if mixes:
        found.state, found.files = "in_progress", {p.name: p for p in mixes}
        found.summary = f"There is a mix ({mixes[0].name}), but it is not chosen yet."
        found.next_action = "Listen to the mix and choose it as the backing track."
        found.warnings += filter(None, (_audio(p)[0] for p in mixes))
    return found


def _count_in(song: Song) -> _Found:
    guide = song.path("render", "sticks.wav")
    own = inside(song, song.own_count_in_path())
    sticks = own or guide
    bars = song.count_in_bars
    counted = f"{bars} bar{'' if bars == 1 else 's'}"
    found = _Found(
        "missing", f"No count-in yet. It should be {counted}.",
        "Make the count-in.",
        fields={"bars": bars},
        outputs=_outputs(song, [(own, "Your own count-in"),
                                (guide, "Sticks, the guide" if own else "Count-in"),
                                (song.path("render", "click.wav"), "Click track")]),
    )
    if bars == 0:
        found.state = "complete"
        found.summary = "This song starts without a count-in."
        found.next_action = "Check that everybody knows how it starts, then mark it as done."
        if sticks.is_file():
            found.warnings.append("There is still a count-in file from before. It is not used.")
    elif sticks.is_file():
        found.files = {"sticks": sticks}
        broken, seconds = _audio(sticks)
        if broken:
            return _unreadable(found, broken, "Make the count-in again.")
        found.state = "complete"
        if own:       # a voice may start late, or ring on into the song: its length says nothing
            found.summary = f"Your own count-in over {counted}{_clock(seconds)}."
            found.next_action = "Listen to it with the start of the song, then mark it as done."
            return found
        found.summary = f"{counted} of sticks{_clock(seconds)}."
        found.next_action = "Listen to the count-in and check it is the right speed."
        wanted = song.timeline().count_in_seconds
        # Rendered sticks carry a 0.15 s tail; half a second is past any of that.
        if seconds is not None and abs(seconds - wanted) > 0.5:
            found.warnings.append(
                f"The count-in lasts {seconds:.1f} seconds, but {counted} at this "
                f"tempo take {wanted:.1f}. It was probably made at another tempo.")
    return found


def wordless(song: Song) -> bool:
    """Somebody said there are no words, and no timed ones are here to say otherwise."""
    return song.no_words and not any(_cues(song, inside(song, song.lyrics_path())))


def title_only(song: Song) -> bool:
    """A title card is all this song puts on the screen."""
    return song.drums_origin == "a-cappella" or wordless(song)


def _lyrics(song: Song) -> _Found:
    path = inside(song, song.lyrics_path())
    drafts = [p for p in _files(song, "", {".srt", ".vtt", ".lrc", ".md"})
              if p.name.startswith("lyrics.draft.")]
    cues, broken = _cues(song, path)
    alternatives = [p for name in song.LYRICS_CANDIDATES
                    if (p := song.path(name)) != path and p.is_file()
                    and _cues(song, p)[0]]
    base = inside(song, song.backing_track_path())
    has_audio = bool(base or song.source_path() or song.stem_path("vocals"))
    words = inside(song, song.path("lyrics.txt"))
    waiting = untimed_words(cues, _text(words)) if words else []
    found = _Found(
        "missing", "No lyrics yet.", "Write the words and time them to the song.",
        # Cues are in seconds from the first count-in click, so the count-in
        # and the tempo place every one of them.
        fields={"count_in_bars": song.count_in_bars, **_tempo_fields(song)},
        outputs=_outputs(song, [
            (path if cues or broken else None, "Lyrics"),
            *((p, "Lyrics draft, not checked") for p in drafts if not cues),
            *((p, f"Other lyrics file {p.name}") for p in alternatives),
            (words if waiting else None, "The words, not timed yet"),
            (song.stem_path("vocals"), "Vocals from the recording"),
            (song.path("practice", "original-aligned.wav"), "Original recording, on the click"),
        ]),
    )
    if path is not None and (cues or broken):
        found.files = {"lyrics": path}
    elif drafts or alternatives:
        found.files = {p.name: p for p in drafts + alternatives}

    leftovers = sum(line.strip().lower() in LEFTOVERS for cue in cues for line in cue.lines)
    if broken:
        _unreadable(found, broken, "Open the lyrics and fix them, or upload them again.")
    elif cues and leftovers:
        found.state = "in_progress"
        found.summary = f"{len(cues)} lines, some still example text."
        found.next_action = "Replace the example lines with the real words."
    elif cues and waiting:
        found.state = "in_progress"
        found.summary = f"{_lines(len(cues))} timed, {len(waiting)} still to time."
        found.next_action = "Time the rest of the words."
    elif cues:
        found.state = "complete"
        found.summary = f"{len(cues)} timed line{'' if len(cues) == 1 else 's'}."
        found.next_action = "Watch the words against the song, then mark it as done."
        if path.name == "lyrics.srt" and any(
                [c.text for c in cues] == [c.text for c in _cues(song, p)[0]] for p in drafts):
            found.summary += " The computer wrote them, and nobody has corrected them yet."
            found.next_action = "Listen and correct the words, then mark it as done."
        length = _audio(base)[1] if base else None
        if length is not None:
            length += song.timeline().count_in_seconds
        problems = lyric_files.problems(cues, duration=length)
        found.warnings += [f"{text[0].upper()}{text[1:]}." for text in problems[:3]]
        if len(problems) > 3:
            found.warnings.append(f"And {len(problems) - 3} more like these.")
        if base is None:
            found.warnings.append(
                "There is no backing track yet, so the timing may still move.")
    elif drafts or alternatives:
        found.state = "in_progress"
        found.summary = "There is a draft, not checked by anybody."
        found.next_action = "Correct the words and the timing in the draft."
        found.warnings += filter(None, (_cues(song, p)[1] for p in drafts))
    elif waiting:
        found.state = "in_progress"
        found.summary = f"The words are here, {_lines(len(waiting))}, not timed yet."
        found.next_action = "Time the words to the song."
    if wordless(song):
        found.state, found.files = "complete", {}
        found.fields = {"no_words": True}
        found.summary = "This song has no words."
        found.next_action = "Check that nobody sings in this song, then mark it as done."
        return found
    if path is not None and path.suffix != ".md" and not cues and not broken:
        found.warnings.append(f"{path.name} is empty.")
    if found.state != "complete" and not has_audio:
        found.blocked_by = ["There is no recording of this song to time the words to."]
        found.next_action = "Upload a recording of the song first."
    return found


def _video(song: Song) -> _Found:
    unsung = title_only(song)
    artifacts = song_artifacts(song)
    card = inside(song, existing_card(song))
    screen = inside(song, artifacts.get("screen" if unsung else "video"))
    subtitles = song.path("video", f"{song.slug}.ass")
    listed = [p for p in (screen, card) if p is not None]
    found = _Found(
        "missing",
        "No title card yet." if unsung else "No video yet.",
        "Make the title card." if unsung else "Make the video from the lyrics.",
        fields={"title": song.title, "style": song.video_style},
        outputs=_outputs(song, [
            (screen, "Title card" if screen == card else "Video"),
            (card if card != screen else None, "Title card"),
            *((path, path.name) for path in _files(song, "video", KINDS)
              if path not in listed and KINDS[path.suffix.lower()] in ("video", "image")),
        ]),
    )
    if screen is not None:
        found.files = {"screen": screen}
        broken = _picture_problem(screen)
        if broken:
            return _unreadable(found, broken, "Make it again, or upload it again.")
        found.state = "complete"
        clip = screen != card  # a song that had words once may still have its video
        found.summary = "The video is ready." if clip else "The title card is ready."
        found.next_action = ("Look at the title card, then mark it as done." if not clip
                             else "Watch the video with the song, then mark it as done.")
        if not unsung:
            if not _cues(song, inside(song, song.lyrics_path()))[0]:
                found.warnings.append(
                    "The song has no timed lyrics, so the video cannot show them.")
            found.warnings += _behind(song, screen, "The video")
    elif card is not None:
        found.state, found.files = "in_progress", {"card": card}
        found.summary = "There is a title card, but no video with the words."
    elif subtitles.is_file():
        found.state, found.files = "in_progress", {"subtitles": subtitles}
        found.summary = "The words are laid out, but the video is not made."
        found.next_action = "Make the video."
    return found


def _pedal(song: Song) -> _Found:
    midi = song.path("midi", "gx100.mid")
    count = len(song.patch_changes)
    changes = f"{count} pedal change{'' if count == 1 else 's'}"
    found = _Found(
        "missing", "No pedal changes yet.",
        "List which pedal sound goes with which part of the song.",
        fields={"channel": song.gx100_channel,
                "changes": sorted([c.bar, c.memory] for c in song.patch_changes),
                **({"not_needed": True} if song.gx100_not_needed else {})},
        outputs=_outputs(song, [(midi, "Pedal changes")]),
    )
    if song.gx100_not_needed and not count:
        found.state = "complete"
        found.summary = "This song needs no pedal changes."
        found.next_action = ("Check that one sound is right for the whole song, "
                             "then mark it as done.")
        if midi.is_file():
            found.warnings.append("There is still a pedal changes file from before.")
    elif midi.is_file():
        found.files = {"changes": midi}
        broken = _midi_problem(midi)
        if broken:
            return _unreadable(found, broken, "Make the pedal changes file again.")
        found.state = "complete"
        found.summary = f"{changes}, ready to send." if count else "Pedal changes file."
        found.next_action = "Try the changes on the pedal, then mark it as done."
        if not count:
            found.warnings.append("The song itself lists no pedal changes.")
        found.warnings += _behind(song, midi, "The pedal changes file")
    elif count:
        found.state = "in_progress"
        found.summary = f"{changes} listed, but the pedal cannot follow them yet."
        found.next_action = "Make the pedal changes file."
    return found


def _rehearsed(song: Song) -> _Found:
    return _Found("missing", "Not played through with the band yet.",
                  "Play it through with the band, then tick it off.")


RULES: dict[str, Callable[[Song], _Found]] = {
    "facts": _facts, "drums": _drums, "backing": _backing, "count_in": _count_in,
    "lyrics": _lyrics, "video": _video, "pedal": _pedal, "rehearsed": _rehearsed,
}


# ── helpers ──────────────────────────────────────────────────────────────
def untimed_words(cues: list, text: str) -> list[str]:
    """The lines of `lyrics.txt` that come after the timed ones, which is how far somebody got.

    Compared word by word, because the lines may have been split differently since. Words that
    do not start like the timed ones are another version of the text, and nothing is guessed."""
    timed = " ".join(cue.text for cue in cues).split()
    out: list[str] = []
    for line in text.lstrip("\ufeff").splitlines():
        words = line.split()
        here, timed = timed[:len(words)], timed[len(words):]
        if here != words[:len(here)]:
            return []
        if rest := " ".join(words[len(here):]):
            out.append(rest)
    return [] if timed else out


def _lines(count: int) -> str:
    return f"{count} line{'' if count == 1 else 's'}"


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig") if path.stat().st_size <= MAX_READ else ""
    except (OSError, ValueError):
        return ""


def _unreadable(found: _Found, problem: str, action: str) -> _Found:
    found.state, found.next_action = "in_progress", action
    found.summary = "There is a file, but it cannot be used."
    found.warnings.append(problem)
    return found


def _tempo_fields(song: Song) -> dict:
    return {
        "bpm": song.bpm, "time_signature": list(song.time_signature),
        "tempo_changes": [change.to_dict() for change in
                          sorted(song.tempo_changes, key=lambda c: c.bar)],
    }


def _default_sections(song: Song) -> bool:
    """No sections, or only the one `rambass new` writes."""
    if len(song.sections) != 1:
        return not song.sections
    only = song.sections[0]
    return only.position == (1, 1.0) and not (only.backbeat or only.voicing or only.hats)


def inside(song: Song, path: Path | None) -> Path | None:
    """*path*, unless the manifest named something outside the song folder."""
    if path is None or not path.is_file():
        return None
    return path if path.resolve().is_relative_to(song.dir.resolve()) else None


def _files(song: Song, folder: str, suffixes) -> list[Path]:
    try:
        return sorted(p for p in song.path(folder).iterdir()
                      if p.suffix.lower() in suffixes and p.is_file()
                      and not p.name.startswith("."))
    except OSError:
        return []


def _outputs(song: Song, items) -> list[dict]:
    out: dict[str, dict] = {}
    for path, label in items:
        if (path := inside(song, path)) is None:
            continue
        relative = path.relative_to(song.dir).as_posix()
        out.setdefault(relative, {
            "path": relative, "kind": KINDS.get(path.suffix.lower(), "data"),
            "label": label,
        })
    return list(out.values())


def _clock(seconds: float | None) -> str:
    if seconds is None:
        return ""
    whole = round(seconds)
    return f" ({whole // 60}:{whole % 60:02d})"


def _cues(song: Song, path: Path | None) -> tuple[list, str]:
    """``(real cues, what is wrong)``. Untouched template text is no cues."""
    if path is None:
        return [], ""
    try:
        if path.stat().st_size > MAX_READ:
            return [], f"{path.name} is too big to be lyrics."
        if path.suffix.lower() != ".md":
            cues = _remember(path, "cues", lyric_files.load)
            return (cues if any(cue.text.strip() for cue in cues) else []), ""
        text = path.read_text(encoding="utf-8-sig")
        marks = parse_lyrics(text)
        written = {line.strip().lower() for cue in marks for line in cue.lines}
        if not written - TEMPLATE_LINES:
            return [], ""
        timeline = song.timeline()
        # `total_bars` guesses when the length is not set, and a guess must not
        # make the last line of the song disappear.
        last = max(song.total_bars(), marks[-1].bar)
        end = timeline.audio_time(last + 1, 1.0)
        return lyric_files.from_bar_cues(text, timeline, end_seconds=end), ""
    except (OSError, ValueError):
        return [], f"{path.name} cannot be read. Something in it is broken."


def _behind(song: Song, path: Path, what: str) -> list[str]:
    """Whether *path* was made before something it is made from changed.

    The same stamps ``rambass stale`` reads, minus its third reason: a new
    version of the code. That is news for whoever runs the tools; here every
    deploy would put a warning on every song.
    """
    try:
        stamps = provenance.read_stamps(song)
        moved = _moved(song, path.relative_to(song.dir).as_posix(), stamps)
    except (OSError, ValueError, TypeError, AttributeError, RecursionError, yaml.YAMLError):
        return [f"{what} may be out of date: the record of how it was made is broken."]
    if not moved:
        return []
    return [f"{what} was made before the last changes to {_listed(sorted(moved))}, "
            f"so it needs making again."]


_FIELD_WORDS = {
    "tempo": "the tempo", "bars": "the length", "count_in": "the count-in",
    "sections": "the sections", "drums": "the drum settings",
    "gx100": "the pedal changes", "video": "the video settings",
}


def _moved(song: Song, artifact: str, stamps: dict, seen: set[str] | None = None) -> set[str]:
    seen = set() if seen is None else seen
    if artifact in seen:
        return set()
    seen.add(artifact)
    step = provenance.step_for(artifact, slug=song.slug)
    stamp = stamps.get(artifact)
    if step is None or not stamp:
        return set()
    out: set[str] = set()
    was = stamp.get("manifest")
    if isinstance(was, dict):
        for name in provenance.fields_moved(was, provenance.manifest_hashes(song, step.fields)):
            out.add(_FIELD_WORDS.get(name.split("/")[0], name))
    for name, before in (stamp.get("inputs") or {}).items():
        # An input that is not here says nothing: stems stay on the PC.
        path = inside(song, song.path(name))
        now = _cached(path, "sampled", provenance.fingerprint) if path else ""
        if now and now != before and before not in _other_line_ends(path):
            out.add("the lyrics" if name.startswith("lyrics") else
                    "the recording" if name.startswith("stems/") else "earlier steps")
        out |= _moved(song, name, stamps, seen)
    return out


def _other_line_ends(path: Path) -> list[str]:
    """What `provenance.fingerprint` says of a text file with LF and with CRLF. The stamps are
    made on Windows and `rambass push` sends LF, which is not a change anybody made."""
    if path.suffix.lower() not in TEXT or path.stat().st_size > provenance.FULL_HASH_LIMIT:
        return []

    def compute(path: Path) -> list[str]:
        unix = path.read_bytes().replace(b"\r\n", b"\n")
        return [hashlib.sha256(str(len(data)).encode() + data).hexdigest()[:16]
                for data in (unix, unix.replace(b"\n", b"\r\n"))]

    return _remember(path, "line ends", compute)


def _listed(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


# ── is this file whole? ──────────────────────────────────────────────────
def _checked(path: Path, kind: str, check: Callable[[Path], object]) -> object:
    """Run a header check once per version of the file, turning any failure to read into one
    sentence."""
    try:
        if path.stat().st_size == 0:
            return f"{path.name} is empty."
        return _remember(path, kind, check)
    except (OSError, struct.error):
        return f"{path.name} cannot be read right now."


def _incomplete(path: Path) -> str:
    return f"{path.name} is damaged or only partly uploaded."


def _audio(path: Path) -> tuple[str, float | None]:
    """``(problem, seconds)``. Seconds only for WAV: this has no decoder."""
    result = _checked(path, "audio", _wav_seconds if path.suffix.lower() == ".wav"
                      else lambda _: None)
    return (result, None) if isinstance(result, str) else ("", result)


def _wav_seconds(path: Path) -> str | float | None:
    size = path.stat().st_size
    with path.open("rb") as handle:
        head = handle.read(12)
        if head[:4] not in (b"RIFF", b"RF64", b"BW64") or head[8:12] != b"WAVE":
            return _incomplete(path)
        rate = 0
        for _part in range(MAX_PARTS):
            if len(chunk := handle.read(8)) < 8:
                break
            name, length = chunk[:4], struct.unpack("<I", chunk[4:])[0]
            here = handle.tell()
            if name == b"fmt ":
                rate = struct.unpack("<I", handle.read(12)[8:12])[0]
            elif name == b"data":
                left = size - here
                # RF64 keeps the real length elsewhere, and a WAV written down a
                # pipe never learns it. Both say "all ones".
                if length == 0xFFFFFFFF:
                    length = left
                if length > left or left == 0:
                    return _incomplete(path)
                return length / rate if rate else None
            handle.seek(here + length + (length & 1))
    return _incomplete(path)


def _midi_problem(path: Path) -> str:
    def check(path: Path) -> str:
        if path.stat().st_size > MAX_READ:
            return f"{path.name} is too big to be a MIDI file."
        data = path.read_bytes()
        if data[:4] != b"MThd":
            return _incomplete(path)
        at = parts = tracks = 0
        while at < len(data):
            parts += 1
            if len(data) - at < 8 or parts > MAX_PARTS:
                return _incomplete(path)
            tracks += data[at:at + 4] == b"MTrk"
            at += 8 + struct.unpack(">I", data[at + 4:at + 8])[0]
        return "" if at == len(data) and tracks else _incomplete(path)

    return str(_checked(path, "midi", check))


def _picture_problem(path: Path) -> str:
    def check(path: Path) -> str:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if path.suffix.lower() == ".png":
                whole = handle.read(8) == b"\x89PNG\r\n\x1a\n"
                handle.seek(max(0, size - 12))
                return "" if whole and b"IEND" in handle.read() else _incomplete(path)
            # MP4: the index (moov) is what a cut-off upload or render lacks.
            at, parts, seen = 0, 0, set()
            while at + 8 <= size:
                handle.seek(at)
                length, name = struct.unpack(">I4s", handle.read(8))
                if length == 1:
                    length = struct.unpack(">Q", handle.read(8))[0]
                elif length == 0:
                    length = size - at
                parts += 1
                if length < 8 or at + length > size or parts > MAX_PARTS:
                    return _incomplete(path)
                if name in (b"ftyp", b"moov"):
                    seen.add(name)
                at += length
            return "" if {b"ftyp", b"moov"} <= seen else _incomplete(path)

    return str(_checked(path, "picture", check))


# ── fingerprints ─────────────────────────────────────────────────────────
#: ``{(path, size, mtime_ns, kind): what was found}``. A song folder is a few hundred MB
#: and the set list asks about all of it on every page load.
_HASHES: dict[tuple, Any] = {}
_HASHES_LIMIT = 10_000


def _cached(path: Path, kind: str, compute: Callable[[Path], str]) -> str:
    """*compute* over a file, once per version of it. ``""`` if it is not there."""
    try:
        return _remember(path, kind, compute)
    except OSError:
        return ""


def _remember(path: Path, kind: str, compute: Callable[[Path], Any]) -> Any:
    """*compute* over a file, once per version of it. Its errors go through, and the caller
    must not change what it gets."""
    before = path.stat()
    key = (str(path), before.st_size, before.st_mtime_ns, kind)
    known = _HASHES.get(key, _HASHES)
    if known is not _HASHES:
        return known
    value = compute(path)
    after = path.stat()
    # Written to while it was being read: the answer belongs to no version.
    if (after.st_size, after.st_mtime_ns) == key[1:3]:
        if len(_HASHES) >= _HASHES_LIMIT:
            _HASHES.clear()
        _HASHES[key] = value
    return value


def _sha256(path: Path) -> str:
    def compute(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while block := handle.read(1 << 20):
                digest.update(block)
        return digest.hexdigest()

    return _cached(path, "sha256", compute)


def _canonical(value):
    """The same value however YAML happened to spell it: 60, 60.0, CRLF, tuple."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return format(float(value), ".10g")
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    return str(value).replace("\r\n", "\n").replace("\r", "\n")


def _digest(value: dict) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
