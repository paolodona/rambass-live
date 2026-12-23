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
