"""How far the instruments are tuned from standard, in semitones: information for the band."""

import pytest

from rambass.manifest import Song
from rambass.pieces import pieces_for
from rambass.project import ProjectError


def song(**more) -> Song:
    return Song.from_dict({"title": "Manlio", "bars": 78, "key": "Em", **more})


def facts(s: Song):
    return next(p for p in pieces_for(s, {}) if p.key == "facts")


def test_standard_is_the_default_and_is_not_written():
    assert song().tuning == 0
    assert "tuning" not in song().to_dict()


def test_a_tuning_survives_a_round_trip():
    assert Song.from_dict(song(tuning=-2).to_dict()).tuning == -2


@pytest.mark.parametrize("bad", [-13, 13])
def test_an_impossible_tuning_is_refused(bad):
    with pytest.raises(ProjectError):
        song(tuning=bad)


def test_the_facts_say_it_and_ask_to_be_checked_again(tmp_path):
    standard, down = song(), song(tuning=-2)
    standard.directory = down.directory = tmp_path
    assert "1 step down" in facts(down).summary
    assert facts(down).fingerprint != facts(standard).fingerprint


def test_standard_tuning_does_not_undo_approvals_given_before_the_field_existed(tmp_path):
    before, after = song(), song(tuning=0)
    before.directory = after.directory = tmp_path
    assert facts(before).fingerprint == facts(after).fingerprint
