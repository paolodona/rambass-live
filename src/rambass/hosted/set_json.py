"""`GET /set.json`: the set as data, to compare with the practice tool's `/set.json`.

Public on purpose, so that a script (or somebody's Claude) can read it without signing in.
That is why it names the fields it sends, one by one: never notes, people or files. Both sites
send the same shape (`rambass-set/1`); tunings are semitones from E standard, `shift` is what
moves the album recording to the pitch of the gig, and null is "nobody has said".
"""

from __future__ import annotations

from fastapi import APIRouter, Response

from .deps import StoreDep
from .errors import ApiError
from .show import the_show

router = APIRouter()
#: The setlist that is the set. Other lists are proposals and old shows.
SETLIST = "gig"


@router.get("/set.json")
def get_set(response: Response, store: StoreDep) -> dict:
    found = the_show(store, SETLIST)
    if found is None:
        raise ApiError(404, "not_found", "There is no set yet.")
    show, _ = found
    response.headers["Cache-Control"] = "no-store"
    songs = []
    for position, song in enumerate(show.songs, 1):
        pitch = song.recording_pitch()
        songs.append({
            "position": position, "slug": song.slug, "title": song.title, "album": song.album,
            "shift": pitch.shift, "shift_from": pitch.why,
            "gig_tuning": song.tuning, "recording_tuning": song.recording_tuning,
            "gig_key": song.key or None, "recording_key": song.recording_key or None,
            "bpm": song.bpm,
        })
    return {"format": "rambass-set/1", "source": "live", "setlist": show.setlist.name,
            "songs": songs, "missing": show.unknown}
