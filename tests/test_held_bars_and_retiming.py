"""A bar held as it is, and a take written out at a hair's different tempo.

Both come from Tutti In Fila, 2026-12-30: "Keep as played" threw away a corrected bar, and a part
written at 116.03 BPM sat ever further off a 116 BPM grid."""

from __future__ import annotations

import pytest

from rambass.manifest import Song
from rambass.midiio import DrumPerformance, Hit, follows_tempo, on_timeline, settle
from rambass.restore import bar_beat, hold_bars
from rambass.timeline import Timeline


def held_part(timeline):
    return DrumPerformance([Hit("kick", timeline.bar_beat_to_seconds(1, 1), 90),
                            Hit("snare", timeline.bar_beat_to_seconds(2, 2), 80),
                            Hit("kick", timeline.bar_beat_to_seconds(3, 1), 70)], timeline)


def places(performance):
    timeline = performance.timeline
    return [(*bar_beat(timeline, h.time), h.instrument, h.velocity)
            for h in performance.sorted_hits()]


def test_a_held_bar_is_exactly_what_was_held():
    timeline = Timeline(bpm=116.0)
    out = hold_bars(held_part(timeline), {2: [(1.0, "crash", 100), (3.5, "hihat_open", 60)]})
    assert places(out) == [(1, 1.0, "kick", 90), (2, 1.0, "crash", 100),
                           (2, 3.5, "hihat_open", 60), (3, 1.0, "kick", 70)]


def test_a_held_bar_can_be_empty():
    out = hold_bars(held_part(Timeline(bpm=116.0)), {2: []})
    assert [p[0] for p in places(out)] == [1, 3]


def test_held_bars_survive_song_yaml():
    song = Song.from_dict({"title": "x", "drums": {"held": [
        {"bar": 18, "hits": [[1.0, "kick", 82], [4.5, "hihat_open", 87]]},
        {"bar": 19, "hits": []}]}})
    assert song.drum_held == {18: [(1.0, "kick", 82), (4.5, "hihat_open", 87)], 19: []}
    assert Song.from_dict(song.to_dict()).drum_held == song.drum_held
    assert "held" not in Song.from_dict({"title": "x"}).to_dict()["drums"]


@pytest.mark.parametrize("hit", [[0.5, "kick", 80], [1.0, "gong", 80], [1.0, "kick", 0]])
def test_a_held_hit_that_cannot_be_played_is_refused(hit):
    with pytest.raises(Exception, match="held"):
        Song.from_dict({"title": "x", "drums": {"held": [{"bar": 2, "hits": [hit]}]}})


def take(bpm):
    timeline = Timeline(bpm=bpm)
    return DrumPerformance([Hit("kick", timeline.bar_beat_to_seconds(1, 1)),
                            Hit("kick", timeline.bar_beat_to_seconds(147, 3))], timeline)


def test_a_take_from_a_rounded_tempo_keeps_its_bars_and_beats():
    """116.03 written, 116 in the song: by the seconds, bar 147 is 80 ms early."""
    moved = on_timeline(take(116.0299), Timeline(bpm=116.0))
    assert follows_tempo(take(116.0299), Timeline(bpm=116.0))
    bar, beat = moved.timeline.seconds_to_bar_beat(moved.hits[1].time + 1e-9)
    assert (bar, beat) == (147, pytest.approx(3.0, abs=1e-6))


def test_a_corrected_tempo_still_leaves_the_hits_where_they_were_played():
    """117.5 to 116.03 is a tempo that was wrong, not one that was rounded."""
    was = take(117.5)
    moved = on_timeline(was, Timeline(bpm=116.03))
    assert not follows_tempo(was, Timeline(bpm=116.03))
    assert [h.time for h in moved.hits] == [h.time for h in was.hits]


def test_the_same_tempo_changes_nothing_not_even_by_rounding():
    was = take(116.0001)  # what MIDI makes of 116
    moved = on_timeline(was, Timeline(bpm=116.0))
    assert [h.time for h in moved.hits] == [h.time for h in was.hits]


def test_only_what_still_sits_where_it_was_played_is_moved():
    fast, song = Timeline(bpm=116.03), Timeline(bpm=116.0)
    played = fast.bar_beat_to_seconds(100, 2)
    take_ = DrumPerformance([Hit("kick", played)], fast)
    voted = Hit("snare", song.bar_beat_to_seconds(100, 3))
    out = settle(DrumPerformance([Hit("kick", played), voted], song), take_)
    assert [song.seconds_to_bar_beat(h.time + 1e-9) for h in out.hits] == [
        (100, pytest.approx(2.0, abs=1e-6)), (100, pytest.approx(3.0, abs=1e-6))]
    assert settle(out, take_).hits == out.hits  # once is enough


def test_a_hit_on_the_grid_stays_even_where_a_played_one_had_drifted_onto_it():
    """Bar 137 of Tutti In Fila: a kick played between two 16ths drifted exactly onto one, and
    evening out had a kick there."""
    fast, song = Timeline(bpm=116.03), Timeline(bpm=116.0)
    there = song.bar_beat_to_seconds(135, 2.25)
    take_ = DrumPerformance([Hit("kick", there),
                             Hit("kick", fast.bar_beat_to_seconds(147, 1))], fast)
    part = DrumPerformance([Hit("kick", there)], song)
    assert settle(part, take_).hits == part.hits
