"""The recording is heard at the pitch of the gig: `tuning` and `recording_tuning` are both
counted from standard, and only their difference is applied."""

from __future__ import annotations

import pytest
from hosted_helpers import MANLIO, login

from rambass.hosted.previews import pitch_filter
from rambass.manifest import Song

SONG = f"/api/v1/songs/{MANLIO}"


@pytest.fixture
def made(make_client, data_dir):
    """The site, and what each preview was asked to be shifted by."""
    shifts: list[int] = []

    def encode(_src, dst, shift=0):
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
    where = f"{SONG}/preview?path=source/manlio.mp3"
    assert client.get(where).content == b"source/manlio.mp3"      # as it is
    assert client.get(f"{where}&shift=-1").status_code == 202
    assert client.app.state.previews.wait_idle()
    assert client.get(f"{where}&shift=-1").content == b"copy -1"
    assert client.get(f"{where}&shift=1").status_code == 202
    assert client.app.state.previews.wait_idle()
    assert client.get(f"{where}&shift=1").content == b"copy 1"
    assert client.get(f"{where}&shift=-1").content == b"copy -1"
    assert shifts.count(-1) == 1
    assert client.get(f"{where}&shift=13").status_code == 422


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


def test_what_can_be_shifted_is_decided_in_one_place():
    from rambass.hosted.pitch import recorded

    for path in ("source/x.wav", "source/x.mp3", "practice/no_drums-aligned.wav",
                 "qa/in-context.wav", "stems/no_drums.wav", "stems/vocals.wav"):
        assert recorded(path), path
    for path in ("stems/drums.wav", "stems/parts/kick.wav", "qa/candidate.wav",
                 "render/base.wav", "source/notes.txt", "video/x.mp4"):
        assert not recorded(path), path


# warming ---------------------------------------------------------------------------------
@pytest.fixture
def warmed(make_client, data_dir):
    """The site, and which copy of which file was made."""
    made: list[tuple[str, int]] = []

    def encode(src, dst, shift=0):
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
