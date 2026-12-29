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
from rambass.rpp import OURS, _add, merge, parse, render, wanted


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
    assert {"GX-100 MIDI", "VIDEO", "ALBUM full mix"} <= set(names)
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


ALBUM = ["ALBUM band (no drums)", "ALBUM drums", "ALBUM full mix"]
ALIGNED = ("no_drums", "drums", "original")


def albums(text):
    found = [t for t in parse(text).blocks("TRACK") if "ALBUM" in t.get("NAME")]
    assert [t.get("NAME") for t in found] == [f'"{name}"' for name in ALBUM]
    assert all(t.get("MUTESOLO")[0] == "1" for t in found)
    return [[(i.get("NAME"), i.get("POSITION"), i.get("PLAYRATE").split()[1:3])
             for i in t.blocks("ITEM")] for t in found]


def test_the_album_is_on_the_grid_at_the_pitch_of_the_gig_and_muted(full):
    """Band and drums on a track each: one over the other on one track, Reaper shows one item
    and there is nothing to mute. The whole recording has one too, to hear it unsplit."""
    song = load_song(full.dir)
    song.key, song.recording_key, song.recording_tuning = "Dm", "Ebm", 0
    save_song(song, song.dir)
    text = merge(None, want(full))
    for name in ALIGNED:
        sound(full.path("practice", f"{name}-aligned.wav"), 60)

    assert albums(text) == [[], [], []]
    text = merge(text, want(full))
    assert albums(text) == [[('"Album band (-1 semitone)"', "4", ["1", "-1"])],
                            [('"Album drums"', "4", ["1", "0"])],  # never shifted
                            [('"Album full mix (-1 semitone)"', "4", ["1", "-1"])]]
    assert merge(text, want(full)) == text
    song.recording_key = "Dm"
    song.tuning = 0
    save_song(song, song.dir)
    assert albums(merge(text, want(full)))[0] == [('"Album band"', "4", ["1", "0"])]


def test_nothing_off_the_grid_is_in_the_project(full):
    """Paolo, 2026-12-29: the recording and its stems on their own clock drift from the click,
    so somebody who unmutes one hears a fault that is not there."""
    sound(full.path("source", "album.wav"), 30)
    for stem in ("drums", "bass", "other", "vocals"):
        sound(full.path("stems", f"{stem}.wav"), 30)
    text = merge(None, want(full))
    assert not [t.name for t in parse_rpp(text).tracks if t.name.startswith("REF")]
    assert "album.wav" not in text and "stems/" not in text


def test_a_project_with_the_old_tracks_gets_the_new_ones(full):
    """The track keeps its id, so a plugin or a level on it stays; the off-grid ones go,
    unless somebody put a plugin on one."""
    for name in ALIGNED:
        sound(full.path("practice", f"{name}-aligned.wav"), 60)
    new = want(full)
    then = {"ALBUM band (no drums)": "ORIGINAL band (on the grid)",
            "ALBUM drums": "ORIGINAL drums (on the grid)", "ALBUM full mix": "REF mix"}
    old = replace(new, tracks=[replace(t, name=then.get(t.name, t.name)) for t in new.tracks])
    old.tracks += [replace(new.tracks[0], key=k, name=k) for k in ("REF bass", "REF other")]
    old.items += [replace(new.items[-1], track=k) for k in ("REF bass", "REF other")]
    root = parse(merge(None, old))
    kept = next(t for t in root.blocks("TRACK") if t.get("NAME") == '"REF other"')
    kept.body.insert(-1, parse("<REAPER_PROJECT\n<FXCHAIN\n>\n>").body[0])
    after = merge(render(root), new)
    names = [t.name for t in parse_rpp(after).tracks]
    assert [n for n in names if "ALBUM" in n] == ALBUM
    assert "REF bass" not in names and not [n for n in names if "ORIGINAL" in n or n == "REF mix"]
    assert track(after, "REF other").items == []
    assert after == merge(after, new)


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
    assert len(track(after, "ALBUM band (no drums)").items) == 1
    assert len(track(after, "ALBUM drums").items) == 1
    assert after == merge(after, new)


def test_a_recording_that_starts_before_the_project_is_cut_not_moved(full):
    sound(full.path("render", "guitars.wav"), 30)
    early = replace(want(full), items=[])
    _add(early, "render/guitars.wav", full.path("render", "guitars.wav"), -1.5,
         lambda _path: "../g.wav", seconds_of)
    guitars = next(t for t in parse(merge(None, early)).blocks("TRACK")
                   if t.get("NAME") == '"guitars"')
    [item] = guitars.blocks("ITEM")
    assert [item.get(w) for w in ("POSITION", "SOFFS", "LENGTH")] == ["0", "1.5", "28.5"]


def test_a_persons_own_project_and_a_broken_one_are_left_alone(full):
    with pytest.raises(ProjectError, match="not made by the app"):
        merge("<REAPER_PROJECT 0.1\n  <TRACK {AB}\n  >\n>\n", want(full))
    with pytest.raises(ProjectError, match="not complete"):
        merge(merge(None, want(full))[:900], want(full))


def test_ids_are_the_apps_and_all_different(full):
    ids = [w for w in merge(None, want(full)).split() if w.startswith(OURS)]
    tracks = len(parse(merge(None, want(full))).blocks("TRACK"))
    assert len(ids) == len(set(ids)) + tracks  # a track says its id twice


def on(root, name):
    return next(t for t in root.blocks("TRACK") if t.get("NAME") == f'"{name}"')


@pytest.mark.parametrize("routing", ["send", "folder"])
def test_no_track_changes_place_in_a_project_with_sends_or_folders(full, routing):
    """Reaper names the source of a send by its place among the tracks, and a folder is a run of
    them: a track added or taken away above would feed a bus from the wrong one."""
    new = want(full)
    extra = replace(new.tracks[0], key="REF bass", name="REF bass")
    old = replace(new, tracks=[extra, *[t for t in new.tracks if t.name != "DRUMS MIDI"]],
                  items=[i for i in new.items if i.track != "DRUMS MIDI"])
    root = parse(merge(None, old))
    if routing == "send":
        on(root, "VIDEO").body.insert(1, "AUXRECV 1 0 1 0 0 0 0 0 0 -1:U 0 -1 ''")
    else:
        on(root, "CLICK").put("ISBUS", "1 1")
    before = [t.head for t in root.blocks("TRACK")]
    after = parse(merge(render(root), new))
    assert [t.head for t in after.blocks("TRACK")][:len(before)] == before
    assert on(after, "REF bass").blocks("ITEM") == []
    assert len(on(after, "DRUMS MIDI").blocks("ITEM")) == 1
    assert merge(render(after), new) == render(after)


def take_on(item, name="mine.wav"):
    """A take recorded onto one of the app's items, as Reaper writes it."""
    item.body += ["TAKE SEL", f"NAME {name}", "SOFFS 0", "PLAYRATE 1 1 0 -1 0 0.0025",
                  "GUID {CCCC}", parse(f'<REAPER_PROJECT\n<SOURCE WAVE\nFILE "{name}"\n>\n>')
                  .body[0]]


def files(item):
    return [b.get("FILE") for b in item.blocks("SOURCE")]


def test_a_take_recorded_on_the_apps_item_survives_an_update(full):
    root = parse(merge(None, want(full)))
    take_on(on(root, "CLICK").blocks("ITEM")[0])
    sound(full.path("render", "click.wav"), 40)
    after = merge(render(root), want(full))
    [item] = on(parse(after), "CLICK").blocks("ITEM")
    assert files(item) == ['"../render/click.wav"', '"mine.wav"']
    assert item.get("LENGTH") == "40" and "TAKE SEL\r\n" in after and "NAME mine.wav" in after
    assert merge(after, want(full)) == after


def test_an_item_with_a_take_of_somebodys_is_not_taken_away(full):
    guitar = full.path("render", "guitars.wav")
    sound(guitar, 20)
    root = parse(merge(None, want(full)))
    take_on(on(root, "guitars").blocks("ITEM")[0])
    guitar.unlink()
    after = merge(render(root), want(full))
    [item] = on(parse(after), "guitars").blocks("ITEM")
    assert '"mine.wav"' in files(item)


def test_an_item_cropped_to_somebodys_own_take_is_theirs(full):
    root = parse(merge(None, want(full)))
    item = on(root, "CLICK").blocks("ITEM")[0]
    item.put("GUID", "{CCCC}")
    item.blocks("SOURCE")[0].put("FILE", '"mine.wav"')
    sound(full.path("render", "click.wav"), 40)
    after = merge(render(root), want(full))
    [item] = on(parse(after), "CLICK").blocks("ITEM")
    assert files(item) == ['"mine.wav"'] and item.get("GUID") == "{CCCC}"
