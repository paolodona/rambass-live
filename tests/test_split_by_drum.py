"""One track for each drum, for the final version: the same notes, only sorted out."""

from __future__ import annotations

import mido

from rambass.drummap import GENERAL_MIDI
from rambass.midiio import DrumPerformance, Hit, split_by_drum, write_drum_midi
from rambass.timeline import Timeline


def notes(midi):
    out = []
    for track in midi.tracks:
        tick = 0
        for message in track:
            tick += message.time
            if message.type in ("note_on", "note_off"):
                out.append((tick, message.type, message.note, message.velocity, message.channel))
    return sorted(out)


def test_each_drum_gets_a_named_track_and_nothing_else_changes(tmp_path):
    part = DrumPerformance([Hit("kick", 0.0, 100), Hit("snare", 0.5, 90), Hit("kick", 1.0, 80),
                            Hit("tom_high_mid", 1.0, 70)], Timeline(bpm=120.0))
    source = write_drum_midi(tmp_path / "part.mid", part)
    target = tmp_path / "split.mid"
    target.write_bytes(split_by_drum(source, GENERAL_MIDI))
    before, after = mido.MidiFile(source), mido.MidiFile(target)
    assert [t.name for t in after.tracks] == ["Tempo", "Kick", "Snare", "Tom high mid"]
    assert notes(after) == notes(before)
    assert after.ticks_per_beat == before.ticks_per_beat
    tempo = [m for m in after.tracks[0] if m.type == "set_tempo"]
    assert [m.tempo for m in tempo] == [mido.bpm2tempo(120.0)]
