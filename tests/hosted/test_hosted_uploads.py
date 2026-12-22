"""Chunked uploads."""

from __future__ import annotations

import hashlib

import pytest
from hosted_helpers import MANLIO
from sqlmodel import Session

from rambass.hosted.db.models import Upload

NEW = f"/api/v1/songs/{MANLIO}/uploads"
RAW = {"Content-Type": "application/octet-stream"}
DATA = b"0123456789"


@pytest.fixture(autouse=True)
def small_chunks(client):
    client.app.state.uploads.chunk_size = 4


def begin(client, path="render/base.wav", size=10, base=None) -> dict:
    response = client.post(NEW, json={"path": path, "size": size, "base_version": base})
    assert response.status_code == 201, response.text
    return response.json()


def put(client, upload: dict, n: int, data: bytes):
    return client.put(f"/api/v1/uploads/{upload['id']}/chunks/{n}", content=data, headers=RAW)


def finish(client, upload: dict, data: bytes = DATA, **more):
    return client.post(f"/api/v1/uploads/{upload['id']}/finish",
                       json={"sha256": hashlib.sha256(data).hexdigest(), **more})


def test_chunks_in_any_order_and_twice(client, data_dir):
    job = begin(client)
    assert (job["chunk_size"], job["received"]) == (4, [])
    assert put(client, job, 2, b"89").json() == {"received": [2]}
    put(client, job, 0, b"XXXX")
    put(client, job, 0, b"0123")
    short = finish(client, job)
    assert (short.status_code, short.json()["error"]) == (409, "incomplete")
    assert client.get(f"/api/v1/uploads/{job['id']}").json()["received"] == [0, 2]
    put(client, job, 1, b"4567")
    done = finish(client, job).json()
    assert (done["path"], done["size"], done["author"]) == ("render/base.wav", 10, "A")
    assert client.app.state.store.path(MANLIO, "render/base.wav").read_bytes() == DATA
    assert not list((data_dir / "uploads").iterdir())


def test_a_file_that_did_not_arrive_right_changes_nothing(client):
    job = begin(client, size=4)
    put(client, job, 0, b"abcd")
    assert finish(client, job, b"abce").json()["error"] == "bad_checksum"
    assert client.app.state.store.version(MANLIO, "render/base.wav") is None


@pytest.mark.parametrize("n, data", [(0, b"123"), (0, b"12345"), (2, b"890"), (3, b"x"), (-1, b"")])
def test_a_chunk_of_the_wrong_size(client, n, data):
    job = begin(client)
    assert put(client, job, n, data).json()["error"] == "bad_chunk"
    assert client.get(f"/api/v1/uploads/{job['id']}").json()["received"] == []


def test_a_conflict_at_the_end_keeps_the_upload_for_a_second_thought(client):
    job = begin(client, size=4)
    put(client, job, 0, b"mine")
    theirs = client.app.state.store.write(MANLIO, "render/base.wav", b"theirs", author="Bo",
                                          base_version=None)
    clash = finish(client, job, b"mine")
    assert (clash.status_code, clash.json()["author"]) == (409, "Bo")
    assert clash.json()["current"] == theirs.sha256
    assert finish(client, job, b"mine", base_version=theirs.sha256).status_code == 200


def test_a_stale_start_is_refused_before_anything_is_sent(client):
    client.app.state.store.write(MANLIO, "render/base.wav", b"x", author="Bo", base_version=None)
    assert client.post(NEW, json={"path": "render/base.wav", "size": 4}).status_code == 409


def test_names_and_sizes_are_checked_at_the_start(client, monkeypatch):
    assert client.post(NEW, json={"path": "../x.wav", "size": 4}).json()["error"] == "bad_path"
    big = client.post(NEW, json={"path": "render/x.wav", "size": 3 * 1024**3})
    assert big.status_code == 413
    monkeypatch.setattr("rambass.hosted.uploads.KEEP_FREE", 10**18)
    full = client.post(NEW, json={"path": "render/x.wav", "size": 4})
    assert (full.status_code, full.json()["error"]) == (507, "disk_full")


def test_an_upload_belongs_to_who_began_it(client, member):
    job = begin(client)
    assert put(member, job, 0, b"0123").status_code == 404
    assert client.delete(f"/api/v1/uploads/{job['id']}").status_code == 204
    assert put(client, job, 0, b"0123").status_code == 404


def test_forgotten_uploads_are_cleared(client, data_dir):
    job = begin(client)
    with Session(client.app.state.engine) as db:
        row = db.get(Upload, job["id"])
        row.created_at = "2020-01-01T00:00:00Z"
        db.add(row)
        db.commit()
    kept = begin(client, path="render/other.wav")
    assert [p.name for p in (data_dir / "uploads").iterdir()] == [kept["id"]]


def test_an_empty_file(client):
    job = begin(client, path="lyrics.srt", size=0)
    assert finish(client, job, b"").status_code == 200
