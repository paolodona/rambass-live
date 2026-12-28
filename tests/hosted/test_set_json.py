"""`/set.json`: the set as data, for comparing with the practice tool's copy."""

from __future__ import annotations

from fastapi.testclient import TestClient
from hosted_helpers import MANLIO, SUPERMAN

from rambass.manifest import load_song, save_song

PUBLIC_URL = "https://testserver"



def test_anyone_can_read_the_set_in_running_order(client, songs):
    song = load_song(songs / MANLIO)
    song.tuning, song.recording_tuning = -2, -1
    save_song(song, song.dir)
    anonymous = TestClient(client.app, base_url=PUBLIC_URL)

    response = anonymous.get("/set.json")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert (data["format"], data["source"]) == ("rambass-set/1", "live")
    assert data["setlist"] == "The gig"
    assert [(s["position"], s["slug"]) for s in data["songs"]] == [(1, "superman"), (2, "manlio")]
    superman, manlio = data["songs"]
    assert (manlio["shift"], manlio["gig_tuning"], manlio["recording_tuning"]) == (-1, -2, -1)
    assert manlio["shift_from"]
    assert (superman["shift"], superman["recording_tuning"]) == (None, None)  # nobody has said
    assert (manlio["bpm"], manlio["gig_key"], manlio["recording_key"]) == (60.0, "Em", None)
    assert data["missing"] == ["nowhere/99-gone"]


def test_there_is_no_set_without_a_gig_setlist(client, songs):
    (songs.parent / "setlists" / "gig.yaml").unlink()
    assert client.get("/set.json").status_code == 404


def test_the_notes_stay_private(client, songs):
    song = load_song(songs / SUPERMAN)
    song.notes = "ask a@example.com"
    save_song(song, song.dir)
    assert "example.com" not in client.get("/set.json").text
