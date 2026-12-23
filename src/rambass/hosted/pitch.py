"""Which files the pitch switch moves, and by how much. The one place the site decides it.

Only the recording and what was taken from it: the backing track is made at the pitch of the
gig, and drums have none -- the drum stem, its parts, the drum stem stretched onto the grid, the
studio kit's take and the kit's own samples are never shifted. Everything that plays asks here:
the song page's outputs and the drum page's clips. The browser only says "gig" or "original".
"""

from __future__ import annotations

from ..manifest import Song
from ..songfiles import AUDIO, suffix


def recorded(path: str) -> bool:
    """Is this file the recording, or taken from it?"""
    head = path.partition("/")[0]
    drums = path.startswith(("stems/drums.", "stems/parts/", "practice/drums-"))
    taken = not drums and (head in ("source", "practice", "stems")
                           or path == "qa/in-context.wav")
    return taken and suffix(path) in AUDIO


def song_pitch(song: Song) -> dict:
    """``{"shift": semitones}`` to hear the recording at the pitch of the gig,
    ``{"pitch_unknown": True}`` when the gig is tuned and nobody has said what the recording is,
    or nothing when there is nothing to move."""
    shift = song.pitch_shift()
    if shift is None:
        return {"pitch_unknown": True} if song.tuning else {}
    return {"shift": shift} if shift else {}


def pitch_of(song: Song, path: str) -> dict:
    """`song_pitch` for one file: nothing for a file the switch does not move."""
    return song_pitch(song) if recorded(path) else {}


def clip_shift(song: Song, path: str, asked: int) -> int:
    """The semitones a clip of `path` is cut at when the browser asked for `asked`: the gig pitch
    moves the recording only. Asked for something else than this song's shift (an old page), it
    is the gig pitch that is meant."""
    if not asked or not recorded(path):
        return 0
    return song_pitch(song).get("shift", 0)
