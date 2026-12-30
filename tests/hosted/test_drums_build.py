"""The drum part the site makes is the one the commands make: same settings, same order, same
bytes. And it never writes over what somebody did by hand."""

from __future__ import annotations

import shutil
from collections import Counter
from dataclasses import replace

import pytest
from hosted_helpers import MANLIO, add_song

from rambass import provenance
from rambass.cli import main
from rambass.drummap import load_drum_map
from rambass.hosted.drum_jobs import CONSOLIDATED, QUANTIZED, RAW, RESTORED, build
from rambass.manifest import Addition, Removal, Section, load_song, save_song
from rambass.midiio import DrumPerformance, Hit, read_drum_midi, write_drum_midi
from rambass.project import Project

SCRATCH = "tutti-in-fila/08-provola"


def counts(performance):
    return Counter(hit.instrument for hit in performance.hits)


def take(song, *, bars=16):
    """A played-looking take: off the grid, a flam, a fill, a hit after the end of the song."""
    timeline, hits = song.timeline(), []
    for bar in range(1, bars + 1):
        for step in range(12):
            beat = 1 + step / 3
            wobble = 0.006 * ((step * 7 + bar * 3) % 5 - 2)
            at = timeline.bar_beat_to_seconds(bar, beat) + wobble
            if step % 3 != 1 and not (bar == 7 and step == 5):
                hits.append(Hit("hihat_closed", max(0, at), 60 + step))
            if step in (0, 6):
                hits.append(Hit("kick", max(0, at), 100))
            if step in (3, 9):
                hits.append(Hit("snare", max(0, at), 105))
                hits.append(Hit("snare", max(0, at) + 0.012, 50))
            if bar == 8 and step > 8:
                hits.append(Hit("tom_high", at, 90))
    hits.append(Hit("hihat_closed", timeline.bar_beat_to_seconds(bars + 2), 45))
    return DrumPerformance(hits, timeline, "take")


SECTIONS = [Section("intro", 1), Section("verse", 5, 3.0, backbeat="sidestick", hats="run"),
            Section("chorus", 9, 3.0, voicing={"hihat_closed": "ride"})]


@pytest.fixture
def project(data_dir, songs):
    root = data_dir / "project"
    (root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    return Project(root)


def make(data_dir, ref=MANLIO, *, raw=True, **fields):
    values = {"bpm": 117.0, "bars": 16, "drum_subdivision": 3, "drum_cymbal_subdivision": 3,
              "sections": [Section(s.name, s.bar, s.beat, backbeat=s.backbeat, hats=s.hats,
                                   voicing=dict(s.voicing)) for s in SECTIONS],
              "drum_backbeat_velocity": 96,
              "drum_additions": [Addition(9, 3.0, "crash", 110), Addition(8, 4.0, "tom_low")],
              "drum_removals": [Removal(2, 1.0, "kick"), Removal(3, 1.5, "snare")], **fields}
    folder = add_song(data_dir, ref, **values)
    song = load_song(folder)
    if raw:
        song.path("midi").mkdir(exist_ok=True)
        write_drum_midi(song.path(RAW), take(song), load_drum_map(song.drum_map, None))
    return song


def commands(monkeypatch, project, song, *steps):
    monkeypatch.chdir(project.root)
    for step in steps:
        assert main(["drums", *step.split(), f"{song.album}/{song.dir.name}"]) in (0, None)


def test_the_same_bytes_as_the_commands(data_dir, project, monkeypatch, tmp_path):
    song = make(data_dir)
    built = build(song, project, even_out=True)
    assert list(built.files) == [QUANTIZED, CONSOLIDATED, RESTORED]
    commands(monkeypatch, project, song, "clean", "consolidate", "restore")
    for path, data in built.files.items():
        assert song.path(path).read_bytes() == data, path
    again = build(load_song(song.dir), project)
    assert again.files == {} and again.by_hand == ""


@pytest.mark.parametrize("change", [
    lambda s: setattr(s, "drum_additions", []),
    lambda s: setattr(s.sections[0], "hats", "run"),
    lambda s: setattr(s.sections[1], "backbeat", ""),
    lambda s: setattr(s, "drum_backbeat_velocity", 70),
    lambda s: setattr(s, "drum_subdivision", 4),
    lambda s: setattr(s.sections[1], "bar", 6),
])
def test_a_changed_song_is_what_the_commands_would_make_of_it(data_dir, project, monkeypatch,
                                                              change):
    song = make(data_dir)
    commands(monkeypatch, project, song, "clean", "consolidate", "restore")
    change(song)
    save_song(song, song.dir)
    built = build(load_song(song.dir), project)
    assert RESTORED in built.files
    commands(monkeypatch, project, song, "clean", "consolidate", "restore")
    assert song.path(RESTORED).read_bytes() == built.files[RESTORED]


def test_sections_are_not_evened_out_behind_anybodys_back(data_dir, project):
    song = make(data_dir)
    built = build(song, project)
    assert list(built.files) == [QUANTIZED, RESTORED]
    assert built.before_vote is None


def test_a_part_changed_by_hand_is_used_and_not_replaced(data_dir, project, monkeypatch):
    song = make(data_dir)
    commands(monkeypatch, project, song, "clean", "consolidate", "restore")
    drum_map = load_drum_map(song.drum_map, None)
    by_hand = read_drum_midi(song.path(CONSOLIDATED), drum_map)
    by_hand.hits.append(Hit("cowbell", song.timeline().bar_beat_to_seconds(4, 2), 99))
    write_drum_midi(song.path(CONSOLIDATED), by_hand, drum_map)
    song.drum_subdivision = 4  # would make it again, if it were still the command's own
    built = build(song, project)
    assert "cowbell" in counts(built.performance)
    assert CONSOLIDATED not in built.files
    write_drum_midi(song.path(RESTORED), by_hand, drum_map)
    assert "changed by hand" in build(song, project).by_hand


def test_a_song_that_waits_for_its_recording_has_no_part(data_dir, project):
    assert build(make(data_dir, raw=False), project) is None


def test_a_part_written_from_nothing(data_dir, project):
    song = make(data_dir, SCRATCH, raw=False, drums_origin="programmed", drum_removals=[],
                sections=[Section("groove", 1, hats="run")])
    built = build(song, project)
    assert built.start == "scratch"
    assert counts(built.performance) == {"crash": 1, "tom_low": 1, "hihat_closed": 16 * 12}
    assert list(built.files) == [CONSOLIDATED, RESTORED]


def test_somebodys_own_midi_file_is_where_corrections_start(data_dir, project):
    song = make(data_dir, SCRATCH, raw=False, drums_origin="programmed", sections=[],
                drum_removals=[Removal(1, 1.0, "kick")], drum_additions=[])
    song.path("midi").mkdir(exist_ok=True)
    drum_map = load_drum_map(song.drum_map, None)
    timeline = song.timeline()
    theirs = DrumPerformance([Hit("kick", 0.0, 90), Hit("snare", timeline.bar_beat_to_seconds(1, 2),
                                                       90)], timeline)
    write_drum_midi(song.path(RESTORED), theirs, drum_map)
    built = build(song, project)
    assert (built.start, built.by_hand) == ("upload", "")
    assert counts(built.base) == {"kick": 1, "snare": 1}
    assert counts(built.performance) == {"snare": 1}


# ── the job ──────────────────────────────────────────────────────────────
@pytest.fixture
def jobs(client):
    yield client.app.state.jobs
    client.app.state.jobs.stop()


def run(jobs, ref, **params):
    row = jobs.enqueue(ref, "drums_rebuild", params, "Ada")
    assert jobs.wait_idle()
    return jobs.get(row.id)


def test_the_job_writes_the_part_and_says_how(client, jobs, data_dir, project):
    song = make(data_dir)
    row = run(jobs, MANLIO)
    assert (row.state, row.message[:27]) == ("done", "The new drum part is ready:")
    store = client.app.state.store
    assert store.history(MANLIO, RESTORED)[0].source == "job"
    assert build(load_song(song.dir), project).files == {}
    assert run(jobs, MANLIO).message.startswith("The drum part was up to date already")


def test_a_scratch_part_grows_one_correction_at_a_time(client, jobs, data_dir, project):
    song = make(data_dir, SCRATCH, raw=False, drums_origin="programmed", sections=[],
                drum_removals=[])
    assert run(jobs, SCRATCH).state == "done"
    song = load_song(song.dir)
    song.drum_additions = [Addition(1, 1.0, "kick", 100)]
    save_song(song, song.dir)
    assert run(jobs, SCRATCH).state == "done"
    assert counts(build(load_song(song.dir), project).performance) == {"kick": 1}


def test_an_uploaded_part_survives_its_corrections(client, jobs, data_dir, project):
    song = make(data_dir, SCRATCH, raw=False, drums_origin="programmed", sections=[],
                drum_additions=[Addition(2, 1.0, "crash", 100)], drum_removals=[])
    song.path("midi").mkdir(exist_ok=True)
    write_drum_midi(song.path(RESTORED), take(song), load_drum_map(song.drum_map, None))
    assert run(jobs, SCRATCH).state == "done"
    song = load_song(song.dir)
    song.drum_additions = []
    save_song(song, song.dir)
    assert run(jobs, SCRATCH).state == "done"
    built = build(load_song(song.dir), project)
    assert "crash" not in counts(built.performance) and built.start == "upload"
    # A second file somebody sends later is the new start, not a change to throw away.
    other = DrumPerformance([Hit("cowbell", 0.0, 90)], song.timeline())
    write_drum_midi(song.path(RESTORED), other, load_drum_map(song.drum_map, None))
    assert counts(build(load_song(song.dir), project).performance) == {"cowbell": 1}


def test_work_done_by_hand_is_left_alone_until_somebody_says_so(client, jobs, data_dir):
    song = make(data_dir)
    assert run(jobs, MANLIO).state == "done"
    shutil.copyfile(song.path(RAW), song.path(RESTORED))
    before = song.path(RESTORED).read_bytes()
    refused = run(jobs, MANLIO)
    assert refused.state == "failed" and "changed by hand" in refused.message
    assert song.path(RESTORED).read_bytes() == before
    assert run(jobs, MANLIO, replace=True).state == "done"
    assert song.path(RESTORED).read_bytes() != before


def test_a_song_without_a_part_says_what_is_missing(client, jobs, data_dir):
    make(data_dir, raw=False)
    row = run(jobs, MANLIO)
    assert row.state == "failed" and "recording first" in row.message


def test_a_field_a_stamp_predates_does_not_rebuild_the_part(song):
    """The review of 1c4034b: `drums/placement` joined the transcribe step's watch list, and
    every take stamped before it has no hash for it. Unset then and unset now is no change, or
    the first deploy rebuilds every song's part from a take nobody touched. Set, it is one."""
    from rambass.hosted.drum_jobs import _outdated
    from rambass.provenance import read_stamps, stamp, write_stamps

    path = song.path(RAW)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"take")
    stamp(song, path, step="drums transcribe", inputs=[])
    stamps = read_stamps(song)
    del stamps[RAW]["manifest"]["drums/placement"]
    write_stamps(song, stamps)
    assert not _outdated(song, RAW, read_stamps(song))

    song.drum_placement = "map"
    save_song(song)
    assert _outdated(song, RAW, read_stamps(song))


def test_every_hit_of_the_part_is_on_the_grid(data_dir, project, monkeypatch, capsys):
    """Paolo, 2026-12-24: the part goes to a humaniser (EZdrummer 3, BFD3), so it is strictly on
    the grid. A hit further than 0.35 of a step from a slot used to be left where it was played
    -- 24 of Manlio's final 1126 hits, 267 of Tutti In Fila's quantised take placed the old way.
    Snapped, Manlio's score against the reviewed part moved 3 -> 5. It is still named, so its
    slot gets a look."""
    song = make(data_dir, raw=False)
    timeline = song.timeline()
    step = 60.0 / song.bpm / song.drum_subdivision
    far = timeline.bar_beat_to_seconds(5, 2.0) + 0.45 * step
    take = DrumPerformance([Hit("kick", timeline.bar_beat_to_seconds(bar, 1.0), 100)
                            for bar in range(1, 17)] + [Hit("tom_low", far, 90)],
                           timeline, "take")
    song.path("midi").mkdir(exist_ok=True)
    write_drum_midi(song.path(RAW), take, load_drum_map(song.drum_map, None))
    built = build(load_song(song.dir), project)

    def off_grid(data):
        path = song.path("midi", "check.mid")
        path.write_bytes(data)
        part = read_drum_midi(path, load_drum_map(song.drum_map, None))
        return [h for h in part.hits
                if abs(h.time / step - round(h.time / step)) * step > 0.002]

    assert off_grid(built.files[QUANTIZED]) == []
    commands(monkeypatch, project, song, "clean")
    assert song.path(QUANTIZED).read_bytes() == built.files[QUANTIZED]
    said = capsys.readouterr().out
    assert "tom_low" in said and "check" in said


# ── held bars, and a take from a rounded tempo ───────────────────────────
def test_the_commands_hold_a_bar_as_the_site_does(data_dir, project, monkeypatch):
    held = {6: [(1.0, "kick", 90), (2.333, "crash", 101)]}
    song = make(data_dir, drum_held=held)
    built = build(song, project, even_out=True)
    commands(monkeypatch, project, song, "clean", "consolidate", "restore")
    assert song.path(RESTORED).read_bytes() == built.files[RESTORED]
    assert {(h.instrument, h.velocity) for h in built.performance.hits
            if song.timeline().seconds_to_bar_beat(h.time + 0.001)[0] == 6
            } >= {("kick", 90), ("crash", 101)}


def off_grid(performance, subdivision=4):
    quarters = [performance.timeline.seconds_to_quarters(h.time) * subdivision
                for h in performance.hits]
    return [q for q in quarters if abs(q - round(q)) > 0.02]


def test_a_part_written_at_116_03_is_on_the_grid_of_a_song_at_116(data_dir, project,
                                                                  monkeypatch):
    """Tutti In Fila: the quantized file, which nothing on the site may make again, sat ever
    further off the grid, and so did the kept bars in the evened-out file made from it. What
    evening out had put on the grid stays: nothing is voted again under somebody's corrections."""
    song = make(data_dir, bpm=116.0, bars=147, raw=False, drum_subdivision=4,
                sections=[Section("a", 1), Section("b", 73)], drum_additions=[],
                drum_removals=[Removal(100, 2.5, "kick")])
    fast, now = replace(song, bpm=116.03).timeline(), song.timeline()
    played = [Hit("kick", fast.bar_beat_to_seconds(bar, beat), 90)
              for bar in range(1, 148) for beat in (1, 2.5, 3)]
    song.path("midi").mkdir(exist_ok=True)
    drum_map = load_drum_map(song.drum_map, None)
    write_drum_midi(song.path(QUANTIZED), DrumPerformance(played, fast), drum_map)
    voted = Hit("snare", now.bar_beat_to_seconds(140, 4), 80)
    write_drum_midi(song.path(CONSOLIDATED), DrumPerformance([*played, voted], now), drum_map)
    provenance.stamp(song, song.path(CONSOLIDATED), step="drums consolidate",
                     inputs=[song.path(QUANTIZED)])
    built = build(song, project)
    assert off_grid(built.performance) == []
    assert CONSOLIDATED not in built.files
    assert counts(built.performance) == {"kick": 147 * 3 - 1, "snare": 1}
    commands(monkeypatch, project, song, "restore")
    assert song.path(RESTORED).read_bytes() == built.files[RESTORED]
