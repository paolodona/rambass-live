"""The sync against an in-memory Drive: what goes up, what comes down, what is left alone."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from hosted_helpers import MANLIO, SUPERMAN
from sqlmodel import Session, select

from rambass.hosted.drive import client as drive_client
from rambass.hosted.drive.engine import DriveSync
from rambass.hosted.drive.fake import READER_EMAIL, FakeDrive, error
from rambass.hosted.drive.models import DriveFile, DriveFolder, DriveSeen, DriveState
from rambass.hosted.drive.secrets import SERVICE_ACCOUNT, TOKEN
from rambass.hosted.store import Store

PEM = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption()).decode()
KEY = {"type": "service_account", "client_email": READER_EMAIL, "private_key": PEM,
       "private_key_id": "k1"}
SONG = ("Rambass Live", "Songs", "02 Manlio")
AUDIO = (*SONG, "Audio")


class Rig:
    """The site's side: a real store, the sync, a clock that only moves when told to."""

    def __init__(self, data_dir, engine):
        self.data_dir, self.engine = data_dir, engine
        self.drive = FakeDrive()
        self.store = Store(data_dir / "project", data_dir / "blobs", engine)
        self.now = 1_000_000.0
        self.slept: list[float] = []
        self.boot()
        self.sync.secrets.write(TOKEN, {"refresh_token": FakeDrive.REFRESH})
        self.sync.secrets.write(SERVICE_ACCOUNT, KEY)

    def boot(self):
        """A server start: everything not on disk is forgotten."""
        self.sync = DriveSync(
            SimpleNamespace(data_dir=self.data_dir, google_client_id="id",
                            google_client_secret="secret"),
            self.engine, self.store, http=self.drive.http(), clock=lambda: self.now,
            sleep=self.slept.append)
        self.store._listeners[:] = [self.sync.on_store_change]

    def run(self, seconds: float = 61, times: int = 2):
        """Minutes pass. Twice, because the first round may only mark what the next one does."""
        for _ in range(times):
            self.now += seconds
            self.sync.run_once()

    def ready(self):
        self.sync.run_once()
        self.drive.share(self.drive.find("Rambass Live"))
        self.sync.check_now()
        self.run()
        assert self.sync.problems == {}
        return self

    def write(self, path, data, ref=MANLIO, author="a@example.com"):
        return self.store.write(ref, path, data, author=author,
                                base_version=self.store.version(ref, path))

    def read(self, path, ref=MANLIO):
        return self.store.path(ref, path).read_bytes()

    def link(self, path, ref=MANLIO) -> DriveFile:
        with Session(self.engine) as db:
            return db.exec(select(DriveFile).where(
                DriveFile.ref == ref, DriveFile.path == path)).one()

    def status(self):
        return self.sync.status(admin=True)

    def ask(self, action, path=None):
        entry = next(a for a in self.status()["attention"] if path in (None, a["path"]))
        assert action in [a["action"] for a in entry["actions"]]
        self.sync.ask(entry["id"], action)
        self.sync.run_once()


@pytest.fixture
def rig(data_dir, engine, songs) -> Rig:
    return Rig(data_dir, engine)


@pytest.fixture
def live(rig) -> Rig:
    return rig.ready()


# folders ------------------------------------------------------------------------------------


def test_the_folders_are_made_once(rig):
    rig.sync.run_once()
    d = rig.drive
    assert d.listing(d.find("Rambass Live")) == ["Inbox", "Show", "Songs"]
    assert d.listing(d.find(*SONG)) == ["Audio", "Lyrics", "MIDI", "Practice", "Reaper", "Video"]
    assert not d.all("Rambass Live", "Songs", "10 Solero")  # cut from the show
    before = len(d.items)
    rig.boot()
    rig.run()
    assert len(d.items) == before


def test_a_crash_while_making_a_folder_does_not_make_two(rig):
    real, state = rig.drive.fault, {"left": 1}

    def lose_the_answer(request):
        if request.method == "POST" and request.url.path == "/drive/v3/files" and state["left"]:
            state["left"] = 0
            rig.drive.fault = real
            rig.drive.handle(request)
            raise KeyboardInterrupt  # the process died before the answer was stored
        return None

    rig.drive.fault = lose_the_answer
    with pytest.raises(KeyboardInterrupt):
        rig.sync.run_once()
    rig.boot()
    rig.sync.run_once()
    assert len(rig.drive.all("Rambass Live")) == 1


def test_the_folder_is_found_by_id_after_it_was_moved_and_renamed(live):
    root = live.drive.find("Rambass Live")
    band = live.drive.person_adds("Band", "my-drive", mime=drive_client.FOLDER_MIME)
    root.parent, root.name = band.id, "Live stuff"
    live.drive._touch(root)
    live.write("midi/a.mid", b"one")
    live.run()
    assert not live.drive.all("Rambass Live")
    assert live.link("midi/a.mid").state == "synced"
    assert next(i for i in live.drive.items.values() if i.name == "a.mid").data == b"one"


# one flat list, numbered as the set is -----------------------------------------------------


def set_order(rig, *refs):
    path = rig.store.project.setlists_dir / "gig.yaml"
    path.write_text("name: The gig\nsongs:\n" + "".join(f"  - {r}\n" for r in refs),
                    encoding="utf-8")


def songs_folder(rig):
    return rig.drive.listing(rig.drive.find("Rambass Live", "Songs"))


def test_the_songs_are_one_list_numbered_as_the_set_is(rig):
    rig.sync.run_once()
    # Tonno is in no setlist, so it has no number; the cut song has no folder.
    assert songs_folder(rig) == ["01 Superman", "02 Manlio", "Tonno"]


def test_a_new_running_order_renames_the_folders_and_keeps_what_is_in_them(live):
    live.write("midi/a.mid", b"one")
    live.run()
    before = live.drive.find(*SONG).id
    mine = live.drive.person_adds("notes.txt", live.drive.find(*SONG).id)
    set_order(live, MANLIO, SUPERMAN)
    live.run()
    assert songs_folder(live) == ["01 Manlio", "02 Superman", "Tonno"]
    assert live.drive.find("Rambass Live", "Songs", "01 Manlio").id == before
    assert mine.parent == before
    assert live.link("midi/a.mid").state == "synced"


def test_no_usable_setlist_takes_no_number_away(live):
    (live.store.project.setlists_dir / "gig.yaml").unlink()
    live.run()
    assert "02 Manlio" in songs_folder(live)


def album_layout(rig):
    """The folders as the site made them until 2026-12: Songs/<Album>/<nn Title>."""
    songs = rig.drive.find("Rambass Live", "Songs")
    song = rig.drive.find(*SONG)
    with Session(rig.engine) as db:
        row = db.get(DriveFolder, song.id)
        album = rig.drive.new_id()
        rig.sync.writer().create_folder(album, "Tutti in Fila", songs.id)
        db.add(DriveFolder(folder_id=album, key="album:tutti-in-fila", name="Tutti in Fila",
                           parent_id=songs.id, made=1))
        row.parent_id, row.name = album, "09 Manlio"
        db.add(row)
        db.commit()
    song.parent, song.name = album, "09 Manlio"
    return album


def test_the_old_album_folders_are_emptied_into_the_list_and_binned(live):
    album = album_layout(live)
    live.run()
    assert songs_folder(live) == ["01 Superman", "02 Manlio", "Tonno"]
    assert live.drive.items[album].trashed


def test_an_album_folder_somebody_put_something_in_is_left_alone(live):
    album = album_layout(live)
    theirs = live.drive.person_adds("cover art.jpg", album)
    live.run()
    assert "02 Manlio" in songs_folder(live)
    assert not live.drive.items[album].trashed and not theirs.trashed


# the show for the player -----------------------------------------------------------------


def shown(rig):
    return json.loads(rig.drive.find("Rambass Live", "Show", "gig.json").data)


def test_the_player_finds_the_show_and_all_its_files_in_drive(live):
    show = shown(live)
    assert show["setlist"] == "gig"
    where = {d["sha256"]: d["path"] for d in show["drive"]}
    for song in show["songs"]:
        for role, file in song["files"].items():
            found = live.drive.find("Rambass Live", *where[file["sha256"]].split("/"))
            assert hashlib.sha256(found.data).hexdigest() == file["sha256"], role
    superman = show["songs"][0]["files"]
    assert where[superman["backing"]["sha256"]] == "Songs/01 Superman/Audio/superman.wav"
    # The sticks are made by the site and are in no song folder, so they go up beside the list.
    assert where[superman["count"]["sha256"]].startswith("Show/")


def test_the_show_is_sent_again_only_when_something_in_it_changed(live):
    first = live.drive.find("Rambass Live", "Show", "gig.json")
    stamp, made, names_ = first.stamp, shown(live)["made"], live.drive.listing(
        live.drive.find("Rambass Live", "Show"))
    live.run()
    assert first.stamp == stamp
    set_order(live, MANLIO, SUPERMAN)
    live.run()
    assert live.drive.find("Rambass Live", "Show", "gig.json").id == first.id
    assert [s["title"] for s in shown(live)["songs"]] == ["Manlio", "Superman"]
    assert shown(live)["made"] >= made
    assert live.drive.listing(live.drive.find("Rambass Live", "Show")) == names_


def test_a_show_list_somebody_deleted_is_made_again(live):
    live.drive.person_deletes(live.drive.find("Rambass Live", "Show", "gig.json"))
    live.run(seconds=3601)  # what is there is looked at once an hour
    assert shown(live)["setlist"] == "gig"


# up -----------------------------------------------------------------------------------------


def test_what_is_already_there_goes_up_on_the_first_run(live):
    base = live.drive.find("Rambass Live", "Songs", "01 Superman",
                           "Audio", "superman.wav")
    assert base.data == b"RIFF-not-really-audio" and base.by_app
    everything = {i.name for i in live.drive.items.values()}
    assert "song.yaml" not in everything
    assert live.status()["state"] == "ok"


def test_a_new_version_keeps_the_same_drive_file(live):
    live.write("midi/drums.mid", b"one")
    live.run()
    first = live.drive.find(*SONG, "MIDI", "drums.mid")
    live.write("midi/drums.mid", b"two")
    live.run()
    second = live.drive.find(*SONG, "MIDI", "drums.mid")
    assert second.id == first.id and second.data == b"two" and second.revisions == [b"one"]


def test_our_own_uploads_do_not_come_back(live):
    live.write("midi/drums.mid", b"one")
    live.run(times=4)
    live.sync.check_now()
    live.run()
    assert [v.source for v in live.store.history(MANLIO, "midi/drums.mid")] == ["site"]


def test_two_files_that_want_one_name(live):
    live.write("source/manlio.wav", b"the album")
    live.write("render/manlio.wav", b"the base")
    live.run()
    names = live.drive.listing(live.drive.find(*AUDIO))
    assert names == ["manlio (render).wav", "manlio.wav"]
    live.run()
    assert live.read("render/manlio.wav") == b"the base"


def test_scratch_and_reaper_projects_stay_here(live):
    folder = live.store.path(MANLIO, "reaper/x").parent
    folder.mkdir(exist_ok=True)
    for name in ("Manlio.RPP", "Manlio.RPP-bak", "x.wav.reapeaks", "y.tmp"):
        (folder / name).write_bytes(b"x")
    live.sync.check_now()
    live.run()
    assert live.drive.listing(live.drive.find(*SONG, "Reaper")) == []


def test_a_file_removed_on_the_site_stays_in_drive(live):
    sha = live.write("midi/drums.mid", b"one").sha256
    live.run()
    live.store.remove(MANLIO, "midi/drums.mid", author="a", base_version=sha)
    live.run(seconds=3601)
    assert live.drive.find(*SONG, "MIDI", "drums.mid").data == b"one"
    assert live.store.version(MANLIO, "midi/drums.mid") is None
    live.write("midi/drums.mid", b"two")  # and it is used again when the file comes back
    live.run()
    assert live.drive.find(*SONG, "MIDI", "drums.mid").data == b"two"


# big files ----------------------------------------------------------------------------------


@pytest.fixture
def small_pieces(monkeypatch):
    monkeypatch.setattr(drive_client, "CHUNK", 256 * 1024)


@pytest.fixture
def no_show(monkeypatch):
    """For the tests that count uploads: the show list is one more."""
    monkeypatch.setattr("rambass.hosted.drive.engine.publish", lambda *_a, **_k: None)


def test_a_big_file_goes_up_in_pieces(no_show, live, small_pieces):
    data = os.urandom(256 * 1024 * 3 + 17)
    live.write("render/manlio.wav", data)
    live.drive.log.clear()
    live.run()
    assert live.drive.find(*AUDIO, "manlio.wav").data == data
    assert live.drive.log.count(("PUT", "/upload/session")) == 4


def test_a_restart_in_the_middle_of_an_upload_goes_on_where_it_was(no_show, live,
                                                                    small_pieces):
    data = os.urandom(256 * 1024 * 4)
    live.write("render/manlio.wav", data)
    puts = {"n": 0}

    def die_on_the_third(request):
        if request.url.path == "/upload/session":
            puts["n"] += 1
            if puts["n"] == 3:
                raise KeyboardInterrupt
        return None

    live.drive.fault = die_on_the_third
    live.now += 61
    with pytest.raises(KeyboardInterrupt):
        live.sync.run_once()
    live.drive.fault = lambda _r: None
    live.boot()
    live.drive.log.clear()
    live.run()
    assert live.drive.find(*AUDIO, "manlio.wav").data == data
    assert len(live.drive.sessions) == 2  # superman.wav's, and one for this file
    assert live.drive.log.count(("PUT", "/upload/session")) == 3  # ask, then two pieces
    assert live.sync.secrets.upload_session(live.link("render/manlio.wav").id) is None


def test_an_upload_session_that_ran_out_starts_again(live, small_pieces):
    data = os.urandom(256 * 1024 * 2)
    live.write("render/manlio.wav", data)
    state = {"done": False}

    def forget(request):
        if request.url.path == "/upload/session" and not state["done"]:
            state["done"] = True
            live.drive.sessions.clear()
        return None

    live.drive.fault = forget
    live.run()
    assert live.drive.find(*AUDIO, "manlio.wav").data == data


@pytest.mark.parametrize("fresh", [True, False])
def test_the_answer_to_an_upload_is_lost(live, fresh):
    if not fresh:
        live.write("midi/a.mid", b"zero")
        live.run()
    live.write("midi/a.mid", b"one")

    def die_after(request):
        if request.url.path == "/upload/session":
            live.drive.fault = lambda _r: None
            live.drive.handle(request)
            raise KeyboardInterrupt
        return None

    live.drive.fault = die_after
    live.now += 61
    with pytest.raises(KeyboardInterrupt):
        live.sync.run_once()
    live.boot()
    live.write("midi/a.mid", b"two")  # and the song moved on before the server came back
    live.run(times=3)
    assert live.drive.find(*SONG, "MIDI", "a.mid").data == b"two"
    assert live.link("midi/a.mid").state == "synced"


def test_a_long_queue_does_not_hide_what_people_do(live):
    for n in range(4):
        live.write(f"stems/{n}.wav", b"x" * (n + 1))
    theirs = live.drive.find(*AUDIO).id

    def slow(request):
        if request.url.path == "/upload/session":
            live.now += 45
        return None

    live.drive.fault = slow
    live.sync.run_once()
    assert live.status()["counts"]["waiting"] == 2
    live.drive.person_adds("new.wav", theirs)
    live.sync.run_once()
    assert live.read("source/new.wav") == b"theirs"
    live.run()
    assert live.status()["state"] == "ok"


# down ---------------------------------------------------------------------------------------


def test_a_file_a_person_adds_comes_down(live):
    live.drive.person_adds("take 1.wav", live.drive.find(*AUDIO).id, b"a take")
    live.run()
    assert live.read("source/take 1.wav") == b"a take"
    version = live.store.history(MANLIO, "source/take 1.wav")[0]
    assert (version.source, version.author) == ("drive", "friend")


def test_a_persons_edit_of_our_file_comes_down(live):
    live.write("lyrics.srt", b"1\n")
    live.run()
    item = live.drive.find(*SONG, "Lyrics", "lyrics.srt")
    live.drive.person_edits(item, b"2\n")
    live.run()
    assert live.read("lyrics.srt") == b"2\n"
    assert live.drive.find(*SONG, "Lyrics", "lyrics.srt").data == b"2\n"
    assert live.link("lyrics.srt").state == "synced"


def test_only_the_change_feed_is_asked_between_full_listings(live):
    live.run()
    live.drive.log.clear()
    live.run(times=3)
    assert live.drive.log == [("GET", "/drive/v3/changes")] * 3


def test_the_hourly_listing_finds_what_the_feed_did_not_say(live):
    item = live.drive.person_adds("quiet.wav", live.drive.find(*AUDIO).id)
    live.drive.feed.remove(item.id)
    live.run()
    assert live.store.version(MANLIO, "source/quiet.wav") is None
    live.run(seconds=3601)
    assert live.read("source/quiet.wav") == b"theirs"


def test_a_bookmark_google_no_longer_knows(live):
    live.drive.person_adds("x.wav", live.drive.find(*AUDIO).id)
    live.drive.first_token = len(live.drive.feed)
    live.run()
    assert live.read("source/x.wav") == b"theirs"
    assert live.sync.problems == {}


def test_a_folder_a_person_makes_inside_audio(live):
    takes = live.drive.person_adds("Takes", live.drive.find(*AUDIO).id,
                                   mime=drive_client.FOLDER_MIME)
    live.drive.person_adds("a.wav", takes.id)
    live.run()
    assert live.read("source/Takes/a.wav") == b"theirs"


def test_reaper_projects_are_read_and_never_written(live):
    folder = live.drive.find(*SONG, "Reaper")
    item = live.drive.person_adds("Manlio.RPP", folder.id, b"<REAPER 1")
    live.drive.person_adds("Manlio.RPP-bak", folder.id)
    live.drive.person_adds("base.wav.reapeaks", folder.id)
    live.run()
    assert live.read("reaper/Manlio.RPP") == b"<REAPER 1"
    assert live.store.files(MANLIO).count("reaper/Manlio.RPP") == 1
    assert len([f for f in live.store.files(MANLIO) if f.startswith("reaper/")]) == 1

    live.write("reaper/Manlio.RPP", b"<REAPER changed on the site")
    live.run(times=3)
    assert item.data == b"<REAPER 1"
    entry = live.status()["attention"][0]
    assert [a["action"] for a in entry["actions"]] == ["keep_drive"]
    live.ask("keep_drive")
    assert live.read("reaper/Manlio.RPP") == b"<REAPER 1"


def test_google_documents_are_skipped_and_named(live):
    live.drive.person_adds("Chords", live.drive.find(*SONG, "Lyrics").id,
                           mime="application/vnd.google-apps.document")
    live.run()
    skipped = live.status()["skipped"]
    assert [s["name"] for s in skipped] == ["Chords"] and "not copied" in skipped[0]["message"]


def test_an_empty_file_does_not_replace_a_good_one(live):
    live.write("lyrics.srt", b"1\n")
    live.run()
    item = live.drive.find(*SONG, "Lyrics", "lyrics.srt")
    live.drive.person_edits(item, b"")
    live.run()
    assert live.read("lyrics.srt") == b"1\n"
    live.drive.person_edits(item, b"2\n")
    live.run(seconds=3601)
    assert live.read("lyrics.srt") == b"2\n"


# a site version of a person's file ----------------------------------------------------------


def test_a_persons_file_is_never_written_to(live):
    theirs = live.drive.person_adds("solo.wav", live.drive.find(*AUDIO).id, b"theirs")
    live.run()
    live.write("source/solo.wav", b"trimmed on the site")
    live.run(times=4)
    assert theirs.data == b"theirs" and theirs.revisions == []
    ours = live.drive.find(*AUDIO, "solo (site).wav")
    assert ours.data == b"trimmed on the site" and ours.by_app
    assert live.read("source/solo.wav") == b"trimmed on the site"
    assert live.status()["attention"] == []
    live.sync.check_now()
    live.run()
    assert [f for f in live.store.files(MANLIO) if "solo" in f] == ["source/solo.wav"]

    live.drive.person_edits(theirs, b"theirs, second try")  # both went on: a person decides
    live.run()
    live.ask("keep_drive")
    assert live.read("source/solo.wav") == b"theirs, second try"
    live.sync.check_now()
    live.run()
    assert [f for f in live.store.files(MANLIO) if "solo" in f] == ["source/solo.wav"]
    assert live.status()["attention"] == []


# conflicts ----------------------------------------------------------------------------------


@pytest.fixture
def conflict(live) -> Rig:
    live.write("midi/a.mid", b"zero")
    live.run()
    live.drive.person_edits(live.drive.find(*SONG, "MIDI", "a.mid"), b"theirs")
    live.write("midi/a.mid", b"ours")
    live.run()
    return live


def test_changed_on_both_sides_keeps_both(conflict):
    entry = conflict.status()["attention"][0]
    assert entry["kind"] == "conflict" and "by friend." in entry["message"]
    assert conflict.read("midi/a.mid") == b"ours"
    assert conflict.drive.find(*SONG, "MIDI", "a.mid").data == b"theirs"
    conflict.run(seconds=3601)  # time does not decide it
    assert conflict.status()["counts"]["conflict"] == 1


def test_keep_the_sites(conflict):
    conflict.ask("keep_site")
    item = conflict.drive.find(*SONG, "MIDI", "a.mid")
    assert item.data == b"ours" and b"theirs" in item.revisions
    assert conflict.status()["state"] == "ok"


def test_keep_drives(conflict):
    conflict.ask("keep_drive")
    assert conflict.read("midi/a.mid") == b"theirs"
    assert conflict.store.history(MANLIO, "midi/a.mid")[1].restorable
    assert conflict.status()["state"] == "ok"


def test_keep_both(conflict):
    conflict.ask("keep_both")
    conflict.run()
    assert conflict.read("midi/a.mid") == b"ours"
    assert conflict.read("midi/a (Drive).mid") == b"theirs"
    assert conflict.drive.listing(conflict.drive.find(*SONG, "MIDI")) == [
        "a (Drive).mid", "a.mid"]
    assert conflict.status()["state"] == "ok"


def test_an_answer_to_an_old_question_does_not_count(conflict):
    entry = conflict.status()["attention"][0]
    conflict.drive.person_edits(conflict.drive.find(*SONG, "MIDI", "a.mid"), b"theirs again")
    conflict.sync.ask(entry["id"], "keep_site")
    conflict.sync.run_once()
    assert conflict.drive.find(*SONG, "MIDI", "a.mid").data == b"theirs again"
    assert conflict.status()["counts"]["conflict"] == 1


def test_the_same_change_on_both_sides_is_no_conflict(live):
    live.write("midi/a.mid", b"zero")
    live.run()
    live.drive.person_edits(live.drive.find(*SONG, "MIDI", "a.mid"), b"same")
    live.write("midi/a.mid", b"same")
    live.run()
    assert live.status()["state"] == "ok"


# deleted, replaced, duplicated --------------------------------------------------------------


def test_deleted_in_drive_then_put_back(live):
    live.write("midi/a.mid", b"one")
    live.run()
    old = live.drive.find(*SONG, "MIDI", "a.mid")
    live.drive.person_deletes(old)
    live.run(times=3)
    assert live.read("midi/a.mid") == b"one"
    assert live.link("midi/a.mid").state == "missing"
    live.write("midi/a.mid", b"two")  # a new version does not undo what a person did
    live.run()
    assert not live.drive.all(*SONG, "MIDI", "a.mid")
    live.ask("put_back")
    new = live.drive.find(*SONG, "MIDI", "a.mid")
    assert new.id != old.id and new.data == b"two"
    assert live.status()["state"] == "ok"


def test_a_band_member_deletes_a_file_they_do_not_own(live):
    """To the owner's token the file still looks fine; it just left the folder."""
    live.write("midi/a.mid", b"one")
    live.run()
    item = live.drive.find(*SONG, "MIDI", "a.mid")
    live.drive.member_deletes(item)
    live.run()
    assert live.link("midi/a.mid").state == "missing"
    live.write("midi/a.mid", b"two")
    live.ask("put_back")
    back = live.drive.find(*SONG, "MIDI", "a.mid")
    assert back.id == item.id and back.data == b"two"
    assert live.status()["state"] == "ok"


def test_a_file_moved_to_another_song_in_drive_stays_paired(live):
    live.write("midi/a.mid", b"one")
    live.run()
    item = live.drive.find(*SONG, "MIDI", "a.mid")
    item.parent = live.drive.find(*SONG, "Practice").id
    live.drive._touch(item)
    live.run()
    assert live.link("midi/a.mid").state == "synced"
    assert live.store.version(MANLIO, "practice/a.mid") is None


def test_deleted_in_drive_and_left_out(live):
    live.write("midi/a.mid", b"one")
    live.run()
    item = live.drive.find(*SONG, "MIDI", "a.mid")
    live.drive.person_deletes(item)
    live.run()
    live.ask("leave")
    live.run(seconds=3601)
    assert live.status()["attention"] == [] and not live.drive.all(*SONG, "MIDI", "a.mid")
    item.trashed = False  # taken out of the bin: it is simply back
    live.drive._touch(item)
    live.run()
    assert live.link("midi/a.mid").state == "synced"


def test_put_back_into_a_folder_that_was_deleted_too(live):
    live.write("midi/a.mid", b"one")
    live.run()
    live.drive.person_deletes(live.drive.find(*SONG))
    live.run()
    live.ask("put_back", "midi/a.mid")
    assert live.drive.find(*SONG, "MIDI", "a.mid").data == b"one"


@pytest.mark.parametrize("at_once", [True, False])
def test_a_person_deletes_a_file_and_saves_their_own_under_its_name(live, at_once):
    """drive.file cannot see the new one: only the reader can."""
    live.write("lyrics.srt", b"1\n")
    live.run()
    folder = live.drive.find(*SONG, "Lyrics")
    live.drive.person_deletes(live.drive.find(*SONG, "Lyrics", "lyrics.srt"))
    if not at_once:
        live.run()
        assert live.link("lyrics.srt").state == "missing"
    new = live.drive.person_adds("lyrics.srt", folder.id, b"2\n")
    live.run()
    assert live.read("lyrics.srt") == b"2\n"
    link = live.link("lyrics.srt")
    assert (link.state, link.file_id, link.ours) == ("synced", new.id, 0)


def test_replaced_in_drive_and_changed_on_the_site(live):
    live.write("lyrics.srt", b"1\n")
    live.run()
    folder = live.drive.find(*SONG, "Lyrics")
    live.drive.person_deletes(live.drive.find(*SONG, "Lyrics", "lyrics.srt"))
    theirs = live.drive.person_adds("lyrics.srt", folder.id, b"theirs\n")
    live.write("lyrics.srt", b"ours\n")
    live.run()
    assert live.status()["counts"]["conflict"] == 1
    live.ask("keep_site")
    live.run()
    assert theirs.data == b"theirs\n"
    assert live.drive.find(*SONG, "Lyrics", "lyrics (site).srt").data == b"ours\n"
    assert live.status()["attention"] == []


def test_two_files_of_one_name(live):
    live.write("source/a.wav", b"ours")
    live.run()
    theirs = live.drive.person_adds("a.wav", live.drive.find(*AUDIO).id, b"theirs")
    live.run()
    assert live.read("source/a.wav") == b"ours"
    assert [s["name"] for s in live.status()["skipped"]] == ["a.wav"]
    live.drive.person_deletes(next(i for i in live.drive.all(*AUDIO, "a.wav") if i.by_app))
    live.run()
    assert live.read("source/a.wav") == b"theirs"  # only one left: that is the one
    assert live.link("source/a.wav").file_id == theirs.id
    assert live.status()["skipped"] == []


def test_two_new_files_of_one_name_take_the_newest(live):
    folder = live.drive.find(*AUDIO).id
    live.drive.person_adds("a.wav", folder, b"older")
    live.drive.person_adds("a.wav", folder, b"newer")
    live.run()
    assert live.read("source/a.wav") == b"newer"
    assert len(live.status()["skipped"]) == 1


def test_a_file_a_person_put_there_first_is_not_doubled(live):
    live.drive.person_adds("a.mid", live.drive.find(*SONG, "MIDI").id, b"theirs")
    live.write("midi/a.mid", b"ours")
    live.run()
    assert len(live.drive.all(*SONG, "MIDI", "a.mid")) == 1
    assert live.status()["counts"]["conflict"] == 1


def test_an_incomplete_listing_deletes_nothing(live):
    live.write("midi/a.mid", b"one")
    live.run()
    item = live.drive.find(*SONG, "MIDI", "a.mid")
    live.drive.incomplete = True
    live.drive.fault = lambda r: (
        httpx.Response(200, json={"files": [], "incompleteSearch": True})
        if r.method == "GET" and r.url.path == "/drive/v3/files" else None)
    live.run(seconds=3601)
    assert live.link("midi/a.mid").state == "synced" and not item.trashed


def test_the_whole_folder_deleted_is_one_problem_not_a_hundred(live):
    root = live.drive.find("Rambass Live")
    live.drive.person_deletes(root)
    live.run(seconds=3601)
    status = live.status()
    assert status["state"] == "problem" and status["attention"] == []
    assert {p["code"] for p in status["problems"]} == {"folder_gone"}


# the Inbox ----------------------------------------------------------------------------------


def test_the_inbox(live):
    inbox = live.drive.find("Rambass Live", "Inbox")
    item = live.drive.person_adds("riff.wav", inbox.id, b"riff")
    live.drive.person_adds("plan", inbox.id, mime="application/vnd.google-apps.document")
    live.run()
    files = {f["name"]: f for f in live.sync.inbox()}
    assert files["riff.wav"]["state"] == "new" and files["plan"]["state"] == "failed"
    assert live.status()["inbox_count"] == 2

    live.sync.assign(item.id, MANLIO, "source", who="a@example.com")
    live.run()
    assert live.read("source/riff.wav") == b"riff"
    assert live.store.history(MANLIO, "source/riff.wav")[0].author == "a@example.com"
    assert item.data == b"riff" and not item.trashed
    assert live.drive.find(*AUDIO, "riff.wav").by_app
    assert next(f for f in live.sync.inbox() if f["id"] == item.id)["state"] == "done"

    live.drive.person_edits(item, b"riff 2")
    live.run()
    assert next(f for f in live.sync.inbox() if f["id"] == item.id)["state"] == "new"


# when Google says no ------------------------------------------------------------------------


def test_the_account_is_full(live):
    live.drive.capacity = 25
    live.write("midi/a.mid", b"x" * 100)
    live.run()
    status = live.status()
    assert [p["code"] for p in status["problems"]] == ["quota"]
    assert status["counts"]["waiting"] == 1
    live.drive.person_adds("still.wav", live.drive.find(*AUDIO).id)
    live.run()
    assert live.read("source/still.wav") == b"theirs"  # reading goes on
    live.drive.capacity = None
    live.run(seconds=3601)
    assert live.status()["state"] == "ok"


def test_a_revoked_token_stops_writing_only(live):
    live.drive.refresh_ok = False
    live.sync._clients.clear()
    live.write("midi/a.mid", b"one")
    live.drive.person_adds("still.wav", live.drive.find(*AUDIO).id)
    live.run()
    status = live.status()
    assert status["state"] == "problem"
    assert "connect Drive again" in status["problems"][0]["message"]
    assert live.read("source/still.wav") == b"theirs"
    live.drive.refresh_ok = True
    live.sync.secrets.write(TOKEN, {"refresh_token": FakeDrive.REFRESH, "again": 1})
    live.run()
    assert live.link("midi/a.mid").state == "synced" and live.status()["state"] == "ok"


def test_an_expired_access_token_is_renewed_without_a_word(live):
    live.write("midi/a.mid", b"one")
    live.drive.expired = {f"{FakeDrive.ACCESS}-{n}" for n in range(live.drive._tokens + 1)}
    live.run()
    assert live.link("midi/a.mid").state == "synced" and live.sync.problems == {}


def test_the_reader_has_no_access_yet(rig):
    rig.sync.run_once()
    status = rig.status()
    assert status["state"] == "setup" and status["reader_email"] == READER_EMAIL
    assert [s["done"] for s in status["steps"]] == [True, True, False]
    assert rig.link("render/superman.wav", SUPERMAN).state == "synced"  # going up works already
    rig.drive.share(rig.drive.find("Rambass Live"))
    rig.run()
    assert rig.status()["state"] == "ok"


def test_losing_access_marks_nothing_as_deleted(live):
    live.drive.viewers.clear()
    live.run(seconds=3601)
    assert live.status()["counts"]["missing"] == 0
    assert live.status()["state"] == "setup"


def test_slow_down(live):
    answers = [error(403, "userRateLimitExceeded"), error(429, "rateLimitExceeded",
                                                          **{"retry-after": "7"})]
    live.drive.fault = lambda r: answers.pop(0) if answers and r.method == "POST" else None
    live.write("midi/a.mid", b"one")
    live.slept.clear()
    live.run()
    assert live.link("midi/a.mid").state == "synced"
    assert len(live.slept) == 2 and live.slept[1] >= 7


def test_no_network_costs_a_pause_not_a_failure(live):
    def down(_request):
        raise httpx.ConnectError("no route to UPLOAD-MARK")

    live.drive.fault = down
    live.write("midi/a.mid", b"one")
    live.run(times=5)
    assert live.link("midi/a.mid").state == "waiting"
    assert {p["code"] for p in live.status()["problems"]} == {"network"}
    live.drive.fault = lambda _r: None
    live.run()
    assert live.status()["state"] == "ok"


def test_one_bad_file_does_not_hold_up_the_rest(live):
    live.write("midi/a.mid", b"a")
    live.write("midi/b.mid", b"bb")
    live.drive.fault = lambda r: (error(403, "somethingOdd") if r.method == "POST"
                                  and b'"a.mid"' in r.content else None)
    live.run(times=3, seconds=300)
    assert live.link("midi/b.mid").state == "synced"
    assert live.link("midi/a.mid").state == "failed"
    live.drive.fault = lambda _r: None
    live.ask("retry")
    assert live.link("midi/a.mid").state == "synced"


# not connected ------------------------------------------------------------------------------


def test_nothing_is_asked_of_google_without_credentials(data_dir, engine, songs):
    rig = Rig(data_dir, engine)
    rig.sync.secrets.delete(TOKEN)
    rig.sync.secrets.delete(SERVICE_ACCOUNT)
    rig.run(times=3)
    assert rig.drive.log == [] and rig.status()["state"] == "off"


def test_a_broken_key_file_is_a_sentence(rig):
    (rig.data_dir / "secrets" / SERVICE_ACCOUNT).write_text("{oops", encoding="utf-8")
    rig.run()
    assert [p["code"] for p in rig.status()["problems"]] == ["bad_key"]
    assert rig.link("render/superman.wav", SUPERMAN).state == "synced"


def test_no_secret_in_a_log_the_database_or_the_status(live, caplog):
    caplog.set_level(logging.DEBUG)
    live.write("render/manlio.wav", b"x" * 1000)
    live.run()
    live.drive.fault = lambda r: error(500, "backendError")
    live.write("midi/a.mid", b"one")
    live.run()
    text = caplog.text + str(live.status())
    with Session(live.engine) as db:
        for model in (DriveFile, DriveFolder, DriveSeen, DriveState):
            text += "".join(str(row.model_dump()) for row in db.exec(select(model)))
    for mark in (FakeDrive.REFRESH, FakeDrive.ACCESS, "READER-TOKEN", "UPLOAD-MARK",
                 "GOOGLE-TEXT-MARK", "PRIVATE KEY"):
        assert mark not in text


@pytest.mark.skipif(os.name == "nt", reason="Windows has no file modes")
def test_secrets_are_for_the_server_only(live):
    folder = live.data_dir / "secrets"
    assert folder.stat().st_mode & 0o777 == 0o700
    for path in folder.iterdir():
        assert path.stat().st_mode & 0o777 == 0o600


def test_the_thread_starts_and_stops(rig):
    rig.sync.start()
    for _ in range(200):
        if rig.drive.all("Rambass Live", "Songs"):
            break
        import time
        time.sleep(0.05)
    rig.sync.stop()
    assert rig.drive.all("Rambass Live", "Songs") and not rig.sync._thread.is_alive()


@pytest.mark.parametrize("trouble", ["full", "down", "refused"])
def test_keep_both_makes_one_copy_however_often_the_upload_fails(conflict, trouble):
    if trouble == "full":
        conflict.drive.capacity = 25
    else:
        answer = error(503, "backendError") if trouble == "down" else error(403, "forbidden")
        conflict.drive.fault = lambda r: answer if "/upload/" in r.url.path else None
    conflict.ask("keep_both")
    for _ in range(4):
        conflict.run(seconds=3601)
        if trouble == "refused" and conflict.status()["attention"]:
            entry = conflict.status()["attention"][0]
            conflict.sync.ask(entry["id"], entry["actions"][-1]["action"])
    copies = [f for f in conflict.store.files(MANLIO) if "(Drive" in f]
    assert copies == ["midi/a (Drive).mid"]
    conflict.drive.capacity, conflict.drive.fault = None, lambda _r: None
    conflict.run(seconds=3601, times=3)
    if conflict.status()["attention"]:
        conflict.ask("keep_both")
        conflict.run()
    assert conflict.read("midi/a.mid") == b"ours"
    assert conflict.drive.listing(conflict.drive.find(*SONG, "MIDI")) == [
        "a (Drive).mid", "a.mid"]
    assert conflict.status()["state"] == "ok"


def test_a_file_too_big_for_its_kind_is_not_even_fetched(live, monkeypatch):
    monkeypatch.setattr("rambass.songfiles.SMALL", 10)
    live.drive.person_adds("huge.mid", live.drive.find(*SONG, "MIDI").id, b"x" * 11)
    got = []
    live.drive.fault = lambda r: got.append(1) if r.url.params.get("alt") == "media" else None
    live.run()
    entry = live.status()["attention"][0]
    assert entry["path"] == "midi/huge.mid" and "too big" in entry["message"] and not got


def test_drive_does_not_fill_the_disk(live, monkeypatch):
    monkeypatch.setattr("rambass.hosted.room.free_bytes", lambda _folder: 1024**3 + 5)
    live.drive.person_adds("solo.wav", live.drive.find(*AUDIO).id, b"theirs")
    live.run()
    assert "not enough room" in live.status()["attention"][0]["message"]
