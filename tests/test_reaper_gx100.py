"""Reaper build scripts and GX-100 patch changes."""

from __future__ import annotations

import mido
import pytest

from rambass.gx100 import (
    TOTAL_MEMORIES,
    ProgramMap,
    index_to_memory,
    load_program_map,
    memory_to_index,
    patch_sheet,
    resolve_patch_changes,
    write_patch_midi,
)
from rambass.manifest import PatchChange, load_song, save_song
from rambass.project import ProjectError
from rambass.reaper import build_setlist_script, build_song_script, project_length_seconds


# ── build script ─────────────────────────────────────────────────────────
def _records(script, kind):
    return [r for r in script.records if r[0] == kind]


def test_build_script_starts_the_tempo_at_time_zero(song):
    """Otherwise the count-in would sit at Reaper's default tempo."""
    script = build_song_script(song)
    tempos = _records(script, "TEMPO")
    assert tempos[0] == ("TEMPO", "0", "120", "4", "4")


def test_build_script_places_markers_in_audio_time(song):
    script = build_song_script(song)
    markers = {r[2]: float(r[1]) for r in _records(script, "MARKER")}
    assert markers["BAR 1"] == pytest.approx(4.0)      # two bars of count-in
    assert markers["11.1 verse"] == pytest.approx(4.0 + 16.0)


def test_marker_labels_use_the_reaper_bar_not_the_musical_one(song):
    """The marker sits in Reaper's timeline, so it is numbered in Reaper's
    bars: musical bar + count_in.bars. A marker reading "9. verse" parked at
    ruler position 11 is exactly the confusion this numbering exists to stop --
    Paolo reads the ruler, so the marker list has to match it."""
    assert song.count_in_bars == 2
    labels = [r[2] for r in _records(build_song_script(song), "MARKER")]
    assert "11.1 verse" in labels         # section at musical bar 9
    assert "3.1 intro" in labels          # section at musical bar 1
    assert "19.1 chorus" in labels        # section at musical bar 17
    assert not [x for x in labels if x.startswith(("9.", "1.", "17."))]


def test_marker_labels_follow_a_changed_count_in(song, project):
    """Storage is musical, so the label moves with count_in and the section
    does not. Storing the ruler number instead would slide the music."""
    song.count_in_bars = 4
    save_song(song, song.dir)
    labels = [r[2] for r in _records(build_song_script(load_song(song.dir)), "MARKER")]
    assert "13.1 verse" in labels         # still musical bar 9
    assert "5.1 intro" in labels


def test_regions_are_named_without_a_bar_number(song):
    """Regions carry the name only -- the region playlist is navigated by
    name, and a number there would be a second thing to keep in step."""
    regions = [r[3] for r in _records(build_song_script(song), "REGION")]
    assert regions == ["intro", "verse", "chorus"]


def test_build_script_regions_span_to_the_next_section(song):
    script = build_song_script(song)
    regions = {r[3]: (float(r[1]), float(r[2])) for r in _records(script, "REGION")}
    assert regions["intro"] == (pytest.approx(4.0), pytest.approx(20.0))
    # the last section runs to the end of the song (32 bars + count-in)
    assert regions["chorus"][1] == pytest.approx(4.0 + 64.0)


def test_build_script_skips_media_that_is_not_there(song):
    script = build_song_script(song)
    assert not _records(script, "ITEM")
    assert not _records(script, "MIDI")


def test_build_script_places_the_two_stems_on_their_own_tracks(song):
    """Sticks at zero; the click starts with the song, so they never overlap."""
    sticks = song.path("render", "sticks.wav")
    click = song.path("render", "click.wav")
    base = song.path("render", "base.wav")
    for path in (sticks, click, base):
        path.write_bytes(b"RIFF")

    script = build_song_script(song, sticks_wav=sticks, click_wav=click, backing_wav=base)
    placed = {r[1]: float(r[3]) for r in _records(script, "ITEM")}
    assert placed["STICKS"] == pytest.approx(0.0)
    assert placed["CLICK"] == pytest.approx(4.0)      # two bars of count-in at 120
    assert placed["BACKING"] == pytest.approx(4.0)


def test_build_script_mutes_the_click_but_not_the_sticks(song):
    """The click must never reach front of house; the sticks may."""
    script = build_song_script(song)
    muted = {r[1] for r in _records(script, "MUTE")}
    assert "CLICK" in muted
    assert "STICKS" not in muted
    assert "BACKING" not in muted


def test_setlist_script_also_mutes_the_click(song):
    script = build_setlist_script([song])
    assert ("MUTE", "CLICK", "1") in script.records
    names = [r[1] for r in _records(script, "TRACK")]
    assert names[:3] == ["STICKS", "BACKING", "CLICK"]


def test_build_script_can_leave_out_the_reference_tracks(song):
    lean = build_song_script(song, include_reference=False)
    names = [r[1] for r in _records(lean, "TRACK")]
    assert "CLICK" in names and "DRUMS MIDI" in names
    assert not any(n.startswith("ALBUM") for n in names)


def test_build_script_rejects_tabs_in_a_field(song):
    song.title = "bad\ttitle"
    with pytest.raises(ValueError, match="tabs"):
        build_song_script(song)


def test_build_script_renders_with_a_header(song):
    text = build_song_script(song).render("hello")
    assert text.startswith("# rambass reaper build script v1")
    assert "# hello" in text
    assert text.endswith("\n")


def test_project_length_includes_the_count_in(song):
    assert project_length_seconds(song) == pytest.approx(4.0 + 64.0)


def test_setlist_script_lays_songs_out_end_to_end(song):
    script = build_setlist_script([song, song], gap_seconds=2.0)
    regions = _records(script, "REGION")
    assert len(regions) == 2
    first_end = float(regions[0][2])
    second_start = float(regions[1][1])
    assert second_start == pytest.approx(first_end + 2.0)


# ── GX-100 memory arithmetic ─────────────────────────────────────────────
@pytest.mark.parametrize(
    ("memory", "index"),
    [("U01-1", 0), ("U01-4", 3), ("U02-1", 4), ("U32-4", 127),
     ("U33-1", 128), ("U50-4", 199), ("P01-1", 200), ("P25-4", 299)],
)
def test_memory_index_round_trip(memory, index):
    assert memory_to_index(memory) == index
    assert index_to_memory(index) == memory


@pytest.mark.parametrize("bad", ["U51-1", "U01-5", "P26-1", "X01-1", "U1", "", "U01"])
def test_rejects_impossible_memory_names(bad):
    with pytest.raises(ProjectError):
        memory_to_index(bad)


def test_index_to_memory_covers_exactly_the_addressable_range():
    assert index_to_memory(TOTAL_MEMORIES - 1) == "P25-4"
    with pytest.raises(ProjectError):
        index_to_memory(TOTAL_MEMORIES)


def test_sequential_program_map_slots():
    program_map = ProgramMap()
    assert program_map.slot_for("U01-1") == (0, 0)
    assert program_map.slot_for("U32-4") == (0, 127)


def test_explicit_assignments_win_over_the_sequential_default():
    program_map = ProgramMap(assignments={(0, 7): "U01-1"})
    assert program_map.slot_for("U01-1") == (0, 7)
    assert program_map.memory_for(0, 7) == "U01-1"


@pytest.mark.parametrize("program_map, memory", [
    (ProgramMap(), "U33-1"),
    (ProgramMap(), "P01-1"),
    (ProgramMap(assignments={(1, 9): "U04-2"}), "U04-2"),
])
def test_a_memory_that_would_need_bank_select_is_refused(program_map, memory):
    with pytest.raises(ProjectError, match="Bank Select"):
        program_map.slot_for(memory)


def test_the_table_lists_only_what_can_be_sent():
    rows = ProgramMap().table()
    assert rows[0] == (0, 0, "U01-1") and rows[-1] == (0, 127, "U32-4")
    assert len(rows) == 128


def test_strict_map_refuses_unlisted_memories():
    program_map = ProgramMap(assignments={(0, 0): "U01-1"}, sequential_default=False)
    with pytest.raises(ProjectError, match="not in the GX-100 program map"):
        program_map.slot_for("U09-2")


def test_load_program_map_reads_config(project):
    (project.config_dir / "gx100.yaml").write_text(
        "channel: 5\nsequential_default: false\n"
        "assignments:\n  - {bank: 0, pc: 9, memory: u04-2}\n",
        encoding="utf-8",
    )
    program_map = load_program_map(project)
    assert program_map.channel == 5
    assert program_map.sequential_default is False
    assert program_map.slot_for("U04-2") == (0, 9)


def test_load_program_map_rejects_an_out_of_range_bank(project):
    (project.config_dir / "gx100.yaml").write_text(
        "assignments:\n  - {bank: 9, pc: 0, memory: U01-1}\n", encoding="utf-8"
    )
    with pytest.raises(ProjectError, match="bank must be"):
        load_program_map(project)


# ── GX-100 MIDI output ───────────────────────────────────────────────────
def test_patch_midi_is_program_changes_and_never_bank_select(song, tmp_path):
    song.patch_changes = [
        PatchChange(bar=1, memory="U01-1", name="clean"),
        PatchChange(bar=9, memory="U32-4", name="lead"),
    ]
    save_song(song)
    path, events = write_patch_midi(tmp_path / "gx.mid", song, ProgramMap())

    assert [(e.bank, e.program) for e in events] == [(0, 0), (0, 127)]
    messages = [m for m in mido.MidiFile(path).tracks[0] if not m.is_meta]
    assert [(m.type, m.program) for m in messages] == [
        ("program_change", 0), ("program_change", 127)]


def test_patch_midi_uses_the_songs_channel(song, tmp_path):
    song.gx100_channel = 4
    song.patch_changes = [PatchChange(bar=1, memory="U01-1")]
    path, _ = write_patch_midi(tmp_path / "gx.mid", song, ProgramMap())
    channels = {m.channel for m in mido.MidiFile(path).tracks[0] if not m.is_meta}
    assert channels == {3}


def test_patch_changes_are_sent_early_but_never_before_zero(song, tmp_path):
    song.patch_changes = [
        PatchChange(bar=1, memory="U01-1"),
        PatchChange(bar=5, memory="U01-2"),
    ]
    _, events = write_patch_midi(
        tmp_path / "gx.mid", song, ProgramMap(), lead_ms=200.0
    )
    timeline = song.timeline()
    # events carry the *musical* position; the lead is applied when writing ticks
    assert events[1].seconds == pytest.approx(timeline.bar_beat_to_seconds(5))

    path, _ = write_patch_midi(tmp_path / "g2.mid", song, ProgramMap(), lead_ms=200.0)
    midi = mido.MidiFile(path)
    ticks = [m.time for m in midi.tracks[0] if m.type == "program_change"]
    assert ticks[0] == 0        # bar 1 cannot be pulled earlier than the start


def test_resolve_patch_changes_sorts_by_bar(song):
    song.patch_changes = [
        PatchChange(bar=17, memory="U02-1"),
        PatchChange(bar=1, memory="U01-1"),
    ]
    bars = [e.bar for e in resolve_patch_changes(song, ProgramMap())]
    assert bars == [1, 17]


def test_patch_sheet_lists_every_change(song):
    song.patch_changes = [PatchChange(bar=9, memory="U02-3", name="crunch")]
    text = patch_sheet([song], ProgramMap())
    assert "Tutti In Fila" in text
    assert "`U02-3`" in text
    assert "crunch" in text


def test_patch_sheet_says_so_when_nothing_is_programmed(song):
    assert "no patch changes programmed yet" in patch_sheet([song], ProgramMap())


def test_describe_surfaces_the_notes_and_the_backing_track(song):
    from rambass.reaper import describe

    song.notes = "base review: signed off. Missing the count-in."
    song.backing_track = "Il Phurgone_Mix_2 BASE.wav"
    text = describe(song.timeline(), song)
    assert "notes" in text
    assert "Missing the count-in" in text
    assert "Il Phurgone_Mix_2 BASE.wav" in text
    assert "not on disk yet" in text


# ── assembling the whole show ────────────────────────────────────────────
def _stub_artifacts(song, *, backing=True, sticks=True, click=True,
                    gx100=True, video=True, card=False):
    """Create the files the show project looks for."""
    if backing:
        song.backing_track = "base.wav"
        (song.dir / "render" / "base.wav").write_bytes(b"RIFF")
    if sticks:
        (song.dir / "render" / "sticks.wav").write_bytes(b"RIFF")
    if click:
        (song.dir / "render" / "click.wav").write_bytes(b"RIFF")
    if gx100:
        (song.dir / "midi").mkdir(exist_ok=True)
        (song.dir / "midi" / "gx100.mid").write_bytes(b"MThd")
    if video:
        (song.dir / "video").mkdir(exist_ok=True)
        (song.dir / "video" / f"{song.slug}.mp4").write_bytes(b"\x00")
    if card:
        (song.dir / "video").mkdir(exist_ok=True)
        (song.dir / "video" / f"{song.slug}-card.png").write_bytes(b"\x89PNG")


def test_song_artifacts_reports_only_what_exists(song):
    from rambass.reaper import song_artifacts

    assert song_artifacts(song) == {}
    _stub_artifacts(song, video=False)
    found = song_artifacts(song)
    assert set(found) == {"backing", "sticks", "click", "gx100"}


def test_the_show_places_every_per_song_artifact_in_its_region(song):
    """The whole point of the show project — a region has to carry everything."""
    _stub_artifacts(song)
    script = build_setlist_script([song], measure=lambda p: 100.0)

    items = {r[1]: float(r[3]) for r in _records(script, "ITEM")}
    midi = {r[1]: float(r[3]) for r in _records(script, "MIDI")}
    # count-in at the region start, everything musical after it
    assert items["STICKS"] == pytest.approx(0.0)
    assert items["BACKING"] == pytest.approx(4.0)
    assert items["CLICK"] == pytest.approx(4.0)
    assert midi["GX-100 MIDI"] == pytest.approx(4.0)
    # The lyric video runs on the audio clock, so it already contains the
    # count-in and has to start with the region — where the transport parks.
    assert items["VIDEO"] == pytest.approx(0.0)


def test_the_video_track_never_gets_two_items_for_one_song(song):
    """A card *and* a lyric video is not a compositing question to answer."""
    _stub_artifacts(song, card=True)
    script = build_setlist_script([song], measure=lambda p: 100.0)
    video_items = [r for r in _records(script, "ITEM") if r[1] == "VIDEO"]
    assert len(video_items) == 1
    assert video_items[0][2].endswith(".mp4")      # the lyric video wins


def test_a_song_with_only_a_card_gets_it_held_for_the_whole_region(song):
    """No lyric video: the still is the screen, so it has to be given a length."""
    from rambass.reaper import plan_show

    _stub_artifacts(song, video=False, card=True)
    slot = plan_show([song], measure=lambda p: 100.0)[0]
    script = build_setlist_script([song], measure=lambda p: 100.0)
    video_items = [r for r in _records(script, "ITEM") if r[1] == "VIDEO"]
    assert len(video_items) == 1
    assert video_items[0][2].endswith("-card.png")
    assert float(video_items[0][4]) == pytest.approx(slot.length)


def test_an_a_cappella_song_only_ever_needs_a_screen(song):
    """The two unaccompanied numbers were decided to have nothing to build."""
    from rambass.reaper import plan_show, required_artifacts

    song.drums_origin = "a-cappella"
    assert required_artifacts(song) == ("screen",)
    assert set(plan_show([song])[0].missing) == {"screen"}

    _stub_artifacts(song, backing=False, sticks=False, click=False,
                    gx100=False, video=False, card=True)
    assert plan_show([song])[0].missing == []


def test_the_show_mutes_the_click_and_not_the_sticks(song):
    script = build_setlist_script([song], measure=lambda p: 100.0)
    muted = {r[1] for r in _records(script, "MUTE")}
    assert muted == {"CLICK"}


def test_region_length_uses_the_real_audio_when_it_can(song):
    from rambass.reaper import plan_show

    _stub_artifacts(song)
    slot = plan_show([song], measure=lambda p: 200.0)[0]
    assert slot.measured is True
    assert slot.length == pytest.approx(4.0 + 200.0)   # count-in plus the audio


def test_region_length_falls_back_to_bars_and_says_so(song):
    from rambass.reaper import plan_show

    _stub_artifacts(song)
    slot = plan_show([song], measure=lambda p: None)[0]
    assert slot.measured is False
    script = build_setlist_script([song], measure=lambda p: None)
    assert any("length is a guess" in r[1] for r in _records(script, "NOTE"))


def test_a_video_longer_than_the_guess_does_not_run_into_the_next_song(song):
    """Bars not counted yet, video made already: seen on the first export with one."""
    from rambass.reaper import plan_show

    _stub_artifacts(song, backing=False)
    slots = plan_show([song, song], measure=lambda p: 500.0 if p.suffix == ".mp4" else None)
    assert slots[0].length == pytest.approx(500.0) and not slots[0].measured
    assert slots[1].start >= 500.0


def test_a_song_with_nothing_built_still_gets_a_region(song):
    """The order has to stay visible while the songs are still being made."""
    script = build_setlist_script([song], measure=lambda p: None)
    regions = _records(script, "REGION")
    assert len(regions) == 1
    assert any("still missing" in r[1] for r in _records(script, "NOTE"))


def test_missing_lists_what_a_song_still_needs(song):
    from rambass.reaper import plan_show

    _stub_artifacts(song, gx100=False, sticks=False, video=False)
    assert set(plan_show([song])[0].missing) == {"sticks", "gx100", "screen"}


def test_songs_are_laid_out_end_to_end_with_a_gap(song):
    from rambass.reaper import plan_show

    _stub_artifacts(song)
    slots = plan_show([song, song], gap_seconds=5.0, measure=lambda p: 60.0)
    assert slots[0].start == pytest.approx(0.0)
    assert slots[1].start == pytest.approx(slots[0].length + 5.0)


def test_reordering_changes_only_the_show_script(song, project):
    """Reordering must cost a rebuild, not per-song work."""
    from rambass.manifest import save_song

    other = project.songs_dir / "tutti-in-fila" / "04-altra"
    second = load_song(song.dir)
    second.slug, second.title, second.track = "altra", "Altra", 4
    save_song(second, other)
    second = load_song(other)
    _stub_artifacts(song)
    _stub_artifacts(second)

    forward = build_setlist_script([song, second], measure=lambda p: 60.0)
    reversed_ = build_setlist_script([second, song], measure=lambda p: 60.0)

    names = lambda s: [r[3] for r in s.records if r[0] == "REGION"]  # noqa: E731
    assert names(forward) != names(reversed_)
    assert [n.split(" ", 1)[1] for n in names(forward)] == ["Tutti In Fila", "Altra"]
    assert [n.split(" ", 1)[1] for n in names(reversed_)] == ["Altra", "Tutti In Fila"]


def test_video_can_be_left_out(song):
    _stub_artifacts(song)
    script = build_setlist_script([song], include_video=False, measure=lambda p: 60.0)
    assert "VIDEO" not in {r[1] for r in _records(script, "TRACK")}
    assert "VIDEO" not in {r[1] for r in _records(script, "ITEM")}
