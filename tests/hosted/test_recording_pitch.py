"""The recording is heard at the pitch of the gig: `tuning` and `recording_tuning` are both
counted from standard, and only their difference is applied."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from hosted_helpers import MANLIO, add_song, login

from rambass.audio import AudioError
from rambass.hosted.previews import Previews, pitch_filter
from rambass.manifest import Song

SONG = f"/api/v1/songs/{MANLIO}"


def by_the_site(src: Path) -> bool:
    """The stick clicks, which the site writes in the background after a change of facts. Their
    player copy lands whenever that job ends, so counting it made these tests fail at random."""
    return src.name in ("sticks.wav", "click.wav")


@pytest.fixture
def made(make_client, data_dir):
    """The site, and what each preview was asked to be shifted by."""
    shifts: list[int] = []

    def encode(src, dst, shift=0):
        if not by_the_site(src):
            shifts.append(shift)
        dst.write_bytes(f"copy {shift}".encode())

    folder = data_dir / "project" / "songs" / MANLIO
    for name in ("source/manlio.mp3", "stems/drums.wav", "stems/bass.wav", "render/manlio.wav"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(name.encode())
    return login(make_client(encode=encode)), shifts


def tune(client, **facts) -> dict:
    version = client.get(SONG).json()["version"]
    response = client.patch(f"{SONG}/facts", json={"base_version": version, **facts})
    assert response.status_code == 200, response.text
    return response.json()


def outputs(page: dict) -> dict:
    return {o["path"]: o for p in page["pieces"] for o in p["outputs"]}


def test_the_shift_is_the_difference_between_the_gig_and_the_recording(made):
    client, _ = made
    page = tune(client, tuning=-2, recording_tuning=-1)
    assert page["facts"]["recording_tuning"] == -1
    found = outputs(page)
    assert found["source/manlio.mp3"]["shift"] == -1
    assert found["stems/bass.wav"]["shift"] == -1
    # Drums have no pitch to match, and the backing track is made at the pitch of the gig.
    assert "shift" not in found["stems/drums.wav"]
    assert "shift" not in found["render/manlio.wav"]


def test_nothing_is_shifted_until_somebody_says_what_the_recording_is(made):
    client, _ = made
    page = tune(client, tuning=-2)
    assert page["facts"]["recording_tuning"] is None
    found = outputs(page)["source/manlio.mp3"]
    assert "shift" not in found and found["pitch_unknown"] is True
    # Standard is an answer, "nobody knows" is not, and both can be said.
    assert outputs(tune(client, recording_tuning=0))["source/manlio.mp3"]["shift"] == -2
    assert tune(client, recording_tuning="unknown")["facts"]["recording_tuning"] is None


def test_a_shifted_copy_is_made_even_of_an_mp3_and_kept_apart(made):
    client, shifts = made
    tune(client, tuning=-2, recording_tuning=-1)
    previews = client.app.state.previews
    assert previews.wait_idle()
    for found in previews.folder.glob("*.shift*.m4a"):  # warmed: made again on request
        found.unlink()
    shifts.clear()
    where = f"{SONG}/preview?path=source/manlio.mp3"
    assert client.get(where).content == b"source/manlio.mp3"      # as it is
    assert client.get(f"{where}&shift=-1").status_code == 202
    assert previews.wait_idle()
    assert client.get(f"{where}&shift=-1").content == b"copy -1"
    assert client.get(where).content == b"source/manlio.mp3"
    assert shifts == [-1]
    assert client.get(f"{where}&shift=13").status_code == 422


def test_the_server_says_how_far_a_preview_moves_not_the_browser(made):
    """The browser only says gig or original; what moves, and how far, is `pitch.clip_shift`,
    for a preview as for a drum clip."""
    client, shifts = made
    where = f"{SONG}/preview?path="
    # Nothing said about the recording: asking for a shift plays it as it is.
    assert client.get(f"{where}source/manlio.mp3&shift=-1").content == b"source/manlio.mp3"
    tune(client, tuning=-2, recording_tuning=-1)
    previews = client.app.state.previews
    assert previews.wait_idle()
    shifts.clear()
    # An old page asking for another number gets the pitch of the gig.
    assert client.get(f"{where}source/manlio.mp3&shift=3").content == b"copy -1"
    # The drum stem is never moved, whatever is asked.
    assert client.get(f"{where}stems/drums.wav&shift=-1").status_code == 202
    assert previews.wait_idle()
    assert client.get(f"{where}stems/drums.wav&shift=-1").content == b"copy 0"
    assert shifts == [0]


def test_the_pitch_moves_and_the_length_does_not():
    assert pitch_filter(-12).startswith("rubberband=pitch=0.5")
    assert "tempo" not in pitch_filter(-1)


def test_the_manifest_keeps_standard_and_unknown_apart(tmp_path):
    base = {"slug": "x", "title": "X", "album": "a"}
    assert Song.from_dict(base).recording_tuning is None
    assert "recording_tuning" not in Song.from_dict(base).to_dict()
    assert Song.from_dict({**base, "recording_tuning": 0}).to_dict()["recording_tuning"] == 0


# one switch per song ---------------------------------------------------------------------
def test_the_page_says_the_shift_of_the_song_once(made):
    client, _ = made
    page = tune(client, tuning=-2, recording_tuning=-1)
    assert page["pitch"] == {"shift": -1}
    assert tune(client, recording_tuning="unknown")["pitch"] == {"pitch_unknown": True}
    assert tune(client, tuning=0)["pitch"] == {}


def test_the_key_of_the_recording_says_how_far(made):
    """Manlio: Em shapes a step down sound Dm; the album, Em shapes in Eb, sounds D#m."""
    client, _ = made
    page = tune(client, key="Em", tuning=-2, recording_key="D#m")
    assert page["facts"]["recording_key"] == "D#m" and page["facts"]["recording_tuning"] is None
    assert page["pitch"]["shift"] == -1
    assert outputs(page)["source/manlio.mp3"]["shift"] == -1
    assert "shift" not in outputs(page)["stems/drums.wav"]
    # Flats are the same notes, and the keys win over the tunings.
    assert tune(client, recording_key="Ebm", recording_tuning=0)["pitch"]["shift"] == -1
    # Empty is "nobody has said": the tunings answer again.
    assert tune(client, recording_key="")["pitch"]["shift"] == -2


def test_a_recording_key_that_does_not_fit_is_refused_in_a_sentence(made):
    client, _ = made
    tune(client, key="Em", tuning=-2)
    version = client.get(SONG).json()["version"]
    answer = client.patch(f"{SONG}/facts", json={"base_version": version, "recording_key": "D#"})
    assert answer.status_code == 422
    assert "is major and the key of the song (Em) is minor" in answer.json()["message"]
    answer = client.patch(f"{SONG}/facts", json={"base_version": version, "recording_key": "X"})
    assert answer.status_code == 422 and "not a key" in answer.json()["message"]
    assert client.get(SONG).json()["facts"]["recording_key"] == ""


def test_a_key_that_does_not_fit_written_by_hand_is_said_and_the_song_still_opens(made, data_dir):
    client, _ = made
    tune(client, key="Em", tuning=-2, recording_tuning=-1)
    manifest = data_dir / "project" / "songs" / MANLIO / "song.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + "recording_key: D#\n",
                        encoding="utf-8")
    page = client.get(SONG).json()
    assert page["pitch"]["shift"] == -1  # the tunings stand in
    assert "is major and the key of the song (Em) is minor" in page["pitch"]["problem"]
    # Other facts can still be saved; the refusal is for saying the key that does not fit.
    assert tune(client, bpm=120)["facts"]["bpm"] == 120


def test_what_can_be_shifted_is_decided_in_one_place():
    from rambass.hosted.pitch import recorded

    for path in ("source/x.wav", "source/x.mp3", "practice/no_drums-aligned.wav",
                 "qa/in-context.wav", "stems/no_drums.wav", "stems/vocals.wav"):
        assert recorded(path), path
    # The original drums stretched onto the grid are still drums: no pitch to move.
    for path in ("stems/drums.wav", "stems/parts/kick.wav", "qa/candidate.wav",
                 "practice/drums-aligned.wav",
                 "render/base.wav", "source/notes.txt", "video/x.mp4"):
        assert not recorded(path), path


# warming ---------------------------------------------------------------------------------
@pytest.fixture
def warmed(make_client, data_dir):
    """The site, and which copy of which file was made."""
    made: list[tuple[str, int]] = []

    def encode(src, dst, shift=0):
        if not by_the_site(src):
            made.append((src.name, shift))
        dst.write_bytes(b"x")

    folder = data_dir / "project" / "songs" / MANLIO
    for name in ("source/manlio.wav", "stems/drums.wav", "stems/bass.wav", "render/manlio.wav"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(name.encode())
    return login(make_client(encode=encode)), made


def test_the_other_pitch_is_ready_before_anybody_flicks(warmed):
    client, made = warmed
    previews = client.app.state.previews
    tune(client, tuning=-2, recording_tuning=-1)
    assert previews.wait_idle()
    shifted = {name for name, shift in made if shift}
    assert {name for name, shift in made if shift == -1} == shifted == {"manlio.wav", "bass.wav"}
    store = client.app.state.store
    row = store.write(MANLIO, "source/manlio.wav", b"newer", author="A",
                      base_version=store.version(MANLIO, "source/manlio.wav"))
    assert previews.wait_idle()
    assert previews.ready(row.sha256) and previews.ready(row.sha256, -1)
    # A song with nothing to shift gets no second copy.
    made.clear()
    tune(client, recording_tuning=-2)
    assert previews.wait_idle() and not any(shift for _, shift in made)


def test_warming_never_pushes_out_what_is_there(warmed):
    client, made = warmed
    previews = client.app.state.previews
    previews.keep_bytes = 0
    tune(client, tuning=-2, recording_tuning=-1)
    assert previews.wait_idle() and not any(shift for _, shift in made)


def test_a_guess_never_pushes_out_a_copy_somebody_listens_to(make_client, data_dir):
    """Three songs with a shift, three recorded files each, a cache with room for two guesses
    beside the copy that is there. The copy stays; the guesses that do not fit are not made, and
    the one that was made in vain is dropped rather than making room for itself."""
    made: list[str] = []

    def encode(src, dst, shift=0):
        made.append(f"{src.name}{shift}")
        dst.write_bytes(b"x" * 60)

    for number in (1, 2, 3):
        folder = add_song(data_dir, f"guess/0{number}-song", tuning=-2, recording_tuning=-1)
        for name in ("source/song.wav", "stems/bass.wav", "stems/vocals.wav"):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(f"{number} {name}".encode())
    previews = login(make_client(encode=encode)).app.state.previews
    previews.folder.mkdir(parents=True, exist_ok=True)
    listened = previews.folder / "someone-listens.m4a"
    listened.write_bytes(b"y" * 100)
    previews.keep_bytes = 250
    previews.warm()
    assert previews.wait_idle()
    assert listened.is_file()
    kept = sorted(previews.folder.glob("*.shift-1.m4a"))
    assert len(kept) == 2
    assert sum(p.stat().st_size for p in previews.folder.glob("*.m4a")) <= 250
    assert len(made) <= 3  # the two that fit, and at most one that found out it did not


def test_a_guess_somebody_then_asks_for_is_made_like_any_request(make_client, data_dir):
    """Once a person is waiting for it, it is theirs: made, and the oldest copies make room --
    also when they ask while the guess is being made."""
    folder = add_song(data_dir, "guess/01-song", tuning=-2, recording_tuning=-1)
    (folder / "source").mkdir(parents=True, exist_ok=True)
    (folder / "source/song.wav").write_bytes(b"song")
    asked: list[str] = []

    def encode(_src, dst, shift=0):
        if not asked:  # somebody presses play on it while ffmpeg is at work
            asked.append(sha)
            previews.request("guess/01-song", "source/song.wav", sha, shift=-1)
        dst.write_bytes(b"x" * 60)

    client = login(make_client(encode=encode))
    previews = client.app.state.previews
    previews.folder.mkdir(parents=True, exist_ok=True)
    old = previews.folder / "old.m4a"
    old.write_bytes(b"y" * 50)
    previews.keep_bytes = 100
    sha = client.app.state.store.version("guess/01-song", "source/song.wav")
    previews.request("guess/01-song", "source/song.wav", sha, waiting=False, shift=-1, guess=True)
    assert previews.wait_idle()
    assert asked and previews.ready(sha, -1) and not old.exists()


class StubStore:
    """Just enough of a store for the queue: every file is at the version named after it."""

    def version(self, _ref, path):
        return sha_of(path)

    def path(self, _ref, path):
        return Path("nowhere") / path


def sha_of(path: str) -> str:
    return "sha-" + path.replace("/", "-")


def copies_of(size: int):
    def encode(_src, dst, shift=0):
        dst.write_bytes(b"x" * size)
    return encode


def test_a_guess_is_the_first_copy_trimmed_when_somebody_asks(tmp_path):
    """The guesses are the newest files, so trimming by age would keep them and evict the copy
    somebody listened to -- one request after warming, not during it. A guess is stored as the
    oldest copy there is, so it goes first."""
    previews = Previews(tmp_path, StubStore(), encode=copies_of(100), keep_bytes=300)
    previews.request("a/b", "source/heard.wav", sha_of("source/heard.wav"))
    assert previews.wait_idle()
    for path in ("stems/bass.wav", "stems/vocals.wav"):
        previews.request("a/b", path, sha_of(path), waiting=False, shift=-1, guess=True)
    assert previews.wait_idle()
    assert len(list(tmp_path.glob("*.m4a"))) == 3
    previews.request("a/b", "render/base.wav", sha_of("render/base.wav"))
    assert previews.wait_idle()
    assert previews.ready(sha_of("source/heard.wav")) and previews.ready(sha_of("render/base.wav"))
    assert len(list(tmp_path.glob("*.shift-1.m4a"))) == 1
    previews.stop()


def test_a_copy_that_is_played_is_kept_longer(made):
    """Trimming is least recently heard first: sending a copy makes it the newest. That is also
    how a guess that somebody then plays stops being the first to go."""
    client, _ = made
    tune(client, tuning=-2, recording_tuning=-1)
    previews = client.app.state.previews
    assert previews.wait_idle()
    sha = client.app.state.store.version(MANLIO, "source/manlio.mp3")
    copy = previews.ready(sha, -1)
    os.utime(copy, (1_000_000, 1_000_000))
    assert client.get(f"{SONG}/preview?path=source/manlio.mp3&shift=-1").status_code == 200
    assert copy.stat().st_mtime > time.time() - 600


def test_somebody_asking_while_a_guess_measures_itself_is_not_lost(tmp_path, monkeypatch):
    """The room is measured outside the lock (ffprobe can take a while); a person asking then
    must still get the copy, not a guess that quietly gave up."""
    (tmp_path / "old.m4a").write_bytes(b"y" * 250)
    previews = Previews(tmp_path, StubStore(), encode=copies_of(100), keep_bytes=300)
    sha = sha_of("source/song.wav")

    def estimate(*_):
        previews.request("a/b", "source/song.wav", sha, shift=-1)  # presses play meanwhile
        return 100

    monkeypatch.setattr(previews, "_estimate", estimate)
    previews.request("a/b", "source/song.wav", sha, waiting=False, shift=-1, guess=True)
    assert previews.wait_idle()
    assert previews.ready(sha, -1)
    previews.stop()


class FullDisk:
    def fits(self, _size, _keep_free):
        return False


def test_a_guess_that_cannot_be_made_is_not_called_damaged(tmp_path):
    """A guess on a nearly full disk, or one ffmpeg fails on, is dropped: somebody pressing play a
    moment later must be tried for, not told for a minute that the file may be damaged."""
    previews = Previews(tmp_path, StubStore(), encode=copies_of(100), room=FullDisk())
    sha = sha_of("source/song.wav")
    previews.request("a/b", "source/song.wav", sha, waiting=False, shift=-1, guess=True)
    assert previews.wait_idle()
    assert not previews.ready(sha, -1) and not previews.failed(sha, -1)

    def broken(*_args, **_kwargs):
        raise AudioError("ffmpeg could not make the preview")

    previews.room = None
    previews.encode = broken
    previews.request("a/b", "source/song.wav", sha, waiting=False, shift=-1, guess=True)
    assert previews.wait_idle()
    assert not previews.failed(sha, -1)
    # Somebody asking is told.
    previews.request("a/b", "source/song.wav", sha, shift=-1)
    assert previews.wait_idle()
    assert previews.failed(sha, -1)
    previews.stop()


def test_at_start_up_every_song_with_a_shift_is_warmed(warmed):
    client, made = warmed
    previews = client.app.state.previews
    tune(client, tuning=-2, recording_tuning=-1)
    assert previews.wait_idle()
    for found in previews.folder.glob("*.shift*.m4a"):
        found.unlink()
    made.clear()
    previews.warm()
    assert previews.wait_idle()
    assert sorted(made) == [("bass.wav", -1), ("manlio.wav", -1)]
