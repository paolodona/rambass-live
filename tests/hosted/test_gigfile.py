"""The gig file: what the player on stage gets. Seconds from the first click, checked files, and
nothing left out silently."""

from __future__ import annotations

import hashlib
import io
import json
import wave
import zipfile

import pytest
from hosted_helpers import MANLIO, SUPERMAN, TONNO
from test_show import change, full, sound  # noqa: F401 -- a fixture

from rambass import lyrics, provenance
from rambass.lyrics import LyricLine
from rambass.manifest import Section, load_song

API = "/api/v1"


@pytest.fixture
def gig(client, full):  # noqa: F811
    def _gig():
        got = client.get(f"{API}/show/gig")
        assert got.status_code == 200, got.text
        assert 'filename="gig.rambashow"' in got.headers["content-disposition"]
        box = zipfile.ZipFile(io.BytesIO(got.content))
        assert box.testzip() is None
        data = json.loads(box.read("show.json"))
        return data, box, {s["ref"]: s for s in data["songs"]}
    return _gig


def test_every_file_is_there_with_its_checksum(gig):
    data, box, songs = gig()
    assert data["format"] == 1 and [s["number"] for s in data["songs"]] == [1, 2, 3]
    for song in songs.values():
        for file in song["files"].values():
            body = box.read(file["path"])
            assert len(body) == file["bytes"]
            assert hashlib.sha256(body).hexdigest() == file["sha256"]
    assert set(songs[SUPERMAN]["files"]) == {"backing", "count", "video"}
    assert set(songs[TONNO]["files"]) == {"card"} and songs[TONNO]["silent"]


def test_the_count_in_is_made_from_the_songs_own_numbers_not_from_an_old_file(gig, songs):
    """After a rehearsal somebody only changes "Count-in bars", and sticks.wav is behind."""
    change(songs, SUPERMAN, count_in_bars=1)
    _data, box, all_songs = gig()
    song = all_songs[SUPERMAN]
    with wave.open(io.BytesIO(box.read(song["files"]["count"]["path"]))) as sticks:
        seconds = sticks.getnframes() / sticks.getframerate()
    assert song["count_in"] == pytest.approx(4 * 60 / 140, abs=1e-3)
    assert seconds == pytest.approx(song["count_in"] + 0.15, abs=0.01)
    assert len(song["clicks"]) == 4 and song["beats"][0] == [song["count_in"], 1, 1]


def test_the_bands_own_count_in_and_then_the_final_bounce(gig, songs):
    folder = songs / SUPERMAN / "render"
    sound(folder / "count-in.wav", 3)
    song = gig()[2][SUPERMAN]
    assert song["files"]["count"]["bytes"] == (folder / "count-in.wav").stat().st_size
    assert (song["files"]["count"]["at"], song["files"]["backing"]["at"]) == (0, song["count_in"])
    sound(folder / "final.wav", 103)
    song = gig()[2][SUPERMAN]
    assert "count" not in song["files"], "it is in the bounce already"
    assert song["files"]["backing"]["at"] == 0
    assert song["files"]["backing"]["bytes"] == (folder / "final.wav").stat().st_size
    assert len(song["clicks"]) == 8, "the teleprompter still counts"


def test_places_are_seconds_from_the_first_click(gig, songs):
    change(songs, SUPERMAN, sections=[Section(name="verse", bar=5)], bars=20)
    lyrics.save(songs / SUPERMAN / "lyrics.srt",
                [LyricLine(4, 5, "Ciao"), LyricLine(5, 6, "Milano")])
    _data, _box, all_songs = gig()
    song = all_songs[SUPERMAN]
    bar = 4 * 60 / 140
    assert song["sections"][0]["at"] == pytest.approx(6 * bar, abs=1e-3)
    assert [round(p["at"], 3) for p in song["pedal"]] == [round(2 * bar, 3), round(10 * bar, 3)]
    assert (song["pedal"][1]["bank"], song["pedal"][1]["program"]) == (0, 6)
    assert [c["text"] for c in song["wall"]] == ["Ciao", "Milano"]
    assert [c["text"] for c in song["prompter"]] == ["Ciao Milano"]


def put_video(client, songs, source):
    """A video written to the site, as *source*, with the stamps `video render` leaves."""
    store, path = client.app.state.store, "video/superman.mp4"
    film = store.path(SUPERMAN, path).read_bytes() + b"\0\0\0\x08free"
    store.write(SUPERMAN, path, film, author="A", source=source,
                base_version=store.version(SUPERMAN, path))
    song = load_song(songs / SUPERMAN)
    words = song.path("video", "superman.ass")
    words.write_text("the words, laid out", encoding="utf-8")
    provenance.stamp(song, words, step="video ass", inputs=[song.path("lyrics.srt")])
    provenance.stamp(song, song.path("video", "superman.mp4"), step="video render",
                     inputs=[words])


def test_the_video_is_played_whoever_made_it(client, gig, songs):
    """One file per song: what was watched at home is what is on the wall (Paolo, 2027-01-01)."""
    lyrics.save(songs / SUPERMAN / "lyrics.srt", [LyricLine(4, 5, "Ciao")])
    for source in ("job", "site"):
        put_video(client, songs, source)
        superman = gig()[2][SUPERMAN]
        assert "video" in superman["files"]
        assert not [p for p in superman["problems"] if "video" in p]


def test_a_video_older_than_the_words_is_played_and_said(client, gig, songs):
    lyrics.save(songs / SUPERMAN / "lyrics.srt", [LyricLine(4, 5, "Ciao")])
    put_video(client, songs, "job")
    lyrics.save(songs / SUPERMAN / "lyrics.srt", [LyricLine(4, 5, "Ciao ciao")])
    superman = gig()[2][SUPERMAN]
    assert "video" in superman["files"]
    assert ("The video was made before the last changes to the lyrics, so it needs making "
            "again.") in superman["problems"]


def test_words_with_no_video_are_said(gig, songs):
    lyrics.save(songs / SUPERMAN / "lyrics.srt", [LyricLine(4, 5, "Ciao")])
    (songs / SUPERMAN / "video" / "superman.mp4").unlink()
    assert ("There is no video yet, so the words show as plain text."
            in gig()[2][SUPERMAN]["problems"])


def test_what_is_missing_is_said(gig):
    data, _box, songs = gig()
    assert "There is no backing track." in songs[MANLIO]["problems"]
    assert songs[MANLIO]["silent"]
    assert any("nowhere/99-gone" in p for p in data["problems"])


def test_a_song_can_run_on_into_the_next(gig, songs):
    path = songs.parent / "setlists" / "gig.yaml"
    path.write_text(f"name: G\nsongs:\n  - {{song: {SUPERMAN}, run_on: true}}\n  - {MANLIO}\n",
                    encoding="utf-8")
    _data, _box, all_songs = gig()
    assert all_songs[SUPERMAN]["run_on"] and not all_songs[MANLIO]["run_on"]


def test_the_same_show_has_the_same_id(gig, songs):
    first = gig()[0]["id"]
    assert gig()[0]["id"] == first
    change(songs, SUPERMAN, title="Other")
    assert gig()[0]["id"] != first


def test_only_for_the_band(anonymous, full):  # noqa: F811
    assert anonymous.get(f"{API}/show/gig").status_code == 401


def test_the_player_is_told_where_drive_keeps_every_file(client, gig, songs):
    """By the names Drive has now, somebody's renamed folder included, and only what is up there."""
    from sqlmodel import Session

    from rambass.hosted.drive.models import DriveFile, DriveFolder

    lyrics.save(songs / SUPERMAN / "lyrics.srt", [LyricLine(4, 5, "Ciao")])
    before = gig()[0]
    assert before["drive"] is None, "no Drive, nothing to compare"
    store = client.app.state.store
    backing = next(p for p in store.files(SUPERMAN) if p.startswith("render/")
                   and store.version(SUPERMAN, p)
                   == gig()[2][SUPERMAN]["files"]["backing"]["sha256"])
    with Session(store.engine) as db:
        for i, (key, name, parent) in enumerate((
                ("root", "Rambass Live", None), ("songs", "Songs", "0"),
                ("album:x", "Album", "1"), (f"song:{SUPERMAN}", "Superman (new)", "2"),
                (f"song:{SUPERMAN}/Audio", "Audio", "3"))):
            db.add(DriveFolder(folder_id=str(i), key=key, name=name, parent_id=parent))
        db.add(DriveFile(ref=SUPERMAN, path=backing, folder=f"song:{SUPERMAN}/Audio",
                         name="Base.wav", file_id="f", synced_sha=store.version(SUPERMAN, backing)))
        db.add(DriveFile(ref=SUPERMAN, path="lyrics.srt", folder=f"song:{SUPERMAN}/Lyrics",
                         name="lyrics.srt", file_id="g", synced_sha="older"))
        db.commit()
    data = gig()[0]
    found = {d["file"]: d for d in data["drive"] if d["file"] in (backing, "lyrics.srt")}
    assert found[backing]["path"] == "Songs/Album/Superman (new)/Audio/Base.wav"
    assert found[backing]["bytes"] and len(found[backing]["sha256"]) == 64
    assert found["lyrics.srt"]["path"] is None, "Drive has an older one"
    assert data["id"] == before["id"], "Drive says nothing about how the show plays"


def test_a_backing_track_the_song_page_warns_about_is_said_here_too(gig, songs):
    change(songs, SUPERMAN, bars=200)
    assert any(p.startswith("Backing track: It is shorter than the 200 bars")
               for p in gig()[2][SUPERMAN]["problems"])
