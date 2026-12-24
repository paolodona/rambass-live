"""Manifest round-tripping, validation and song lookup."""

from __future__ import annotations

import pytest
import yaml

from rambass.manifest import STAGES, Song, load_song, save_song
from rambass.project import ProjectError, slugify


def test_slugify_folds_italian_accents():
    assert slugify("Perché No") == "perche-no"
    assert slugify("L'Esercito Del Surf") == "l-esercito-del-surf"
    assert slugify("  Tutti In Fila!  ") == "tutti-in-fila"


def test_round_trip_preserves_everything(song, project):
    reloaded = load_song(song.dir)
    assert reloaded.title == song.title
    assert reloaded.bpm == song.bpm
    assert reloaded.count_in_bars == song.count_in_bars
    assert [s.name for s in reloaded.sections] == ["intro", "verse", "chorus"]
    assert reloaded.album == "tutti-in-fila"


def test_album_is_inferred_from_the_folder(song):
    data = yaml.safe_load((song.dir / "song.yaml").read_text())
    del data["album"]
    (song.dir / "song.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    assert load_song(song.dir).album == "tutti-in-fila"


def test_save_creates_the_song_subfolders(song):
    for sub in ("source", "stems", "midi", "render", "video"):
        assert (song.dir / sub).is_dir()


def test_find_song_dir_accepts_several_forms(project, song):
    for reference in (
        "03-tutti-in-fila",
        "tutti-in-fila/03-tutti-in-fila",
        str(song.dir),
    ):
        assert project.find_song_dir(reference) == song.dir.resolve()


def test_find_song_dir_reports_a_miss(project, song):
    with pytest.raises(ProjectError, match="no song matching"):
        project.find_song_dir("non-esiste")


def test_rejects_bad_drum_origin():
    with pytest.raises(ProjectError, match="drums.origin"):
        Song.from_dict({"title": "x", "drums": {"origin": "magic"}})


def test_rejects_invalid_gx100_memory():
    with pytest.raises(ProjectError, match="not a GX-100 memory"):
        Song.from_dict({
            "title": "x",
            "gx100": {"changes": [{"bar": 1, "memory": "U99-9"}]},
        })


def test_problems_flags_duplicate_sections_and_bad_channel():
    from rambass.manifest import Section

    item = Song.from_dict({"title": "x"})
    # Set the bad state directly: `from_dict` validates, and here we want to
    # exercise `problems()` on its own.
    item.sections = [Section("a", 5), Section("b", 5)]
    item.gx100_channel = 42
    problems = item.problems()
    assert any("both at bar 5" in p for p in problems)
    assert any("gx100.channel" in p for p in problems)


def test_total_bars_falls_back_to_sections():
    item = Song.from_dict({"title": "x", "sections": [{"name": "end", "bar": 40}]})
    assert item.bars == 0
    assert item.total_bars() == 48


def test_progress_ignores_not_applicable_stages(song):
    song.status["stems"] = "n/a"
    song.status["source"] = "done"
    done, total = song.progress()
    assert total == len(STAGES) - 1        # stems is n/a
    assert done == 1


def test_section_at_returns_the_current_section(song):
    assert song.section_at(1).name == "intro"
    assert song.section_at(12).name == "verse"
    assert song.section_at(99).name == "chorus"


def test_unknown_keys_survive_a_round_trip(song):
    data = yaml.safe_load((song.dir / "song.yaml").read_text())
    data["mixer_notes"] = "kick a bit loud"
    (song.dir / "song.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    reloaded = load_song(song.dir)
    assert reloaded.extra["mixer_notes"] == "kick a bit loud"
    save_song(reloaded)
    assert "mixer_notes" in yaml.safe_load((song.dir / "song.yaml").read_text())


def test_source_url_round_trips(song):
    song.source_url = "https://drive.google.com/file/d/abc/view"
    save_song(song)
    assert load_song(song.dir).source_url.endswith("/abc/view")


def test_backing_track_origin_marks_the_drum_pipeline_not_applicable():
    item = Song.from_dict({"title": "x", "drums": {"origin": "backing-track"}})
    status = item.default_status()
    for stage in ("stems", "drums_midi", "quantize", "kit"):
        assert status[stage] == "n/a"
    assert status["render"] == "todo"


def test_extracted_origin_keeps_the_whole_pipeline():
    status = Song.from_dict({"title": "x", "drums": {"origin": "extracted"}}).default_status()
    assert status["stems"] == "todo" and status["drums_midi"] == "todo"


def test_recorded_origin_only_skips_separation():
    status = Song.from_dict({"title": "x", "drums": {"origin": "recorded"}}).default_status()
    assert status["stems"] == "n/a"
    assert status["drums_midi"] == "todo"


def test_backing_track_round_trips_and_resolves(song):
    song.backing_track = "base.wav"
    save_song(song)
    reloaded = load_song(song.dir)
    assert reloaded.backing_track == "base.wav"
    assert reloaded.backing_track_path() is None      # not on disk yet
    (song.dir / "render" / "base.wav").write_bytes(b"RIFF")
    assert load_song(song.dir).backing_track_path().name == "base.wav"


def test_backing_track_falls_back_to_the_conventional_name(song):
    (song.dir / "render" / f"{song.slug}.wav").write_bytes(b"RIFF")
    assert load_song(song.dir).backing_track_path().name == f"{song.slug}.wav"


def test_progress_with_a_backing_track_ignores_the_drum_stages():
    item = Song.from_dict({
        "title": "x",
        "drums": {"origin": "backing-track"},
        "status": {"analyze": "done", "stems": "n/a", "drums_midi": "n/a",
                   "quantize": "n/a", "kit": "n/a"},
    })
    done, total = item.progress()
    assert total == len(STAGES) - 4        # the four drum stages are n/a
    assert done == 1


# ── a cappella: in the set, but nothing to produce ───────────────────────
def test_a_cappella_leaves_only_source_and_rehearsed():
    item = Song.from_dict({"title": "x", "drums": {"origin": "a-cappella"}})
    status = item.default_status()
    assert {s for s, v in status.items() if v != "n/a"} == {"source", "rehearsed"}
    item.status = status
    done, total = item.progress()
    assert total == 2


def test_a_cappella_is_a_valid_origin_and_round_trips(song):
    song.drums_origin = "a-cappella"
    save_song(song)
    assert load_song(song.dir).drums_origin == "a-cappella"


# ── excluded: cut from the show ──────────────────────────────────────────
def test_excluded_song_counts_for_nothing():
    """A cut song must not make the project look less finished than it is."""
    item = Song.from_dict({
        "title": "x",
        "excluded": {"from_set": True, "reason": "cut"},
    })
    assert item.excluded and item.exclude_reason == "cut"
    assert item.progress() == (0, 0)
    assert set(item.default_status().values()) == {"n/a"}


def test_excluded_round_trips(song):
    song.excluded = True
    song.exclude_reason = "no WAV master"
    save_song(song)
    reloaded = load_song(song.dir)
    assert reloaded.excluded is True
    assert reloaded.exclude_reason == "no WAV master"


def test_not_excluded_by_default(song):
    assert load_song(song.dir).excluded is False
    assert "excluded" not in yaml.safe_load((song.dir / "song.yaml").read_text())


def test_putting_a_song_back_in_the_set_actually_persists(song):
    """`excluded` must not leak into `extra`, or the stale copy is written back."""
    song.excluded = True
    song.exclude_reason = "cut"
    save_song(song)
    reloaded = load_song(song.dir)
    assert "excluded" not in reloaded.extra

    reloaded.excluded = False
    reloaded.exclude_reason = ""
    save_song(reloaded)
    assert load_song(song.dir).excluded is False


# ── drums.accents / drums.downbeat_boost ─────────────────────────────────────
#
# Same argument as drums.backbeat_velocity (docs/practice-tracks.md is not the
# place; see CLAUDE.md and tests/test_voicing.py for the precedent): a value
# only in `--accent-kick`/`--accent-snare`/`--downbeat-boost` is whoever last
# typed the command, and the next `drums clean` silently drops it. Declared in
# song.yaml it is in git, is reapplied every time, and shows up in `rambass
# stale` when it changes.


def test_accents_round_trip_through_song_yaml(project):
    directory = project.songs_dir / "a" / "01-a"
    item = Song(slug="a", title="A", bpm=60.0, directory=directory,
                drum_accents={"kick": 100, "snare": 90}, drum_downbeat_boost=10)
    save_song(item, directory)
    reloaded = load_song(directory)
    assert reloaded.drum_accents == {"kick": 100, "snare": 90}
    assert reloaded.drum_downbeat_boost == 10


def test_no_accents_means_trust_the_measured_contour(project):
    directory = project.songs_dir / "a" / "01-a"
    save_song(Song(slug="a", title="A", bpm=60.0, directory=directory), directory)
    reloaded = load_song(directory)
    assert reloaded.drum_accents == {}
    assert reloaded.drum_downbeat_boost == 0
    assert "accents" not in yaml.safe_load((directory / "song.yaml").read_text())["drums"]
    assert "downbeat_boost" not in yaml.safe_load(
        (directory / "song.yaml").read_text())["drums"]


def test_an_accent_naming_a_non_drum_instrument_is_refused():
    item = Song(slug="x", title="X", bpm=60.0, drum_accents={"tambourine": 90})
    assert not any("accents" in p for p in item.problems())
    item = Song(slug="x", title="X", bpm=60.0, drum_accents={"trumpet": 90})
    assert any("accents" in p for p in item.problems())


@pytest.mark.parametrize("value", [-1, 128, 200])
def test_an_accent_velocity_outside_the_midi_range_is_refused(value):
    item = Song(slug="x", title="X", bpm=60.0, drum_accents={"kick": value})
    assert any("accents" in problem for problem in item.problems())


# ── drums.placement ──────────────────────────────────────────────────────────
#
# Every song is placed by the beat map (Paolo, 2026-12-24: one rule for every song). `own`
# keeps a song on the transcription's own placement -- for a part reviewed on it -- and is
# declared here so the next re-transcription and the site's `drums_place` job both follow it.


def test_placement_defaults_to_the_map_and_is_not_written(project):
    directory = project.songs_dir / "a" / "01-a"
    save_song(Song(slug="a", title="A", bpm=60.0, directory=directory), directory)
    song = load_song(directory)
    assert song.drum_placement == "" and song.places_by_map
    assert "placement" not in (directory / "song.yaml").read_text(encoding="utf-8")


def test_placement_own_round_trips_and_is_not_by_the_map(project):
    directory = project.songs_dir / "a" / "01-a"
    save_song(Song(slug="a", title="A", bpm=60.0, directory=directory, drum_placement="own"),
              directory)
    song = load_song(directory)
    assert song.drum_placement == "own" and not song.places_by_map
    assert not song.problems()


def test_placement_by_the_map_round_trips(project):
    directory = project.songs_dir / "a" / "01-a"
    save_song(Song(slug="a", title="A", bpm=60.0, directory=directory, drum_placement="map"),
              directory)
    assert load_song(directory).drum_placement == "map"


def test_an_unknown_placement_is_a_problem(project):
    item = Song(slug="a", title="A", bpm=60.0, drum_placement="beats")
    assert any("drums.placement" in problem for problem in item.problems())
