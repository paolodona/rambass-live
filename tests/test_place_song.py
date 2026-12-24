"""What the PC heard is kept, and the drums are placed again whenever the beat map changes.

`rambass drums transcribe` writes `midi/drums-detected.yaml` beside the MIDI: every part's hits
in seconds of the recording, after the per-stem passes and with side-sticks named. Placing them
(`transcribe.place_heard`) and the merged clean-up (`clean_merged_hits`) are pure, so the site
redoes them without librosa (`rambass drums place`, the `drums_place` job) whenever
`practice/align.yaml` moves -- and the MIDI is stale in `rambass stale` until it has.

**Placing by the map is opt-in per song** (`drums.placement: map`). On the one song with a
reviewed part it scored worse than the transcription's own placement (Manlio, 170 -> 211
consolidated errors against `drums-restored.mid`), and that answer key was made from the old
placement, so the question stays open until a part placed by the map has been reviewed. Until
then a usable map must not change anybody's drums by itself being there.
"""

from __future__ import annotations

import numpy as np
import pytest

from rambass import provenance, transcribe
from rambass.align import AlignMap, Anchor, _source_clock, save_align, warp_plan
from rambass.cli import main
from rambass.manifest import load_song
from rambass.midiio import DrumPerformance, Hit
from rambass.project import ProjectError
from rambass.transcribe import HEARD_PATH, load_heard, place_heard, place_song

pytest.importorskip("mido")

AT = 0.4


def beat_map(song, *, lag=0.0, wobble=0.02) -> AlignMap:
    timeline = song.timeline()
    beat = 60.0 / song.bpm
    anchors = [Anchor(1, AT)]
    for k in range(1, song.bars * 4):
        anchors.append(Anchor(bar=1 + k // 4, beat=1.0 + k % 4,
                              at=AT + k * beat + lag + wobble * np.sin(k / 7.0)))
    del timeline
    return AlignMap(anchors=anchors, source="take.wav")


def heard_on_beats(song, amap):
    """To the microsecond, as transcribe_drums keeps them."""
    warp = _source_clock(warp_plan(amap, song.timeline(), bars=song.bars))
    beat = 60.0 / song.bpm
    return [Hit("kick" if k % 2 == 0 else "snare", round(warp(k * beat), 6), 100)
            for k in range(song.bars * 4)]


@pytest.fixture
def parts(cwd_song):
    folder = cwd_song.directory / "stems" / "parts"
    folder.mkdir(parents=True)
    for name in ("kick", "snare"):
        (folder / f"{name}.wav").write_bytes(b"RIFF" + name.encode())
    return folder


def fake_parts(heard, calls):
    def transcribe_parts(parts, *, timeline, offset, clock=None, subdivision=4, **_kwargs):
        calls.append(clock)
        hits, report = place_heard(heard, timeline, offset=offset, clock=clock, merged=True,
                                   subdivision=subdivision)
        return DrumPerformance(hits, timeline, "Drums (transcribed from parts)"), {"kit": report}
    return transcribe_parts


def write_map(song, amap):
    path = song.directory / "practice" / "align.yaml"
    save_align(path, amap)
    provenance.stamp(song, path, step="align fit", inputs=[])
    return path


def by_the_map(song):
    """Declare ``drums.placement: map`` in song.yaml, as Paolo would."""
    from rambass.manifest import save_song

    song.drum_placement = "map"
    save_song(song)
    return load_song(song.directory)


def test_the_transcription_keeps_what_it_heard_and_rests_on_the_map(parts, cwd_song,
                                                                     monkeypatch):
    cwd_song = by_the_map(cwd_song)
    amap = beat_map(cwd_song)
    write_map(cwd_song, amap)
    heard = heard_on_beats(cwd_song, amap)
    calls = []
    monkeypatch.setattr(transcribe, "transcribe_parts", fake_parts(heard, calls))
    assert main(["drums", "transcribe", cwd_song.slug]) == 0
    assert calls and calls[0] is not None  # the map placed them

    song = load_song(cwd_song.directory)
    kept = load_heard(song.path(*HEARD_PATH.split("/")))
    assert kept.merged and [h.time for h in kept.hits] == pytest.approx(
        [h.time for h in heard], abs=1e-6)
    stamps = provenance.read_stamps(song)
    assert {"practice/align.yaml", HEARD_PATH} <= set(stamps["midi/drums-raw.mid"]["inputs"])
    assert stamps[HEARD_PATH]["step"] == "drums detect"
    assert {e.artifact: e.state for e in provenance.stale_report(song)}[
        "midi/drums-raw.mid"] == "ok"
    # Placing what was kept makes the very same file: the site's placement is this one.
    made = song.drum_midi_path("raw").read_bytes()
    assert main(["drums", "place", song.slug]) == 0
    assert song.drum_midi_path("raw").read_bytes() == made

    # A new map moves the hits, so the MIDI is behind it until it is placed again.
    write_map(song, beat_map(song, lag=0.03))
    entry = {e.artifact: e for e in provenance.stale_report(song)}["midi/drums-raw.mid"]
    assert entry.state == "stale" and "practice/align.yaml changed" in entry.reasons


def test_with_no_map_to_place_by_the_old_way_is_used_and_a_new_map_is_not_an_input(
        parts, cwd_song, monkeypatch):
    """Bar 1 alone: the old placement, which reads only that number out of the map."""
    path = cwd_song.directory / "practice" / "align.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(f"anchors:\n  - {{bar: 1, at: {AT}}}\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(transcribe, "transcribe_parts",
                        fake_parts([Hit("kick", AT + 0.5 * k, 100) for k in range(40)], calls))
    assert main(["drums", "transcribe", cwd_song.slug]) == 0
    assert calls == [None]
    stamps = provenance.read_stamps(load_song(cwd_song.directory))
    assert "practice/align.yaml" not in stamps["midi/drums-raw.mid"]["inputs"]
    # Nor is what was heard: placed the old way, the MIDI is made from the detections as they
    # fired, in the same run, and drums-detected.yaml's attacks (beats, placement) never reach
    # it -- recorded, a change to the beat finder would cascade into every such part (review
    # of 1c4034b).
    assert HEARD_PATH not in stamps["midi/drums-raw.mid"]["inputs"]


def test_no_map_asks_for_the_old_placement_on_purpose(parts, cwd_song, monkeypatch):
    cwd_song = by_the_map(cwd_song)
    amap = beat_map(cwd_song)
    write_map(cwd_song, amap)
    calls = []
    monkeypatch.setattr(transcribe, "transcribe_parts",
                        fake_parts(heard_on_beats(cwd_song, amap), calls))
    assert main(["drums", "transcribe", cwd_song.slug, "--no-map"]) == 0
    assert calls == [None]


def test_placing_again_follows_the_new_map_without_listening(parts, cwd_song, monkeypatch):
    cwd_song = by_the_map(cwd_song)
    first = beat_map(cwd_song)
    write_map(cwd_song, first)
    heard = heard_on_beats(cwd_song, first)
    monkeypatch.setattr(transcribe, "transcribe_parts", fake_parts(heard, []))
    assert main(["drums", "transcribe", cwd_song.slug]) == 0

    # The band is found to sit 40 ms later than the first map said: the same moments of the
    # recording are now 40 ms *early* on the grid.
    song = load_song(cwd_song.directory)
    write_map(song, beat_map(song, lag=0.04))

    def no_listening(*_a, **_k):
        raise AssertionError("placing again listened to the recording")

    monkeypatch.setattr(transcribe, "transcribe_parts", no_listening)
    monkeypatch.setattr(transcribe, "transcribe_drums", no_listening)
    assert main(["drums", "place", song.slug]) == 0
    from rambass.drummap import load_drum_map
    from rambass.midiio import read_drum_midi
    from rambass.project import Project

    placed = read_drum_midi(song.drum_midi_path("raw"),
                            load_drum_map(song.drum_map, Project.discover(song.directory)))
    beat = 60.0 / song.bpm
    times = sorted(h.time for h in placed.hits)
    # Hits after beat 1 move by the lag (within a MIDI tick); bar 1 itself is pinned in both.
    assert np.median(np.array(times[8:]) - np.arange(8, len(times)) * beat) == pytest.approx(
        -0.04, abs=0.005)
    entry = {e.artifact: e for e in provenance.stale_report(song)}["midi/drums-raw.mid"]
    assert entry.state == "ok", entry.reasons


def test_placing_says_what_is_missing_in_a_sentence(cwd_song):
    from rambass.drummap import GENERAL_MIDI

    cwd_song = by_the_map(cwd_song)

    with pytest.raises(ProjectError) as nothing:
        place_song(cwd_song, GENERAL_MIDI)
    assert "Write out the drums" in str(nothing.value)
    transcribe.save_heard(cwd_song.path(*HEARD_PATH.split("/")),
                          transcribe.Heard(hits=[Hit("kick", 1.0, 100)]))
    with pytest.raises(ProjectError) as no_map:
        place_song(cwd_song, GENERAL_MIDI)
    assert "Find the beats" in str(no_map.value) and "/" not in str(no_map.value)


# ── by the map unless the song says otherwise (2026-12-24) ────────────────
def test_a_usable_map_places_the_drums_by_default(parts, cwd_song, monkeypatch):
    """Paolo, 2026-12-24: one rule for every song. Manlio's 47 were measured to be the section
    vote tipping in two sections (one tom moved from slot 5.38 to 5.0 turned 2 bars of 6 into 3),
    not hits the map put in the wrong place: there the map sits closer to the slots."""
    amap = beat_map(cwd_song)
    write_map(cwd_song, amap)
    calls = []
    monkeypatch.setattr(transcribe, "transcribe_parts",
                        fake_parts(heard_on_beats(cwd_song, amap), calls))
    assert main(["drums", "transcribe", cwd_song.slug]) == 0
    assert calls and calls[0] is not None
    stamps = provenance.read_stamps(load_song(cwd_song.directory))
    assert "practice/align.yaml" in stamps["midi/drums-raw.mid"]["inputs"]


def test_a_song_that_says_own_is_placed_the_transcriptions_way(parts, cwd_song, monkeypatch):
    """`drums.placement: own` keeps a song whose review was done on the old placement on it."""
    from rambass.manifest import save_song

    cwd_song.drum_placement = "own"
    save_song(cwd_song)
    amap = beat_map(cwd_song)
    write_map(cwd_song, amap)
    calls = []
    monkeypatch.setattr(transcribe, "transcribe_parts",
                        fake_parts(heard_on_beats(cwd_song, amap), calls))
    assert main(["drums", "transcribe", cwd_song.slug]) == 0
    assert calls == [None]
    # What was heard is still kept, so switching the song to the map later needs no listening.
    assert load_heard(cwd_song.path(*HEARD_PATH.split("/"))) is not None


def test_one_run_can_place_the_transcriptions_way(parts, cwd_song, monkeypatch):
    amap = beat_map(cwd_song)
    write_map(cwd_song, amap)
    calls = []
    monkeypatch.setattr(transcribe, "transcribe_parts",
                        fake_parts(heard_on_beats(cwd_song, amap), calls))
    assert main(["drums", "transcribe", cwd_song.slug, "--no-map"]) == 0
    assert calls == [None]


def test_a_song_placed_its_own_way_is_not_placed_by_the_map_again(cwd_song):
    from rambass.drummap import GENERAL_MIDI
    from rambass.manifest import save_song

    cwd_song.drum_placement = "own"
    save_song(cwd_song)
    write_map(cwd_song, beat_map(cwd_song))
    transcribe.save_heard(cwd_song.path(*HEARD_PATH.split("/")),
                          transcribe.Heard(hits=[Hit("kick", 1.0, 100)]))
    with pytest.raises(ProjectError) as own_way:
        place_song(cwd_song, GENERAL_MIDI)
    assert str(own_way.value) == transcribe.NOT_BY_MAP and "/" not in str(own_way.value)


def test_placing_again_does_not_report_what_it_never_listened_for(parts, cwd_song, monkeypatch):
    """`drums place` printed "rejected: 61 too quiet" on Manlio -- only the merged clean-up's
    bleed drops, against 108 in the transcription's own report of the same take."""
    from rambass.drummap import GENERAL_MIDI

    cwd_song = by_the_map(cwd_song)
    amap = beat_map(cwd_song)
    write_map(cwd_song, amap)
    transcribe.save_heard(cwd_song.path(*HEARD_PATH.split("/")),
                          transcribe.Heard(hits=heard_on_beats(cwd_song, amap), merged=True))
    _target, report = place_song(cwd_song, GENERAL_MIDI)
    assert "rejected" not in report.summary()


@pytest.mark.parametrize("by_map", [False, True])
def test_the_beat_finder_and_the_warp_are_code_of_a_part_only_when_the_map_placed_it(
        parts, cwd_song, monkeypatch, by_map):
    """Review of 1c4034b: placed the transcription's own way a part reads nothing of align.py
    or placement.py, so a new version of either must not report it, and every part after it,
    as made by old code. Placed by the map, it must."""
    if not by_map:
        from rambass.manifest import save_song

        cwd_song.drum_placement = "own"
        save_song(cwd_song)
        cwd_song = load_song(cwd_song.directory)
    amap = beat_map(cwd_song)
    write_map(cwd_song, amap)
    monkeypatch.setattr(transcribe, "transcribe_parts",
                        fake_parts(heard_on_beats(cwd_song, amap), []))
    assert main(["drums", "transcribe", cwd_song.slug]) == 0
    song = load_song(cwd_song.directory)
    assert {e.artifact: e.state for e in provenance.stale_report(song)}[
        "midi/drums-raw.mid"] == "ok"

    real = provenance.code_hash
    monkeypatch.setattr(provenance, "code_hash", lambda modules: real(modules) + (
        "-new" if {"align", "placement"} & set(modules) else ""))
    entry = {e.artifact: e for e in provenance.stale_report(song)}["midi/drums-raw.mid"]
    assert (entry.state == "stale") is by_map, entry.reasons
