"""One Reaper project per song: made by itself and kept up to date in one file, in Drive too."""

from __future__ import annotations

import pytest
from hosted_helpers import MANLIO, TONNO
from test_drive_sync import AUDIO, SONG, Rig
from test_drums_build import make as make_song
from test_show import sound

from rambass.hosted.drive import names
from rambass.hosted.errors import ApiError
from rambass.hosted.jobs import Jobs
from rambass.hosted.reaper_jobs import KIND, SITE, at_start, keep_current
from rambass.hosted.uploads import Uploads
from rambass.manifest import load_song
from rambass.reaper import parse_rpp

PATH = "reaper/manlio.RPP"
DRIVE = (*SONG, "Reaper", "manlio.RPP")


@pytest.fixture
def live(data_dir, engine, songs, tmp_path) -> Rig:
    make_song(data_dir)
    rig = Rig(data_dir, engine)
    rig.jobs = Jobs(engine, rig.store, Uploads(data_dir / "up", engine, rig.store, 1 << 20))
    boot = rig.boot

    def with_jobs():
        boot()
        rig.store.subscribe(rig.jobs.on_change)
        rig.sync.on_names.append(lambda ref: keep_current(rig.jobs, ref, SITE))

    rig.boot = with_jobs
    with_jobs()
    rig.ready()
    rig.wav = lambda seconds: (sound(tmp_path / "x.wav", seconds),
                               (tmp_path / "x.wav").read_bytes())[1]
    yield rig
    rig.jobs.stop()


def ask(live, ref=MANLIO):
    live.jobs.enqueue(ref, KIND, {}, "Ada")
    assert live.jobs.wait_idle(30)
    row = next(r for r in live.jobs.of_song(ref) if r.kind == KIND)
    assert row.state == "done", row.message
    return row


def settle(live):
    for _ in range(3):
        assert live.jobs.wait_idle(30)
        live.run()
    assert live.jobs.wait_idle(30)


def items(data, name):
    return parse_rpp(data.decode()).track(name).items


def test_it_goes_to_drive_and_finds_its_files_there(live):
    live.write("render/sticks.wav", live.wav(4))
    live.write("stems/bass.wav", live.wav(30))
    ask(live)
    settle(live)
    there = live.drive.find(*DRIVE).data
    assert there == live.read(PATH)
    assert items(there, "COUNT-IN")[0].source_file == "../Audio/sticks.wav"
    assert items(there, "REF bass")[0].source_file == "../Audio/Stems/bass.wav"
    assert live.drive.listing(live.drive.find(*SONG, "Reaper")) == ["manlio.RPP"]


def test_without_a_count_in_it_gets_sticks_that_follow_the_bars(live):
    """Paolo: "You can create a dummy count in until we do the real one"."""
    def song():
        return load_song(live.store.path(MANLIO, "song.yaml").parent)

    def bars(n):
        import re

        text = live.store.path(MANLIO, "song.yaml").read_text(encoding="utf-8")
        text = re.sub(r"\ncount_in:\n(  .*\n)*", "\n", text) + f"\ncount_in:\n  bars: {n}\n"
        live.write("song.yaml", text.encode())
        return song().timeline().count_in_seconds

    ask(live)
    settle(live)
    [item] = items(live.read(PATH), "COUNT-IN")
    assert item.source_file == "../Audio/sticks.wav"
    assert item.length == pytest.approx(song().timeline().count_in_seconds, abs=0.3)
    seconds = bars(1)
    settle(live)
    [item] = items(live.read(PATH), "COUNT-IN")
    assert item.length == pytest.approx(seconds, abs=0.3)
    live.write("render/sticks.wav", live.wav(3))
    seconds = bars(2)
    settle(live)
    assert items(live.read(PATH), "COUNT-IN")[0].length == 3, "somebody's own file stays"


def test_a_new_backing_track_reaches_the_same_file_by_itself(live):
    ask(live)
    settle(live)
    item = live.drive.find(*DRIVE)
    live.write("render/guitars.wav", live.wav(20))
    settle(live)
    assert items(item.data, "guitars")[0].length == 20
    assert live.drive.listing(live.drive.find(*SONG, "Reaper")) == ["manlio.RPP"]
    assert live.status()["attention"] == []


def test_every_song_gets_one_without_being_asked(live):
    """Paolo: for some songs the backing track is made *in* the project, so it cannot wait
    for there to be one, nor for somebody to press a button."""
    at_start(live.jobs)
    settle(live)
    assert live.drive.find(*DRIVE).data == live.read(PATH)
    assert parse_rpp(live.read(PATH).decode()).track("DRUMS MIDI")
    for ref in live.store.refs():
        name = names.project_path(ref)
        assert (live.store.version(ref, name) is None) == (ref == TONNO), ref


def test_a_change_to_a_song_is_enough_to_make_it(live):
    live.write("render/guitars.wav", live.wav(20))
    settle(live)
    assert items(live.read(PATH), "guitars")[0].length == 20


def test_work_saved_in_reaper_while_the_site_changed_it_too_keeps_both(live):
    ask(live)
    settle(live)
    item = live.drive.find(*DRIVE)
    saved = item.data.replace(b"  TEMPO ", b"  MARKER 99 7 \"my note\" 0 0 1 R {CCCC}\r\n  TEMPO ")
    live.write("render/guitars.wav", live.wav(20))
    assert live.jobs.wait_idle(30)      # the site's side is in the site's copy...
    live.drive.person_edits(item, saved)  # ...when an older one is saved in Reaper
    settle(live)
    assert b"my note" in item.data and items(item.data, "guitars")
    assert item.data == live.read(PATH)
    assert live.status()["attention"] == []
    before = len(item.revisions)
    settle(live)
    assert len(item.revisions) == before  # and that is the end of it


def test_saving_in_reaper_alone_is_not_answered_with_a_new_version(live):
    ask(live)
    settle(live)
    item = live.drive.find(*DRIVE)
    saved = item.data.replace(b"  TEMPO ", b"  ZOOM 5 0 0\r\n  TEMPO ")
    live.drive.person_edits(item, saved)
    settle(live)
    assert item.data == saved == live.read(PATH)


def test_a_project_of_that_name_that_a_person_made_is_never_written(live):
    theirs = live.drive.person_adds("manlio.RPP", live.drive.find(*SONG, "Reaper").id,
                                    b"<REAPER_PROJECT 0.1\n>\n")
    settle(live)
    row = next(r for r in live.jobs.of_song(MANLIO) if r.kind == KIND)
    assert row.state == "failed" and "not made by the app" in row.message
    assert theirs.data == b"<REAPER_PROJECT 0.1\n>\n"


def test_one_that_was_deleted_in_drive_can_be_put_back(live):
    ask(live)
    settle(live)
    live.drive.person_deletes(live.drive.find(*DRIVE))
    live.run(seconds=3601)
    live.ask("put_back", PATH)
    settle(live)
    assert live.drive.find(*DRIVE).data == live.read(PATH)


def test_two_files_that_want_one_name_are_told_apart(live):
    live.write("source/manlio.wav", live.wav(30))
    live.write("render/manlio.wav", live.wav(20))
    ask(live)
    settle(live)
    data = live.drive.find(*DRIVE).data
    assert items(data, "REF mix")[0].source_file == "../Audio/manlio.wav"
    assert items(data, "BOUNCE (finished mix)")[0].source_file == "../Audio/manlio (render).wav"


def test_a_file_somebody_renames_in_drive_is_still_found(live):
    live.write("stems/bass.wav", live.wav(30))
    ask(live)
    settle(live)
    item = live.drive.find(*AUDIO, "Stems", "bass.wav")
    item.name = "the bass.wav"
    live.drive.person_edits(item, item.data)
    live.sync.check_now()
    settle(live)
    assert items(live.read(PATH), "REF bass")[0].source_file == "../Audio/Stems/the bass.wav"


def test_a_song_without_a_backing_track_needs_none(live):
    with pytest.raises(ApiError, match="without a backing track"):
        live.jobs.enqueue(TONNO, KIND, {}, "Ada")
