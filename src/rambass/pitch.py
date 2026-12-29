"""How far the album recording is moved to sound at the pitch of the gig. Pure: no audio here.

Keys are **chord shapes**, as the band says them, never what is heard: `key` is what is played at
the gig and `recording_key` what was played on the record, when that differs. The tunings, both
counted from standard, say how shapes sound. So with one key or none it is `tuning -
recording_tuning`, and with both the shapes are counted in too.

The answer is the shortest way between the two, -6..+5 semitones; a tritone goes down, which
is the gentler way for a voice. A major key against a minor one is not a transposition at all, so
it is refused with a sentence and the tunings stand in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
_LETTERS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_ACCIDENTALS = {"": 0, "#": 1, "♯": 1, "b": -1, "♭": -1}
_KEY = re.compile(r"^\s*([A-Ga-g])([#♯b♭]?)\s*(m|min|minor|maj|major)?\s*$")


def parse_key(text: str) -> tuple[int, bool] | None:
    """`(pitch class 0-11, minor)` of a key such as ``C#m``, ``Eb`` or ``e minor``, or None
    when the text is not one. Sharps and flats are the same note: ``Eb`` == ``D#``."""
    found = _KEY.match(text or "")
    if not found:
        return None
    letter, accidental, mode = found.groups()
    return ((_LETTERS[letter.upper()] + _ACCIDENTALS[accidental]) % 12,
            mode in ("m", "min", "minor"))


def key_name(pitch: int, minor: bool) -> str:
    return NAMES[pitch % 12] + ("m" if minor else "")


@dataclass(frozen=True)
class PitchShift:
    #: Semitones to move the recording by, or None when nobody has said enough to know.
    shift: int | None
    #: How it was worked out, in a sentence, or "".
    why: str = ""
    #: What is wrong with what was said, in a sentence, or "".
    problem: str = ""


def recording_shift(*, key: str = "", tuning: int = 0, recording_key: str = "",
                    recording_tuning: int | None = None) -> PitchShift:
    by_tunings = (None if recording_tuning is None
                  else max(-12, min(12, tuning - recording_tuning)))
    fallback = PitchShift(by_tunings, "" if by_tunings is None else
                          "From the tuning of the gig and the tuning of the recording.")
    if not (recording_key or "").strip():
        return fallback
    shapes = parse_key(recording_key)
    if shapes is None:
        return PitchShift(by_tunings, fallback.why,
                          f"The key of the recording ({recording_key.strip()}) is not a key. "
                          "Write it like C#m or Eb.")
    played = parse_key(key)
    if played is None:
        if not (key or "").strip():
            return fallback  # half said: nothing is wrong yet, the key of the song is to come
        return PitchShift(by_tunings, fallback.why,
                          f"The key of the song ({key.strip()}) is not a key, so the key of the "
                          f"recording ({recording_key.strip()}) does nothing. Write it like Dm "
                          "or F#.")
    if shapes[1] != played[1]:
        modes = ("minor" if shapes[1] else "major", "minor" if played[1] else "major")
        return PitchShift(by_tunings, fallback.why,
                          f"The key of the recording ({recording_key.strip()}) is {modes[0]} and "
                          f"the key of the song ({key.strip()}) is {modes[1]}. Say both the same "
                          "way, or leave the key of the recording empty.")
    if recording_tuning is None:
        return fallback  # shapes alone do not say how the record sounds
    gig, heard = (played[0] + tuning) % 12, (shapes[0] + recording_tuning) % 12
    shift = (gig - heard) % 12
    if shift >= 6:
        shift -= 12
    return PitchShift(shift,
                      f"The recording sounds {key_name(heard, shapes[1])} and the gig sounds "
                      f"{key_name(gig, played[1])}.")
