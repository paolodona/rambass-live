"""A song whose length nobody has set is lined up to the end of its recording.

Paolo, 2026-12-29: ten songs with `bars: 0` were stretched onto the click for their first eight
bars only (14 s of a 336 s take of L'Esercito Del Surf): the length was guessed as the last
section plus eight. `bars` in song.yaml stays a measurement by ear and is never written from
audio; the beat map records how far the recording goes, and that covers the song until then.
"""

from __future__ import annotations

from test_beats import RATE, hits_at, take

from rambass import beats
from rambass.align import AlignMap, Anchor, load_align, save_align, warp_plan
from rambass.manifest import Section, Song
from rambass.timeline import Timeline


def recorded(tmp_path, *, length, bar_one=0.5, late=0.0, **fields):
    """A song of 120 BPM whose drums play *length* bars, each beat *late* (a share) slower."""
    song = Song(slug="x", title="X", album="a", directory=tmp_path, bpm=120.0, **fields)
    stems = tmp_path / "stems"
    stems.mkdir(exist_ok=True)
    (stems / "drums.wav").write_bytes(b"")
    save_align(song.path("practice", "align.yaml"), AlignMap(anchors=[Anchor(bar=1, at=bar_one)]))
    played = take(Timeline(bpm=120.0), length, bar_one=bar_one, lag=lambda grid: grid * late)
    samples = hits_at(played.values(), max(played.values()) + 0.4)

    def load(_path, _rate):
        return samples, RATE

    return song, load


def test_the_beats_are_found_to_the_end_of_the_recording(tmp_path):
    song, load = recorded(tmp_path, length=40)
    found = beats.fit_song(song, load=load)
    assert found.amap.bars == 40
    assert max(a.bar for a in found.amap.anchors) == 40


def test_a_take_slower_than_its_tempo_is_counted_in_beats_not_seconds(tmp_path):
    # 2% slow: by the clock alone the 60 bars would read as 61.
    song, load = recorded(tmp_path, length=60, late=0.02)
    assert beats.fit_song(song, load=load).amap.bars == 60


def test_a_length_set_by_ear_is_the_one_followed(tmp_path):
    song, load = recorded(tmp_path, length=40, bars=12)
    found = beats.fit_song(song, load=load)
    assert found.amap.bars == 0
    assert max(a.bar for a in found.amap.anchors) == 12


def test_the_song_covers_what_its_map_covers_until_it_has_a_length(tmp_path):
    song, load = recorded(tmp_path, length=40, sections=[Section(name="intro", bar=1)])
    save_align(song.path("practice", "align.yaml"), beats.fit_song(song, load=load).amap)
    assert load_align(song.path("practice", "align.yaml")).bars == 40
    assert song.total_bars() == 40
    assert not song.length_known
    plan = warp_plan(load_align(song.path("practice", "align.yaml")), song.timeline(),
                     bars=song.total_bars())
    assert plan[-1].target_end == 80.0
    song.bars = 16
    assert song.total_bars() == 16


def test_without_a_map_the_guess_is_what_it_was(tmp_path):
    song = Song(slug="x", title="X", album="a", directory=tmp_path,
                sections=[Section(name="intro", bar=1)])
    assert song.total_bars() == 9
