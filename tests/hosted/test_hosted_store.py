"""The store: versions, conflicts, history, and what may be named."""

from __future__ import annotations

import hashlib
import os
import threading

import pytest
from hosted_helpers import CUT, MANLIO, SUPERMAN

from rambass.hosted import store as store_module
from rambass.hosted.store import BadPath, Conflict, Invalid, NotFound, NotRestorable, Store
from rambass.manifest import load_song


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def store(data_dir, engine, songs) -> Store:
    return Store(data_dir / "project", data_dir / "blobs", engine)


def test_write_then_write_again_naming_what_was_there(store):
    seen = []
    store.subscribe(seen.append)
    first = store.write(MANLIO, "lyrics.srt", b"one", author="Ada", base_version=None)
    assert (first.sha256, first.size, first.source) == (sha(b"one"), 3, "site")
    second = store.write(MANLIO, "lyrics.srt", b"two", author="Bo", base_version=first.sha256)
    assert store.version(MANLIO, "lyrics.srt") == second.sha256 == sha(b"two")
    assert [v.author for v in store.history(MANLIO, "lyrics.srt")] == ["Bo", "Ada"]
    assert [row.id for row in seen] == [first.id, second.id]


def test_a_stale_write_changes_nothing_and_says_who_was_first(store):
    store.write(MANLIO, "lyrics.srt", b"one", author="Ada", base_version=None)
    for base in (None, sha(b"zero")):
        with pytest.raises(Conflict) as caught:
            store.write(MANLIO, "lyrics.srt", b"mine", author="Bo", base_version=base)
        assert (caught.value.current, caught.value.author) == (sha(b"one"), "Ada")
    assert store.path(MANLIO, "lyrics.srt").read_bytes() == b"one"
    assert len(store.history(MANLIO, "lyrics.srt")) == 1


def test_writing_what_is_there_already_is_not_a_change(store):
    """A retry after a lost answer must not turn into a conflict or a second version."""
    first = store.write(MANLIO, "lyrics.srt", b"one", author="Ada", base_version=None)
    again = store.write(MANLIO, "lyrics.srt", b"one", author="Ada", base_version=None)
    assert again.id == first.id


def test_only_one_of_two_people_saving_at_once_wins(store):
    base = store.write(MANLIO, "lyrics.srt", b"base", author="x", base_version=None).sha256
    gate, outcome = threading.Barrier(8), []

    def save(n: int) -> None:
        gate.wait()
        try:
            store.write(MANLIO, "lyrics.srt", b"v%d" % n, author=str(n), base_version=base)
            outcome.append("won")
        except Conflict:
            outcome.append("lost")

    threads = [threading.Thread(target=save, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(outcome) == ["lost"] * 7 + ["won"]


def test_a_file_that_was_there_before_can_be_brought_back(store):
    """The first edit on the site must not lose what a backup or a copy put there."""
    path = store.path(MANLIO, "lyrics.md")
    path.write_bytes(b"by hand")
    store.write(MANLIO, "lyrics.md", b"new", author="Ada", base_version=sha(b"by hand"))
    original = store.history(MANLIO, "lyrics.md")[-1]
    store.restore(MANLIO, original.id, author="Bo")
    assert path.read_bytes() == b"by hand"


def test_removed_and_put_back(store):
    row = store.write(MANLIO, "lyrics.srt", b"one", author="Ada", base_version=None)
    with pytest.raises(Conflict):
        store.remove(MANLIO, "lyrics.srt", author="Bo", base_version=sha(b"other"))
    gone = store.remove(MANLIO, "lyrics.srt", author="Bo", base_version=row.sha256)
    assert gone.removed and store.version(MANLIO, "lyrics.srt") is None
    store.restore(MANLIO, gone.id, author="Ada")
    assert store.path(MANLIO, "lyrics.srt").read_bytes() == b"one"


def test_big_files_are_recorded_without_a_copy(store, monkeypatch):
    monkeypatch.setattr(store_module, "BLOB_LIMIT", 4)
    row = store.write(MANLIO, "render/base.wav", b"12345", author="A", base_version=None)
    assert not row.restorable and store.blob(row.sha256) is None
    with pytest.raises(NotRestorable):
        store.restore(MANLIO, row.id, author="A")


def test_edit_song_keeps_a_bad_edit_out(store):
    before = store.version(MANLIO, "song.yaml")

    def bad(song):
        song.bpm = 9000

    with pytest.raises(Invalid, match="bpm"):
        store.edit_song(MANLIO, bad, author="A", base_version=before)
    assert store.version(MANLIO, "song.yaml") == before
    store.edit_song(MANLIO, lambda s: setattr(s, "key", "Am"), author="A", base_version=before)
    assert store.song("tutti-in-fila", "09-manlio").key == "Am"
    with pytest.raises(Conflict):
        store.edit_song(MANLIO, lambda s: None, author="A", base_version=before)


@pytest.mark.parametrize("data", [b"{{{", b"- a list", b"title: x\ntempo: {bpm: 5}", b"\xff\xfe"])
def test_a_manifest_nobody_can_load_never_lands(store, data):
    before = store.version(MANLIO, "song.yaml")
    with pytest.raises(Invalid):
        store.write(MANLIO, "song.yaml", data, author="A", base_version=before)
    load_song(store.root / "songs" / MANLIO)


@pytest.mark.parametrize("path", [
    "../../x", "render/../../x", "/etc/passwd", "render//x.wav", "render/.hidden", "C:/x",
    "render\\x.wav", "secret.txt", "other/x.wav", "render/a:b.wav", "render/con.wav", "render/x.",
    "", "render", "render/x\n.wav", "render/a/b/c/d/e/f.wav",
])
def test_names_that_do_not_belong_to_a_song(store, path):
    with pytest.raises(BadPath):
        store.write(MANLIO, path, b"x", author="A", base_version=None)


@pytest.mark.parametrize("ref", ["nope/nope", "../data", "tutti-in-fila", "tutti-in-fila/..",
                                 "tutti-in-fila/09-MANLIO", "_template/x", ""])
def test_songs_that_do_not_exist(store, ref):
    with pytest.raises(NotFound):
        store.version(ref, "song.yaml")


def test_a_link_that_leads_out_is_refused(store, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        os.symlink(outside, store.root / "songs" / MANLIO / "reaper", target_is_directory=True)
    except OSError:
        pytest.skip("this machine does not allow links")
    with pytest.raises(BadPath):
        store.write(MANLIO, "reaper/x.rpp", b"x", author="A", base_version=None)


def test_setlists_are_files_of_the_project(store):
    name = "setlists/gig.yaml"
    old = store.version("_project", name)
    with pytest.raises(Invalid):
        store.write("_project", name, b"songs: 3", author="A", base_version=old)
    store.write("_project", name, b"name: x\nsongs: []\n", author="A", base_version=old)
    with pytest.raises(BadPath):
        store.write("_project", "config/band.yaml", b"x", author="A", base_version=None)


def test_a_new_song_needs_a_manifest_that_loads(store):
    with pytest.raises(Invalid):
        store.create_song("covers/06-new", b"nope", author="A")
    assert not (store.root / "songs" / "covers").exists()
    store.create_song("covers/06-new", b"title: New\n", author="A")
    assert "covers/06-new" in store.refs()
    with pytest.raises(Conflict):
        store.create_song("covers/06-new", b"title: Other\n", author="A")
    for ref in ("../x", "covers/../x", "covers/_x", "covers"):
        with pytest.raises(BadPath):
            store.create_song(ref, b"title: x\n", author="A")


def test_listing_leaves_scratch_out(store):
    folder = store.root / "songs" / MANLIO
    for name in ("qa/clips/001.wav", "render/click.wav.bak", "midi/sections/a.mid",
                 "reaper/Backups/x.rpp-bak", "reaper/manlio.rpp", "midi/.gitkeep"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"x")
    listed = {(ref, path) for ref, path, _sha, _size in store.listing()}
    assert (MANLIO, "reaper/manlio.rpp") in listed and ("_project", "setlists/gig.yaml") in listed
    assert not [p for r, p in listed if r == MANLIO and p not in ("song.yaml", "reaper/manlio.rpp")]
    assert (CUT, "song.yaml") in listed and (SUPERMAN, "render/superman.wav") in listed


def test_the_checksum_follows_the_file_on_disk(store):
    path = store.path(MANLIO, "lyrics.md")
    path.write_bytes(b"one")
    assert store.version(MANLIO, "lyrics.md") == sha(b"one")
    path.write_bytes(b"three")
    assert store.version(MANLIO, "lyrics.md") == sha(b"three")


def test_a_listener_that_fails_does_not_undo_the_write(store):
    store.subscribe(lambda row: 1 / 0)
    store.write(MANLIO, "lyrics.srt", b"one", author="A", base_version=None)
    assert store.version(MANLIO, "lyrics.srt") == sha(b"one")


def test_one_broken_song_does_not_hide_the_others(store):
    (store.root / "songs" / CUT / "song.yaml").write_text("{{{", encoding="utf-8")
    assert len(store.songs()) == 3


def test_many_people_opening_new_files_at_once(store):
    """The checksum cache is only a shortcut: two readers filling it must not get in each
    other's way, nor in a writer's."""
    folder = store.root / "songs" / MANLIO / "midi"
    folder.mkdir(exist_ok=True)
    names = [f"midi/{n}.mid" for n in range(30)]
    for name in names:
        (folder.parent / name).write_bytes(name.encode())
    gate, wrong = threading.Barrier(4), []

    def look() -> None:
        gate.wait()
        for name in names:
            try:
                if store.version(MANLIO, name) != sha(name.encode()):
                    wrong.append(name)
            except Exception as exc:  # noqa: BLE001 -- whatever it is, the test must see it
                wrong.append(repr(exc)[:80])

    threads = [threading.Thread(target=look) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert wrong == []


@pytest.mark.parametrize("name", ["midi/" + "\U0001f941" * 80 + ".mid", "midi/\ud800.mid"])
def test_a_name_the_servers_disk_cannot_hold(store, name):
    with pytest.raises(BadPath):
        store.write(MANLIO, name, b"x", author="A", base_version=None)
