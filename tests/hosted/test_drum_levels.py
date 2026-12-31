"""How loud each drum of the grid sounds: set once for a song, the same for whoever opens it."""

from __future__ import annotations

import pytest
from hosted_helpers import MANLIO
from test_drums_build import make

from rambass.manifest import Section

URL = f"/api/v1/songs/{MANLIO}/drums"


@pytest.fixture
def song(client, data_dir):
    return make(data_dir, sections=[Section("intro", 1)], drum_additions=[], drum_removals=[])


def put(client, levels, replace=False, status=200):
    response = client.put(f"{URL}/levels", json={"levels": levels, "replace": replace})
    assert response.status_code == status, response.text
    return response.json()


def test_one_persons_mix_is_everybodys(client, member, song):
    assert client.get(URL).json()["levels"] is None      # nobody has set any
    assert put(client, {"kick": 1.35, "snare": 1.25})["levels"] == {"kick": 1.35, "snare": 1.25}
    assert member.get(URL).json()["levels"] == {"kick": 1.35, "snare": 1.25}


def test_each_slider_moves_its_own_drum_only(client, member, song):
    put(client, {"kick": 1.35})
    # Member's page was opened before that, and only says what they moved.
    assert put(member, {"hihat_closed": 0.4})["levels"] == {"kick": 1.35, "hihat_closed": 0.4}
    assert put(client, {"kick": 1})["levels"] == {"hihat_closed": 0.4}


def test_all_back_to_full_is_a_setting_too(client, song):
    put(client, {"kick": 1.35})
    assert put(client, {}, replace=True)["levels"] == {}
    assert client.get(URL).json()["levels"] == {}        # not "nobody has set any"


def test_it_changes_nothing_of_the_part(client, song):
    before = client.get(URL).json()
    put(client, {"kick": 0.5})
    after = client.get(URL).json()
    assert after["version"] == before["version"] and after["rebuild"] == before["rebuild"]
    assert after["sections"] == before["sections"]


def test_only_the_grids_drums_and_the_sliders_range(client, song):
    put(client, {"kazoo": 1.0}, status=422)
    put(client, {"kick": 1.6}, status=422)
    put(client, {"kick": -0.1}, status=422)


def test_a_file_somebody_broke_by_hand_does_not_stop_the_grid(client, song):
    song.path("qa").mkdir(exist_ok=True)
    song.path("qa", "drum-levels.yaml").write_text("levels: [", encoding="utf-8")
    assert client.get(URL).json()["levels"] is None
    assert put(client, {"kick": 0.5})["levels"] == {"kick": 0.5}


def test_the_drums_all_together_have_one_too(client, member, song):
    put(client, {"master": 0.7, "kick": 1.2})
    assert member.get(URL).json()["levels"] == {"master": 0.7, "kick": 1.2}
