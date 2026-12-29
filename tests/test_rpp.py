"""The Reaper project of a song: written without Reaper, and updated without touching what a
person did in it."""

from __future__ import annotations

import shutil
import wave
from dataclasses import replace

import pytest

from rambass.manifest import Section, load_song, save_song
from rambass.midiio import DrumPerformance, Hit, write_drum_midi
from rambass.project import ProjectError
from rambass.reaper import parse_rpp
from rambass.rpp import OURS, merge, parse, render, wanted


def sound(path, seconds):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(bytes(int(seconds * 8000) * 2))


def seconds_of(path):
    with wave.open(str(path)) as f:
        return f.getnframes() / f.getframerate()


def drums(song, beats):
    hits = [Hit("kick", b * 0.5, 100) for b in beats]
    write_drum_midi(song.path("midi", "drums-restored.mid"),
                    DrumPerformance(hits, song.timeline(), "x"))


def want(song):
    song = load_song(song.dir)
    return wanted(song, ref="a/01-b", length=seconds_of,
                  place=lambda p: "../" + p.relative_to(song.dir).as_posix())


@pytest.fixture
def full(song):
    sound(song.path("render", "sticks.wav"), 4)
    sound(song.path("render", "click.wav"), 64)
    drums(song, range(8))
    return song


def track(text, name):
    return parse_rpp(text).track(name)


def by_hand(text):
    """What somebody does in Reaper: a drum plugin, a level, their own track, marker and trim."""
    root = parse(text)
    mine = next(t for t in root.blocks("TRACK") if t.get("NAME") == '"DRUMS MIDI"')
    mine.put("VOLPAN", "0.5 0 -1 -1 1")
    mine.body.insert(-1, parse("<REAPER_PROJECT\n<FXCHAIN\n<VST \"EZdrummer\"\nAAAA==\n>\n>\n>")
                     .body[0])
    click = next(t for t in root.blocks("TRACK") if t.get("NAME") == '"CLICK"')
    click.blocks("ITEM")[0].put("LENGTH", "10")
    click.put("MUTESOLO", "0 0 0")
    root.body.append(parse('<REAPER_PROJECT\n<TRACK {AAAA}\nNAME "my guitar"\n<ITEM\nPOSITION 3\n'
                           'IGUID {BBBB}\n<SOURCE WAVE\nFILE "Media\\g.wav"\n>\n>\n>\n>').body[0])
    at = next(i for i, x in enumerate(root.body) if isinstance(x, str) and x.startswith("MARKER"))
    root.body.insert(at, 'MARKER 99 7 "my note" 0 0 1 R {CCCC}')
    return render(root)


def test_a_new_project_has_the_tracks_the_tempo_and_the_media(full):
    text = merge(None, want(full))
    found = parse_rpp(text)
    assert (found.bpm, found.time_signature) == (120, (4, 4))
    names = [t.name for t in found.tracks]
    assert names[:4] == ["COUNT-IN", "CLICK", "BOUNCE (finished mix)", "DRUMS MIDI"]
    assert {"GX-100 MIDI", "VIDEO", "REF mix"} <= set(names)
    [sticks], [click], [part] = (track(text, n).items for n in ("COUNT-IN", "CLICK", "DRUMS MIDI"))
    assert (sticks.position, sticks.length, sticks.source_file) == (0, 4, "../render/sticks.wav")
    assert (click.position, click.length) == (4, 64)
    assert (part.position, part.source_type) == (4, "MIDI")
    assert text.startswith("<REAPER_PROJECT 0.1") and text.endswith(">\r\n")
    muted = {t.get("NAME").strip('"'): t.get("MUTESOLO")[0] for t in parse(text).blocks("TRACK")}
    assert (muted["CLICK"], muted["COUNT-IN"], muted["DRUMS MIDI"]) == ("1", "0", "0")


def test_the_bands_own_count_in_takes_the_place_of_the_sticks(full):
    """Paolo, 2026-12-27: "Keep the reaper click track and add a separate count in track", and "you
    can create a dummy count in until we do the real one"."""
    [dummy] = track(merge(None, want(full)), "COUNT-IN").items
    assert dummy.source_file == "../render/sticks.wav"
    old = merge(None, want(full))
    shutil.copy(full.path("render", "sticks.wav"), full.path("render", "count-in.wav"))
    shutil.copy(full.path("render", "sticks.wav"), full.path("render", "final.wav"))
    text = merge(old, want(full))
    [own] = track(text, "COUNT-IN").items
    assert (own.position, own.source_file) == (0, "../render/count-in.wav")
    muted = {t.get("NAME").strip('"'): t.get("MUTESOLO")[0] for t in parse(text).blocks("TRACK")}
    assert (muted["CLICK"], muted["COUNT-IN"]) == ("1", "0")
    # The final bounce is what comes out of this project; it does not go back in.
    assert "final" not in " ".join(t.name for t in parse_rpp(text).tracks)


def test_every_section_has_a_marker_and_a_region_numbered_like_the_ruler(full):
    lines = [x for x in parse(merge(None, want(full))).body
             if isinstance(x, str) and x.startswith("MARKER")]
    assert any('4 "3.1 intro" 0' in x for x in lines)       # bar 1 is Reaper's bar 3
    assert any('20 "11.1 verse" 0' in x for x in lines)
    region = next(i for i, x in enumerate(lines) if '"verse" 1' in x)
    number, start = lines[region].split()[1:3]
    assert start == "20" and lines[region + 1] == f'MARKER {number} 36 "" 1'
    numbers = [x.split()[1] for x in lines if '"" 1' not in x]
    assert len(numbers) == len(set(numbers))


def test_midi_keeps_every_note_and_its_place(full):
    lines = [x for x in parse(merge(None, want(full))).blocks("TRACK") if "DRUMS" in x.get("NAME")
             ][0].blocks("ITEM")[0].blocks("SOURCE")[0].body
    ppq, now, starts = int(lines[0].split()[2]), 0, []
    for line in lines[1:]:
        _e, delta, status, note, velocity = line.split()
        now += int(delta)
        if status == "99" and velocity != "00":
            starts.append((now / ppq, note))
    assert starts == [(b, "24") for b in range(8)]


def test_nothing_new_changes_nothing_not_even_after_work_in_reaper(full):
    text = merge(None, want(full))
    assert merge(text, want(full)) == text
    worked = by_hand(text)
    assert merge(worked, want(full)) == worked


def test_new_drums_go_in_and_the_work_stays(full):
    worked = by_hand(merge(None, want(full)))
    drums(full, range(16))
    after = merge(worked, want(full))
    part = next(t for t in parse(after).blocks("TRACK") if t.get("NAME") == '"DRUMS MIDI"')
    assert len(part.blocks("ITEM")) == 1
    assert sum(x.startswith("E") and " 99 " in x
               for x in part.blocks("ITEM")[0].blocks("SOURCE")[0].body) == 16
    assert part.get("VOLPAN").startswith("0.5 ") and part.blocks("FXCHAIN")
    assert "AAAA==" in after and 'FILE "Media\\g.wav"' in after and '"my note"' in after
    click = next(t for t in parse(after).blocks("TRACK") if t.get("NAME") == '"CLICK"')
    assert click.blocks("ITEM")[0].get("LENGTH") == "10"  # the trim of a file that did not change
    assert click.get("MUTESOLO") == "0 0 0"


def test_a_backing_track_somebody_adds_gets_its_own_track_and_leaves_with_its_file(full):
    worked = by_hand(merge(None, want(full)))
    guitar = full.path("render", "guitars.wav")
    sound(guitar, 60)
    after = merge(worked, want(full))
    [item] = track(after, "guitars").items
    assert (item.position, item.length, item.source_file) == (4, 60, "../render/guitars.wav")
    sound(guitar, 50)
    assert track(merge(after, want(full)), "guitars").items[0].length == 50
    guitar.unlink()
    assert merge(after, want(full)) == worked


def test_the_finished_mix_is_there_but_does_not_double_the_drums(full):
    text = merge(None, want(full))
    sound(full.path("render", f"{full.slug}.wav"), 64)
    after = merge(text, want(full))
    bounce = next(t for t in parse(after).blocks("TRACK") if "BOUNCE" in t.get("NAME"))
    assert len(bounce.blocks("ITEM")) == 1 and bounce.get("MUTESOLO")[0] == "1"


def test_tempo_and_sections_follow_the_song(full):
    worked = by_hand(merge(None, want(full)))
    song = load_song(full.dir)
    song.bpm, song.sections = 60.0, [Section("solo", 3)]
    save_song(song, song.dir)
    after = merge(worked, want(full))
    names = [name for _at, name, _region in parse_rpp(after).markers]
    assert parse_rpp(after).bpm == 60
    assert "5.1 solo" in names and "my note" in names
    assert not [n for n in names if "verse" in n]
    assert track(after, "CLICK").items[0].position == 8
    assert track(after, "my guitar").items[0].position == 3
    ends = [x for x in parse(after).body if isinstance(x, str) and x.endswith('"" 1')]
    assert len(ends) == 1  # no end of a region that is gone


def test_the_original_is_on_the_grid_at_the_pitch_of_the_gig_and_muted(full):
    """Band and drums on a track each: one over the other on one track, Reaper shows one item
    and there is nothing to mute (Paolo, 2026-12-29)."""
    song = load_song(full.dir)
    song.key, song.recording_key = "Dm", "Ebm"
    save_song(song, song.dir)
    text = merge(None, want(full))
    for name in ("no_drums", "drums"):
        sound(full.path("practice", f"{name}-aligned.wav"), 60)

    def originals(text):
        found = [t for t in parse(text).blocks("TRACK") if "ORIGINAL" in t.get("NAME")]
        assert [t.get("NAME") for t in found] == ['"ORIGINAL band (on the grid)"',
                                                  '"ORIGINAL drums (on the grid)"']
        assert all(t.get("MUTESOLO")[0] == "1" for t in found)
        return [[(i.get("NAME"), i.get("POSITION"), i.get("PLAYRATE").split()[1:3])
                 for i in t.blocks("ITEM")] for t in found]

    assert originals(text) == [[], []]
    text = merge(text, want(full))
    assert originals(text) == [[('"Original band (-1 semitone)"', "4", ["1", "-1"])],
                               [('"Original drums"', "4", ["1", "0"])]]  # never shifted
    assert merge(text, want(full)) == text
    song.recording_key = "Dm"
    save_song(song, song.dir)
    assert originals(merge(text, want(full)))[0] == [('"Original band"', "4", ["1", "0"])]


def test_a_project_with_both_on_one_track_is_split(full):
    for name in ("no_drums", "drums"):
        sound(full.path("practice", f"{name}-aligned.wav"), 60)
    new = want(full)
    one = replace(
        new, tracks=[replace(t, name="ORIGINAL (on the grid)") if t.key == "REF aligned" else t
                     for t in new.tracks if t.key != "REF aligned drums"],
        items=[replace(i, track="REF aligned") if i.track == "REF aligned drums" else i
               for i in new.items])
    old = merge(None, one)
    assert len(track(old, "ORIGINAL (on the grid)").items) == 2
    after = merge(old, new)
    assert len(track(after, "ORIGINAL band (on the grid)").items) == 1
    assert len(track(after, "ORIGINAL drums (on the grid)").items) == 1
    assert after == merge(after, new)


def test_a_recording_that_starts_before_the_project_is_cut_not_moved(full):
    song = load_song(full.dir)
    song.count_in_bars = 0
    save_song(song, song.dir)
    sound(full.path("source", "album.wav"), 30)
    full.path("practice").mkdir(exist_ok=True)
    full.path("practice", "align.yaml").write_text(
        "source: album.wav\nanchors:\n  - {bar: 1, at: 1.5}\n", encoding="utf-8")
    item = parse(merge(None, want(full)))
    mix = next(t for t in item.blocks("TRACK") if t.get("NAME") == '"REF mix"').blocks("ITEM")[0]
    assert [mix.get(w) for w in ("POSITION", "SOFFS", "LENGTH")] == ["0", "1.5", "28.5"]


def test_a_persons_own_project_and_a_broken_one_are_left_alone(full):
    with pytest.raises(ProjectError, match="not made by the app"):
        merge("<REAPER_PROJECT 0.1\n  <TRACK {AB}\n  >\n>\n", want(full))
    with pytest.raises(ProjectError, match="not complete"):
        merge(merge(None, want(full))[:900], want(full))


def test_ids_are_the_apps_and_all_different(full):
    ids = [w for w in merge(None, want(full)).split() if w.startswith(OURS)]
    tracks = len(parse(merge(None, want(full))).blocks("TRACK"))
    assert len(ids) == len(set(ids)) + tracks  # a track says its id twice
