"""Reading and writing drum MIDI, with a proper tempo map baked in.

A backing-track MIDI file has to carry its own tempo map: it is what makes the
file drop into Reaper at the right length, and it is what a drum VST needs in
order to place the hits on the grid you quantised them to.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, replace
from pathlib import Path

import mido

from .drummap import GENERAL_MIDI, GM_DEGRADES_TO, DrumMap
from .timeline import TempoChange, Timeline

TICKS_PER_BEAT = 960
#: Drum notes have no meaningful length; a 32nd is long enough for every VST.
HIT_TICKS = TICKS_PER_BEAT // 8

#: A choked cymbal on a kit with no note of its own for it (General MIDI has
#: none) is the cymbal's note, then aftertouch on that note, as an e-drum kit
#: sends when the cymbal is grabbed. Seconds after the hit. Measured on
#: EZdrummer 3, EZX2_HardRock: grabbed at 0.1 s the crash was never heard (it
#: swells in, and under a kick it added under 1 dB); at 0.3 s it sounds as a
#: ringing crash until then and is gone by 0.5-0.8 s. **The aftertouch has to be
#: let go**, or the next hit on that cymbal comes out 11 dB quiet.
CHOKE_S = 0.30
CHOKE_RELEASE_S = 0.35
#: Reading a file, aftertouch this long after a hit still chokes that hit.
CHOKE_READ_S = 1.0
_CHOKED = {ringing: choked for choked, ringing in GM_DEGRADES_TO.items()}


@dataclass(frozen=True)
class Hit:
    """One drum stroke.

    ``time`` is seconds from the *musical* zero (bar 1 beat 1), so negative
    values are legal and mean "in the count-in".
    """

    instrument: str
    time: float
    velocity: int = 100

    def moved_to(self, time: float) -> Hit:
        return replace(self, time=time)

    def with_velocity(self, velocity: int) -> Hit:
        return replace(self, velocity=max(1, min(127, int(velocity))))


@dataclass
class DrumPerformance:
    """A list of hits plus the tempo map they belong to."""

    hits: list[Hit]
    timeline: Timeline
    name: str = "Drums"

    def sorted_hits(self) -> list[Hit]:
        return sorted(self.hits, key=lambda h: (h.time, h.instrument))

    def instruments(self) -> list[str]:
        return sorted({h.instrument for h in self.hits})

    def count(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for hit in self.hits:
            out[hit.instrument] = out.get(hit.instrument, 0) + 1
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))

    def duration(self) -> float:
        return max((h.time for h in self.hits), default=0.0)


#: Tempos closer than this are the same tempo: MIDI keeps one as whole microseconds a beat.
SAME_TEMPO = 1e-5
#: Up to here a different tempo is the same one written more or less precisely (116.03 as 116),
#: and a take keeps its bars and beats. Further apart, the tempo was wrong: the hits stay at the
#: seconds they were played.
ROUNDED_TEMPO = 0.005


def follows_tempo(performance: DrumPerformance, timeline: Timeline) -> bool:
    """Was this written at a tempo a hair from the song's, so that its hits have to move?"""
    last = max((hit.time for hit in performance.hits), default=0.0)
    if last <= 0:
        return False
    moved = timeline.quarters_to_seconds(performance.timeline.seconds_to_quarters(last))
    return SAME_TEMPO < abs(moved / last - 1) <= ROUNDED_TEMPO


def on_timeline(performance: DrumPerformance, timeline: Timeline) -> DrumPerformance:
    """The part on the song's grid. A take written at 116.03 and read by the seconds at 116 sits
    ever further off it, 80 ms after 147 bars, so there the bars and beats are what is kept."""
    hits = performance.hits
    if follows_tempo(performance, timeline):
        was = performance.timeline
        hits = [hit.moved_to(timeline.quarters_to_seconds(was.seconds_to_quarters(hit.time)))
                for hit in hits]
    return DrumPerformance(list(hits), timeline, performance.name)


def settle(part: DrumPerformance, take: DrumPerformance,
           steps: tuple[int, ...] = (4,)) -> DrumPerformance:
    """Move onto their beats the hits of `part` that are still where `take` has them by the
    seconds, when the take was written at a tempo a hair from the song's.

    Only those: what is on the grid already (`steps` to a beat) stays, so no vote is run again
    and no bar somebody has corrected changes under them. `take` is the quantised file as it is
    on disk, with its own tempo."""
    timeline = part.timeline
    if not follows_tempo(take, timeline):
        return part
    played: dict[str, list[float]] = {}
    for hit in take.hits:
        played.setdefault(hit.instrument, []).append(hit.time)
    def on_grid(time: float) -> bool:
        beat = timeline.seconds_to_bar_beat(time)[1]
        return any(abs(beat * step - round(beat * step)) < 0.01 for step in steps)

    hits, moved = [], []
    for hit in part.hits:
        if not on_grid(hit.time) and any(abs(hit.time - time) < 0.0015
                                         for time in played.get(hit.instrument, ())):
            moved.append(hit.moved_to(
                timeline.quarters_to_seconds(take.timeline.seconds_to_quarters(hit.time))))
        else:
            hits.append(hit)
    # A downbeat that had drifted into the bar before may land on one that is there already.
    hits += [hit for hit in moved if not any(
        other.instrument == hit.instrument and abs(other.time - hit.time) <= 0.030
        for other in hits)]
    hits.sort(key=lambda hit: (hit.time, hit.instrument))
    return DrumPerformance(hits, timeline, part.name)


def write_drum_midi(
    path: str | Path,
    performance: DrumPerformance,
    drum_map: DrumMap = GENERAL_MIDI,
    *,
    ticks_per_beat: int = TICKS_PER_BEAT,
) -> Path:
    """Write a type-1 MIDI file: tempo map on track 0, drums on track 1."""
    midi = mido.MidiFile(type=1, ticks_per_beat=ticks_per_beat)
    timeline = performance.timeline

    tempo_track = mido.MidiTrack()
    tempo_track.name = "Tempo"
    midi.tracks.append(tempo_track)
    last_tick = 0
    for quarters, bpm, sig in timeline.as_midi_tempo_map():
        tick = int(round(float(quarters) * ticks_per_beat))
        tempo_track.append(
            mido.MetaMessage(
                "time_signature",
                numerator=sig[0],
                denominator=sig[1],
                time=tick - last_tick,
            )
        )
        tempo_track.append(
            mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0)
        )
        last_tick = tick

    drum_track = mido.MidiTrack()
    drum_track.name = performance.name
    midi.tracks.append(drum_track)

    channel = drum_map.midi_channel_index
    def tick_at(seconds: float) -> int:
        return max(0, int(round(timeline.seconds_to_quarters(seconds) * ticks_per_beat)))

    events: list[tuple[int, int, str, int]] = []  # (tick, note, kind, velocity or pressure)
    ons: dict[int, list[int]] = {}
    chokes: list[tuple[float, int, int]] = []  # (seconds, tick, note)
    ringing: set[tuple[int, int]] = set()
    for hit in performance.sorted_hits():
        tick = tick_at(hit.time)
        note = drum_map.note_for(hit.instrument)
        events.append((tick, note, "on", hit.velocity))
        events.append((tick + HIT_TICKS, note, "off", 0))
        ons.setdefault(note, []).append(tick)
        if hit.instrument in GM_DEGRADES_TO and hit.instrument not in drum_map.notes:
            chokes.append((hit.time, tick, note))
        else:
            ringing.add((tick, note))

    for seconds, tick, note in chokes:
        if (tick, note) in ringing:
            continue  # one note cannot be both, and the ringing one wins
        later = [on for on in ons[note] if on > tick]
        release = tick_at(seconds + CHOKE_RELEASE_S)
        if later:
            release = min(release, min(later) - 1)
        grab = min(tick_at(seconds + CHOKE_S), release - 1)
        if grab > tick:
            events.append((grab, note, "touch", 127))
            events.append((release, note, "touch", 0))

    events.sort(key=lambda e: (e[0], e[2] == "on"))  # note-offs first at a tie
    cursor = 0
    for tick, note, kind, velocity in events:
        delta = tick - cursor
        if kind == "touch":
            message = mido.Message("polytouch", note=note, value=velocity,
                                   channel=channel, time=delta)
        else:
            message = mido.Message("note_on" if kind == "on" else "note_off", note=note,
                                   velocity=velocity, channel=channel, time=delta)
        drum_track.append(message)
        cursor = tick

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    midi.save(str(path))
    return path


def split_by_drum(path: str | Path, drum_map: DrumMap = GENERAL_MIDI) -> bytes:
    """The same file with one named track for each drum, so each can be given its own sound.

    A MIDI drum part tells drums apart by note number alone; this changes no note, time or
    velocity, only which track holds it. Track 0 keeps the tempo and everything else."""
    midi = mido.MidiFile(str(path))
    out = mido.MidiFile(type=1, ticks_per_beat=midi.ticks_per_beat)
    meta: list[tuple[int, mido.Message]] = []
    drums: dict[int, list[tuple[int, mido.Message]]] = {}
    for track in midi.tracks:
        tick = 0
        for message in track:
            tick += message.time
            if message.type in ("note_on", "note_off", "polytouch"):
                drums.setdefault(message.note, []).append((tick, message))
            elif message.type not in ("track_name", "end_of_track"):
                meta.append((tick, message))
    names = {note: name for name, note in reversed(list(drum_map.notes.items()))}
    parts = [("Tempo", meta)] + [
        (names.get(note, f"note {note}").replace("_", " ").capitalize(), drums[note])
        for note in sorted(drums)]
    for name, events in parts:
        track = mido.MidiTrack()
        track.name = name
        cursor = 0
        for tick, message in sorted(events, key=lambda event: event[0]):
            track.append(message.copy(time=tick - cursor))
            cursor = tick
        out.tracks.append(track)
    buffer = io.BytesIO()
    out.save(file=buffer)
    return buffer.getvalue()


def read_drum_midi(
    path: str | Path,
    drum_map: DrumMap = GENERAL_MIDI,
    *,
    channel: int | None = None,
) -> DrumPerformance:
    """Read a MIDI file into a :class:`DrumPerformance`.

    This is the import path for *Diversamente Giovani*, where the drums already
    exist as a recorded performance: read it, keep the feel, then quantise and
    remap only as much as you actually want to.

    *channel* is 1-based; ``None`` accepts every channel, which is what you
    usually want because exports from other DAWs land on channel 1 as often as
    on 10.
    """
    midi = mido.MidiFile(str(path))
    tpb = midi.ticks_per_beat

    # Pass 1: tempo map, so we can convert ticks to seconds ourselves rather
    # than trusting mido's flattened playback times.
    tempo_events: list[tuple[int, float]] = []
    sig_events: list[tuple[int, tuple[int, int]]] = []
    for track in midi.tracks:
        tick = 0
        for message in track:
            tick += message.time
            if message.type == "set_tempo":
                tempo_events.append((tick, mido.tempo2bpm(message.tempo)))
            elif message.type == "time_signature":
                sig_events.append((tick, (message.numerator, message.denominator)))
    tempo_events.sort()
    sig_events.sort()

    initial_bpm = tempo_events[0][1] if tempo_events and tempo_events[0][0] == 0 else (
        tempo_events[0][1] if tempo_events else 120.0
    )
    initial_sig = sig_events[0][1] if sig_events else (4, 4)
    timeline = _timeline_from_events(tempo_events, sig_events, tpb, initial_bpm, initial_sig)

    hits: list[Hit] = []
    name = Path(path).stem
    for track in midi.tracks:
        tick = 0
        last: dict[tuple[int, int], int] = {}  # (channel, note) -> its latest hit
        for message in track:
            tick += message.time
            if message.type == "track_name" and not message.name.lower().startswith("tempo"):
                name = message.name or name
            if message.type == "polytouch" and message.value:
                at = last.get((message.channel, message.note))
                seconds = timeline.quarters_to_seconds(tick / tpb)
                if at is not None and hits[at].instrument in _CHOKED \
                        and seconds - hits[at].time <= CHOKE_READ_S:
                    hits[at] = replace(hits[at], instrument=_CHOKED[hits[at].instrument])
            if message.type != "note_on" or message.velocity == 0:
                continue
            if channel is not None and message.channel != channel - 1:
                continue
            seconds = timeline.quarters_to_seconds(tick / tpb)
            last[(message.channel, message.note)] = len(hits)
            hits.append(
                Hit(
                    instrument=drum_map.instrument_for(message.note),
                    time=seconds,
                    velocity=message.velocity,
                )
            )
    return DrumPerformance(hits=hits, timeline=timeline, name=name)


def _timeline_from_events(
    tempo_events: list[tuple[int, float]],
    sig_events: list[tuple[int, tuple[int, int]]],
    ticks_per_beat: int,
    initial_bpm: float,
    initial_sig: tuple[int, int],
) -> Timeline:
    """Rebuild a bar-anchored :class:`Timeline` from tick-anchored MIDI events.

    MIDI anchors tempo changes to ticks; we anchor them to bars. Anything that
    does not land cleanly on a bar line is snapped to the nearest bar, and the
    caller is expected to sanity-check the result — a tempo map that drifts
    mid-bar is a sign the source was never played to a click, which is precisely
    what we are here to fix.
    """
    merged: dict[int, dict] = {}
    for tick, bpm in tempo_events:
        merged.setdefault(tick, {})["bpm"] = bpm
    for tick, sig in sig_events:
        merged.setdefault(tick, {})["sig"] = sig

    changes: list[TempoChange] = []
    bar_tick = 0
    bar = 1
    sig = initial_sig
    for tick in sorted(merged):
        while bar_tick + _bar_ticks(sig, ticks_per_beat) <= tick:
            bar_tick += _bar_ticks(sig, ticks_per_beat)
            bar += 1
        event = merged[tick]
        if tick == 0:
            sig = event.get("sig", sig)
            continue
        sig = event.get("sig", sig)
        changes.append(
            TempoChange(bar=bar, bpm=event.get("bpm"), time_signature=event.get("sig"))
        )
    return Timeline(bpm=initial_bpm, time_signature=initial_sig, changes=changes)


def _bar_ticks(sig: tuple[int, int], ticks_per_beat: int) -> int:
    return int(sig[0] * ticks_per_beat * 4 / sig[1])
