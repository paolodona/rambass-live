"""One request, one file or one song must not take the site down for everybody."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml
from anyio import run as run_async
from hosted_helpers import MANLIO, SUPERMAN

from rambass.audio import AudioError, ffmpeg_path, ffprobe_path, write_wav
from rambass.hosted import page, previews, uploads
from rambass.hosted.limits import MAX_BODY
from rambass.hosted.room import Room
from rambass.hosted.store import Invalid, TooBig
from rambass.manifest import load_song
from rambass.songfiles import size_limit

REPO = Path(__file__).resolve().parents[2]
NEW = f"/api/v1/songs/{MANLIO}/uploads"
MB = 1024 * 1024


# request bodies -----------------------------------------------------------------------------
def send(app, method: str, path: str, blocks: list[bytes], **headers: str) -> tuple[int, int]:
    """`(status, blocks read)` of one request, spoken to the app directly."""
    read, status = [], []

    async def receive():
        if len(read) == len(blocks):
            return {"type": "http.disconnect"}
        read.append(1)
        return {"type": "http.request", "body": blocks[len(read) - 1],
                "more_body": len(read) < len(blocks)}

    async def reply(message):
        if message["type"] == "http.response.start":
            status.append(message["status"])

    names = {"host": "live.test", "content-type": "application/json", **headers}
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
             "scheme": "https", "path": path, "raw_path": path.encode(), "query_string": b"",
             "root_path": "", "client": ("127.0.0.1", 1), "server": ("live.test", 443),
             "headers": [(k.replace("_", "-").encode(), v.encode()) for k, v in names.items()]}
    run_async(app, scope, receive, reply)
    return status[0], len(read)


BIG = [b"[" + b"[]," * 20_000] * 100  # 6 MB of JSON, in 60 kB pieces


@pytest.mark.parametrize("method, path", [
    ("POST", f"/api/v1/songs/{MANLIO}/restore"), ("PATCH", f"/api/v1/songs/{MANLIO}/facts"),
    ("POST", "/api/v1/drive/connect"), ("POST", "/api/v1/cli/uploads"), ("POST", "/nowhere"),
    # Close to the names of the routes that take a file, and not one of them.
    ("POST", "/api/v1/uploads/x/chunks/0"), ("PUT", "/api/v1/uploads/x/chunks/0/more"),
])
def test_a_stranger_cannot_make_the_site_read_a_huge_body(anonymous, method, path):
    size = str(sum(map(len, BIG)))
    assert send(anonymous.app, method, path, BIG, content_length=size) == (413, 0)
    # Without a length the bytes are counted, and it stops as soon as there are too many.
    status, read = send(anonymous.app, method, path, BIG, transfer_encoding="chunked")
    assert status == 413 and read <= MAX_BODY // len(BIG[0]) + 1


def test_a_file_in_parts_is_still_refused_before_it_is_read(anonymous):
    for path in ("/api/v1/uploads/x/chunks/0", "/api/v1/cli/uploads/x/chunks/0",
                 "/api/v1/cli/file"):
        kind = {"content_type": "application/octet-stream", "content_length": "6000000"}
        status, read = send(anonymous.app, "PUT", path, BIG, **kind)
        assert status in (401, 422) and read == 0


def test_a_body_under_the_limit_arrives_whole(client):
    version = client.get(f"/api/v1/songs/{MANLIO}").json()["version"]
    notes = "à" * 20_000  # the longest notes there may be
    done = client.patch(f"/api/v1/songs/{MANLIO}/facts",
                        json={"base_version": version, "notes": notes})
    assert done.status_code == 200 and done.json()["facts"]["notes"] == notes
    parts = client.post(f"/api/v1/songs/{MANLIO}/pieces/facts/comments",
                        content=iter([b'{"text": ', b'"in two parts"}']),
                        headers={"content-type": "application/json"})
    assert parts.json()["text"] == "in two parts"


# files --------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["midi/a.mid", "lyrics.srt", "video/x.ass", "video/x.png",
                                  "reaper/x.rpp"])
def test_a_file_far_too_big_for_its_kind_never_lands(client, path):
    store = client.app.state.store
    limit = size_limit(path)
    assert limit <= 50 * MB
    if limit <= 5 * MB:
        with pytest.raises(TooBig):
            store.write(MANLIO, path, bytes(limit + 1), author="A", base_version=None)
    refused = client.post(NEW, json={"path": path, "size": limit + 1})  # before it is sent
    assert (refused.status_code, refused.json()["error"]) == (413, "too_big")
    assert client.post(NEW, json={"path": path, "size": limit}).status_code == 201


def test_audio_and_video_may_be_big():
    assert size_limit("render/base.wav") == size_limit("video/x.MP4") == 2 * 1024**3


# song.yaml ----------------------------------------------------------------------------------
BOMB = ("a: &a [x, x, x, x, x, x, x, x, x, x]\n"
        "b: &b [*a, *a, *a, *a, *a, *a, *a, *a, *a, *a]\ntitle: *b\n")


@pytest.mark.parametrize("text", [
    BOMB, "title: [a, b]", f"title: {'x' * 201}", f"key: {'x' * 41}", f"notes: {'x' * 20_001}",
    f"title: x\nslug: {'a' * 300}", "title: x\nslug: ../x", "title: x\nslug: A B",
    "source: {backing_track: /etc/passwd}", "source: {backing_track: ../x.wav}",
    "source: {audio: 'C:/x.wav'}", "source: {audio: ../../x.wav}",
    "video: {lyrics: ../../x.srt}",
    "bars: 1000000000", "bars: .inf", "tempo: {bpm: .nan}", "count_in: {bars: 5000}",
    "tempo: {bpm: 100, changes: [{bar: 2, bpm: 0}]}",
    "tempo: {bpm: 100, changes: [{bar: 2, bpm: .nan}]}",
    "[" * 5000,
])
def test_a_song_that_would_break_the_pages_is_refused(client, text):
    store = client.app.state.store
    before = store.version(MANLIO, "song.yaml")
    with pytest.raises(Invalid):
        store.write(MANLIO, "song.yaml", text.encode(), author="A", base_version=before)
    assert store.version(MANLIO, "song.yaml") == before


def test_other_files_the_pages_read_are_checked_too(client):
    store = client.app.state.store
    for text in ("[" * 5000, "- a list", "a: &a []\nb: *a\n"):
        with pytest.raises(Invalid):
            store.write(MANLIO, "provenance.yaml", text.encode(), author="A", base_version=None)
    store.write(MANLIO, "provenance.yaml", b"midi/a.mid: {step: x}\n", author="A",
                base_version=None)
    with pytest.raises(Invalid):
        store.write("_project", "setlists/x.yaml", b"songs: &a []\nname: *a\n", author="A",
                    base_version=None)


@pytest.mark.parametrize("path", sorted((REPO / "songs").glob("[a-z]*/*/song.yaml")),
                         ids=lambda p: p.parent.name)
def test_every_real_song_is_accepted_and_can_be_edited(client, path):
    store = client.app.state.store
    ref = "covers/99-real"
    row = store.create_song(ref, path.read_bytes(), author="A")
    store.edit_song(ref, lambda s: setattr(s, "key", "Am"), author="A", base_version=row.sha256)


def test_one_song_that_cannot_be_read_does_not_hide_the_set(client, monkeypatch):
    real = page.pieces_for

    def odd(song, approvals):
        if song.slug == "manlio":
            raise OSError(36, "File name too long")
        return real(song, approvals)

    monkeypatch.setattr(page, "pieces_for", odd)
    got = client.get("/api/v1/set")
    assert got.status_code == 200
    rows = {row["ref"]: row for row in got.json()["order"]}
    assert rows[MANLIO]["problem"] and rows[MANLIO]["pieces"] == []
    assert rows[SUPERMAN]["problem"] is None and rows[SUPERMAN]["pieces"]
    assert MANLIO not in {item["ref"] for item in got.json()["todo"]}


def test_a_base_named_outside_the_song_gives_no_upload_and_no_error(client, data_dir, tmp_path):
    outside = tmp_path / "out.wav"
    outside.write_bytes(b"x")
    song = data_dir / "project" / "songs" / MANLIO / "song.yaml"
    content = yaml.safe_load(song.read_text(encoding="utf-8"))
    content["source"]["backing_track"] = str(outside)
    song.write_text(yaml.safe_dump(content), encoding="utf-8")  # as if it was there already
    assert load_song(song.parent).backing_track_path().is_file()
    got = client.get(f"/api/v1/songs/{MANLIO}")
    assert got.status_code == 200
    assert next(p for p in got.json()["pieces"] if p["key"] == "backing")["upload"] is None


# room on the disk ---------------------------------------------------------------------------
@pytest.fixture
def disk(monkeypatch):
    """A disk with as much room as the test says."""
    class Disk:
        free = 5 * 1024**3
    monkeypatch.setattr("rambass.hosted.room.free_bytes", lambda _folder: Disk.free)
    return Disk


def start(client, name: str, size: int):
    return client.post(NEW, json={"path": f"render/{name}.wav", "size": size})


def test_room_promised_to_one_upload_is_not_promised_again(client, disk):
    assert start(client, "a", 2 * 1024**3).status_code == 201
    second = start(client, "b", 2 * 1024**3)
    assert (second.status_code, second.json()["error"]) == (507, "disk_full")
    assert start(client, "c", 1000).status_code == 201


def test_a_disk_that_fills_up_meanwhile_stops_the_parts(client, disk):
    job = start(client, "a", 4).json()
    url = f"/api/v1/uploads/{job['id']}/chunks/0"
    raw = {"Content-Type": "application/octet-stream"}
    disk.free = uploads.KEEP_FREE
    full = client.put(url, content=b"0123", headers=raw)
    assert (full.status_code, full.json()["error"]) == (507, "disk_full")
    disk.free *= 2
    assert client.put(url, content=b"0123", headers=raw).status_code == 200


def test_a_few_uploads_at_a_time(client, member, data_dir, monkeypatch):
    for n in range(uploads.MAX_OPEN):
        assert start(client, str(n), 4).status_code == 201
    more = start(client, "more", 4)
    assert (more.status_code, more.json()["error"]) == (429, "too_many")
    assert start(member, "theirs", 4).status_code == 201
    # The same file again is the same wish: it takes the place of the first try.
    assert start(client, "0", 4).status_code == 201
    assert len(list((data_dir / "uploads").iterdir())) == uploads.MAX_OPEN + 1
    # One nobody touched for a while makes room, so a broken phone locks nobody out.
    monkeypatch.setattr(uploads, "IDLE_S", -1)
    assert start(client, "more", 4).status_code == 201
    assert len(list((data_dir / "uploads").iterdir())) == uploads.MAX_OPEN + 1


def test_the_site_keeps_to_its_share_of_the_disk(client, data_dir, engine, disk):
    disk.free = 10**15
    used = sum(p.stat().st_size for p in data_dir.rglob("*") if p.is_file())
    room = Room(data_dir, engine, used + 10 * MB)
    assert room.enough(9 * MB, 0) and not room.enough(11 * MB, 0)
    client.app.state.uploads.room = room
    assert start(client, "a", 6 * MB).status_code == 201
    assert not room.enough(6 * MB, 0)
    assert start(client, "b", 6 * MB).json()["error"] == "disk_full"


# previews -----------------------------------------------------------------------------------
@pytest.fixture
def sound(tmp_path) -> Path:
    import numpy as np

    try:
        ffmpeg_path()
    except AudioError:
        pytest.skip("no ffmpeg here")
    write_wav(tmp_path / "good.wav", np.zeros(2 * 8000, dtype="float32"), 8000)
    return tmp_path


def test_a_playlist_called_wav_is_not_played(sound):
    fake = sound / "concat.wav"
    fake.write_text("ffconcat version 1.0\n" + "file good.wav\n" * 200, encoding="utf-8")
    with pytest.raises(AudioError):
        previews.encode_m4a(fake, sound / "out.tmp")


@pytest.mark.parametrize("name, codec", [
    ("a.wav", "pcm_s24le"), ("a.aiff", "pcm_s16be"), ("a.flac", "flac"), ("a.mp3", "libmp3lame"),
    ("a.m4a", "aac"), ("a.ogg", "libvorbis"), ("a.opus", "libopus")])
def test_every_kind_of_audio_people_send_still_gets_a_preview(sound, name, codec):
    done = subprocess.run([ffmpeg_path(), "-v", "error", "-i", str(sound / "good.wav"), "-ar",
                           "48000", "-c:a", codec, str(sound / name)], capture_output=True)
    if done.returncode:
        pytest.skip(f"this ffmpeg cannot write {codec}")
    previews.encode_m4a(sound / name, sound / "out.tmp")
    assert (sound / "out.tmp").stat().st_size


def test_a_preview_has_an_end(sound, monkeypatch):
    monkeypatch.setattr(previews, "MAX_SECONDS", 1)
    previews.encode_m4a(sound / "good.wav", sound / "out.tmp")
    length = subprocess.run([ffprobe_path(), "-v", "error", "-show_entries", "format=duration",
                             "-of", "csv=p=0", str(sound / "out.tmp")], capture_output=True)
    assert float(length.stdout) < 1.2


def test_no_preview_is_made_on_a_full_disk(client, disk):
    disk.free = 1000
    url = f"/api/v1/songs/{SUPERMAN}/preview?path=render/superman.wav"
    client.get(url)
    assert client.app.state.previews.wait_idle()
    assert client.get(url).json()["error"] == "preview_failed"
