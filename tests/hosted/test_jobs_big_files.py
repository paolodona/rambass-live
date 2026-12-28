"""A backing track is always over the 5 MB the store keeps every version of. Its last two
earlier versions stay, and go first when the site runs out of room."""

from __future__ import annotations

import os

import pytest
from hosted_helpers import MANLIO, SUPERMAN

from rambass.hosted import store as store_module
from rambass.hosted.room import Room
from rambass.hosted.store import NotRestorable
from rambass.hosted.uploads import Uploads

BASE = "render/base.wav"


@pytest.fixture
def store(client, monkeypatch):
    monkeypatch.setattr(store_module, "BLOB_LIMIT", 4)
    return client.app.state.store


def put(store, data, path=BASE, ref=MANLIO):
    return store.write(ref, path, data, author="A", base_version=store.version(ref, path))


def can(store, ref=MANLIO, path=BASE):
    """Newest first: which versions can be put back."""
    return [row.restorable for row in store.history(ref, path)]


def test_the_last_two_earlier_ones_come_back(store):
    rows = [put(store, b"take-%d" % n) for n in range(4)]
    assert can(store) == [False, True, True, False]
    with pytest.raises(NotRestorable, match="last two"):
        store.restore(MANLIO, rows[0].id, author="B")
    store.restore(MANLIO, rows[1].id, author="B")
    assert store.path(MANLIO, BASE).read_bytes() == b"take-1"
    # What it replaced can come back in turn, and nothing is kept twice.
    assert can(store) == [False, True, True, False, False]
    assert store.blob(rows[1].sha256) is None
    store.restore(MANLIO, rows[3].id, author="B")
    assert store.path(MANLIO, BASE).read_bytes() == b"take-3"


def test_a_removed_one_comes_back(store):
    row = put(store, b"take-1")
    store.remove(MANLIO, BASE, author="B", base_version=row.sha256)
    store.restore(MANLIO, row.id, author="A")
    assert store.path(MANLIO, BASE).read_bytes() == b"take-1"


def test_only_where_people_send_files(store):
    """Stems and practice tracks are made again by a job, and there are gigabytes of them."""
    first = put(store, b"take-1", "stems/drums.wav")
    put(store, b"take-2", "stems/drums.wav")
    assert can(store, path="stems/drums.wav") == [False, False]
    assert store.blob(first.sha256) is None


def test_the_same_recording_in_two_songs(store):
    """They share one copy, which stays for as long as either needs it."""
    rows = [put(store, b"same!", ref=ref) for ref in (MANLIO, SUPERMAN)]
    for ref in (MANLIO, SUPERMAN):
        put(store, b"next-1", ref=ref)
    for n in range(2, 4):
        put(store, b"next-%d" % n)
    assert can(store)[-1] is False
    store.restore(SUPERMAN, rows[1].id, author="A")
    assert store.path(SUPERMAN, BASE).read_bytes() == b"same!"


def test_the_oldest_goes_first_when_there_is_no_room(store, client):
    for n in range(3):
        put(store, b"%d" % n * 500_000)
        put(store, b"%d" % (n + 5) * 500_000, ref=SUPERMAN)
    # Each of those also updates the song's Reaper project: let that finish before measuring.
    assert client.app.state.jobs.wait_idle(30)
    data = store.root.parent
    everything = sum(os.lstat(os.path.join(f, n)).st_size
                     for f, _d, names in os.walk(data) for n in names)
    room = Room(data, store.engine, everything + 250_000, reclaim=store.drop_oldest)
    assert room.enough(600_000, 0)
    assert can(store) == [False, True, False] and can(store, SUPERMAN) == [False, True, True]
    assert not room.enough(10**7, 0)
    assert can(store) == [False, False, False]
    assert not store.drop_oldest()
    # And the site's own uploads ask in that way.
    uploads: Uploads = client.app.state.uploads
    assert uploads.room.reclaim == store.drop_oldest


def test_a_small_file_keeps_every_version(store, monkeypatch):
    monkeypatch.setattr(store_module, "BLOB_LIMIT", 100)
    for n in range(5):
        put(store, b"take-%d" % n)
    assert all(can(store))
    assert not store.drop_oldest()
