"""`gx100.not_needed`: a person said this song needs no pedal change."""

from __future__ import annotations

from rambass.manifest import PatchChange, Song, load_song, save_song
from rambass.pieces import pieces_for


def make(tmp_path, **fields) -> Song:
    directory = tmp_path / "songs" / "album" / "01-prova"
    save_song(Song("prova", "Prova", directory=directory, bpm=100, bars=8, **fields), directory)
    return load_song(directory)


def pedal(song, approvals=None):
    return next(p for p in pieces_for(song, approvals) if p.key == "pedal")


def test_it_survives_a_round_trip_and_is_silent_when_not_said(tmp_path):
    plain = make(tmp_path)
    assert plain.gx100_not_needed is False
    assert "not_needed" not in plain.to_dict()["gx100"]
    said = make(tmp_path, gx100_not_needed=True)
    assert said.gx100_not_needed is True
    assert said.to_dict()["gx100"]["not_needed"] is True


def test_the_pedal_piece_is_then_complete_and_can_be_approved(tmp_path):
    song = make(tmp_path, gx100_not_needed=True)
    piece = pedal(song)
    assert (piece.state, piece.summary) == ("needs_listen", "This song needs no pedal changes.")
    assert pedal(song, {"pedal": piece.fingerprint}).state == "approved"


def test_saying_so_changes_only_the_songs_that_say_it(tmp_path):
    """Approvals given before the field existed have to go on counting."""
    before = pedal(make(tmp_path)).fingerprint
    assert pedal(make(tmp_path, gx100_not_needed=False)).fingerprint == before
    assert pedal(make(tmp_path, gx100_not_needed=True)).fingerprint != before


def test_listed_changes_win_over_not_needed(tmp_path):
    song = make(tmp_path, gx100_not_needed=True, patch_changes=[PatchChange(1, "U01-1")])
    assert pedal(song).state == "in_progress"


def test_a_file_left_from_before_is_mentioned(tmp_path):
    song = make(tmp_path, gx100_not_needed=True)
    song.path("midi", "gx100.mid").write_bytes(b"MThd")
    piece = pedal(song)
    assert piece.state == "needs_listen" and "still" in piece.warnings[0]
