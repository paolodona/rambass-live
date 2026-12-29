"""How far the recording is moved to sound at the pitch of the gig.

Two ways to know it, and one answer: the keys, when somebody has said both (the key of the song is
the shapes on the neck, so the gig sounds that key moved by the tuning; the recording's is what it
sounds), else the difference of the two tunings. Tutti In Fila is the worked example: Dm shapes a
step down sound Cm, the album (Dm shapes in Eb tuning) sounds C#m, so it goes down a semitone --
the same as tuning -2 against recording_tuning -1."""

from __future__ import annotations

import pytest

from rambass.manifest import Song
from rambass.pitch import parse_key, recording_shift


def song(**more) -> Song:
    return Song.from_dict({"title": "Tutti In Fila", "bars": 90, **more})


@pytest.mark.parametrize(("text", "wanted"), [
    ("C#m", (1, True)), ("Dbm", (1, True)), ("Eb", (3, False)), ("D#", (3, False)),
    ("e minor", (4, True)), ("Bb major", (10, False)), (" F♯m ", (6, True)), ("Cmaj", (0, False)),
    ("Cb", (11, False)),
])
def test_a_key_is_read_with_sharps_or_flats(text, wanted):
    assert parse_key(text) == wanted


@pytest.mark.parametrize("text", ["", "H", "Em/G", "C#mm", "dorian"])
def test_what_is_not_a_key_is_not_read_as_one(text):
    assert parse_key(text) is None


def test_tutti_in_fila_goes_down_a_semitone_by_either_route():
    """Both keys are chord shapes, as the band says them; the tunings say how they sound
    (Paolo, 2026-12-29: "I always refer to what are the shapes on the guitar")."""
    by_keys = recording_shift(key="Dm", tuning=-2, recording_key="Dm", recording_tuning=-1)
    by_tunings = recording_shift(key="Dm", tuning=-2, recording_tuning=-1)
    assert by_keys.shift == by_tunings.shift == -1
    assert by_keys.problem == "" and "C#m" in by_keys.why and "Cm" in by_keys.why


def test_other_shapes_on_the_record_are_counted():
    assert recording_shift(key="Dm", tuning=-2, recording_key="Em", recording_tuning=-1).shift == -3
    assert recording_shift(key="Em", tuning=0, recording_key="Em", recording_tuning=-1).shift == 1


def test_shapes_say_nothing_about_the_sound_without_the_tuning_of_the_record():
    found = recording_shift(key="Dm", tuning=-2, recording_key="Em")
    assert found.shift is None and found.problem == ""


@pytest.mark.parametrize(("recording", "wanted"), [
    ("C", 0), ("Db", -1), ("B", 1), ("G", 5), ("F#", -6), ("Gb", -6), ("F", -5),
])
def test_the_shortest_way_and_a_tritone_goes_down(recording, wanted):
    assert recording_shift(key="C", tuning=0, recording_key=recording,
                           recording_tuning=0).shift == wanted


def test_major_against_minor_is_refused_and_the_tunings_stand_in():
    found = recording_shift(key="Dm", tuning=-2, recording_key="C#", recording_tuning=-1)
    assert found.shift == -1
    assert found.problem == ("The key of the recording (C#) is major and the key of the song "
                             "(Dm) is minor. Say both the same way, or leave the key of the "
                             "recording empty.")
    assert recording_shift(key="Dm", tuning=-2, recording_key="C#").shift is None


def test_a_recording_key_that_is_not_a_key_is_said():
    found = recording_shift(key="Dm", tuning=-2, recording_key="sort of C#")
    assert found.shift is None and "not a key" in found.problem


def test_without_a_key_of_the_song_the_tunings_answer():
    found = recording_shift(key="", tuning=-2, recording_key="C#m", recording_tuning=-1)
    assert found.shift == -1 and found.problem == ""


def test_nothing_said_is_unknown():
    assert recording_shift(key="Dm", tuning=-2).shift is None


def test_the_manifest_keeps_it():
    tutti = song(key="Dm", tuning=-2, recording_key="Em", recording_tuning=-1)
    assert tutti.recording_key == "Em" and tutti.pitch_shift() == -3
    assert Song.from_dict(tutti.to_dict()).recording_key == "Em"
    assert "recording_key" not in song(key="Dm").to_dict()
    assert song(key="Dm", tuning=-2, recording_tuning=-1).pitch_shift() == -1
    assert song(key="Dm").pitch_shift() is None


@pytest.mark.parametrize("recording_key", ["C#", "sort of C#"])
def test_a_key_that_does_not_fit_written_by_hand_still_loads(recording_key):
    """A pitch fact is for listening; it must not stop the drum pipeline from opening the song.
    It is said (`rambass check`, the song page) and the tunings stand in."""
    found = song(key="Dm", tuning=-2, recording_key=recording_key, recording_tuning=-1)
    found.validate()
    assert found.pitch_shift() == -1
    assert not any("key of the recording" in p for p in found.problems())
    assert [p for p in found.advisories() if "key of the recording" in p]


def test_check_says_a_key_that_does_not_fit(project, monkeypatch, capsys):
    from rambass.cli import main
    from rambass.manifest import save_song

    folder = project.songs_dir / "a" / "01-x"
    save_song(Song.from_dict({"slug": "x", "title": "X", "album": "a", "key": "Dm",
                              "tuning": -2, "recording_tuning": -1, "recording_key": "C#"},
                             directory=folder), folder)
    monkeypatch.chdir(project.root)
    # Said, as a warning: never a reason not to load, so not a failed check either.
    assert main(["check", "--no-audio-check"]) == 0
    out = capsys.readouterr().out
    assert "is major and the key of the song (Dm) is minor" in out and "warning" in out


def test_a_key_of_the_song_that_is_not_a_key_says_the_recording_key_does_nothing():
    """Somebody filled in what the record sounds; if the song's own key cannot be read, that does
    nothing, and they are told rather than left to wonder."""
    found = recording_shift(key="Dm (capo 2)", tuning=-2, recording_key="C#m",
                            recording_tuning=-1)
    assert found.shift == -1
    assert "Dm (capo 2)" in found.problem and "C#m" in found.problem
    assert recording_shift(key="", tuning=-2, recording_key="C#m").problem == ""
