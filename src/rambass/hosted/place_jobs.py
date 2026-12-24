"""The written-out drums, put on the click by the beats of the recording, on the server
(docs/hosted.md, "Jobs").

`rambass drums transcribe` on Paolo's PC listens (librosa) and then places what it heard on the
grid, and it keeps what it heard, in seconds of the recording, as `midi/drums-detected.yaml`.
For a song that declares `drums.placement: map` it places through `practice/align.yaml`, the map
the warp stretches the original by, so the new part and the stretched original cannot disagree
about where the beats are. Placing that again is numpy and a fraction of a second, so for those
songs the site does it whenever the map, what was heard or the tempo changes (`drums_place`):
the map is fitted on the site, by itself, whenever a stem is split again, and a part placed by
an older map would sit off the warp by exactly the difference between the two. Declaring it on
a song whose take was placed the transcription's own way places it by the map straight away.

Opt-in because on Manlio, the one song with a reviewed part, the map's placement scored worse
than the transcription's own (docs/transcription-lessons.md) against an answer key made from
the old placement; a usable map alone changes nobody's drums.

Never over a take changed by hand or one nothing says how it was made, and new code alone is
no reason (the same rule as `drum_jobs._outdated`): a deploy must not change parts nobody touched.
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING

from .. import provenance
from ..align import load_align
from ..drummap import load_drum_map
from ..manifest import MANIFEST_NAME, Song
from ..placement import grid_clock
from ..project import Project, ProjectError
from ..transcribe import (
    HEARD_PATH,
    NO_CLOCK,
    NO_HEARD,
    load_heard,
    place_song,
)
from .errors import ApiError

if TYPE_CHECKING:
    from .db.models import FileVersion
    from .jobs import JobRun, Jobs

log = logging.getLogger("live.place")

KIND = "drums_place"
MAP, RAW = "practice/align.yaml", "midi/drums-raw.mid"
#: What the placement rests on.
WATCHED = frozenset({MANIFEST_NAME, MAP, HEARD_PATH})
#: `provenance`'s own list for the take, so a running job starts over on the same changes.
FIELDS = provenance.step_for(RAW).fields
SITE = "The site"
#: The CLI's `transcribe.NOT_BY_MAP` names the song.yaml key; on the site it is chosen in Song
#: facts, so a bandmate gets the fact and where to change it, without the key.
NOT_BY_MAP = ("This song's drums are put on the click by the transcription's own reading of the "
              "beat. Placing them by the beats found in the recording has not been chosen for "
              "this song, so there is nothing to place. It is chosen in Song facts.")
BY_HAND = ("The written-out drums were changed by hand, so they were left where they are. Put "
           "the changes in the drum part instead, then write the drums out again.")


def needs(song: Song) -> str:
    """What has to happen before the drums can be placed by the beats, as a sentence, or ""."""
    if song.drums_origin in ("a-cappella", "backing-track"):
        return "This song's drums are finished already, so there is nothing to place."
    if song.drum_placement != "map":
        return NOT_BY_MAP
    if load_heard(song.path(HEARD_PATH)) is None:
        return NO_HEARD
    if grid_clock(load_align(song.path(MAP)), song.timeline(),
                  bars=song.bars or song.total_bars()) is None:
        return NO_CLOCK
    return ""


def _by_hand(song: Song, stamp: dict | None) -> bool:
    return not stamp or bool(stamp.get("self")) and not provenance.same_file(
        song.path(RAW), stamp["self"])


def due(song: Song) -> bool:
    """Should the site place the drums again by itself? When the take was not placed through this
    map, from this hearing, at these settings -- and nobody changed it by hand."""
    if needs(song):
        return False
    if not song.path(RAW).is_file():
        return True
    stamp = provenance.read_stamps(song).get(RAW)
    if _by_hand(song, stamp):
        return False
    inputs = stamp.get("inputs") or {}
    if any(name not in inputs or not provenance.same_file(song.path(name), inputs[name])
           for name in (MAP, HEARD_PATH)):
        return True
    was = stamp.get("manifest")
    return isinstance(was, dict) and bool(
        provenance.fields_moved(was, provenance.manifest_hashes(song, FIELDS)))


def place(run: JobRun) -> str:
    """`midi/drums-raw.mid`, exactly as `rambass drums place <song>` makes it."""
    from .jobs import JobFailed

    song = run.work(HEARD_PATH, MAP, RAW)
    if song.path(RAW).is_file() and _by_hand(song, provenance.read_stamps(song).get(RAW)) \
            and not run.params.get("replace"):
        raise JobFailed(BY_HAND)
    try:
        _target, report = place_song(song, load_drum_map(song.drum_map,
                                                         Project(song.dir.parents[2])))
    except ProjectError as exc:
        raise JobFailed(str(exc)) from exc
    run.save(song, RAW)
    count = sum(report.per_instrument.values())
    log.info("%s: %d hits placed by %d beats", run.ref, count, report.placed_by_map)
    return f"The drums are on the click by the beats of the recording: {count} hits."


def keep_current(jobs: Jobs, ref: str, author: str) -> bool:
    """Place the drums again if they are behind the map. Never raises."""
    try:
        song = jobs.store.song(*ref.split("/"))
        if not due(song):
            return False
        jobs.enqueue(ref, KIND, {}, author or SITE)
        return True
    except (ApiError, ProjectError, OSError, ValueError):
        log.exception("%s: the drums were not placed again", ref)
        return False


def on_change(jobs: Jobs, row: FileVersion) -> None:
    """Store listener: the map, what was heard or `song.yaml` changed."""
    if row.removed or row.path not in WATCHED or row.ref not in jobs.store.refs():
        return
    keep_current(jobs, row.ref, row.author)


def at_start(jobs: Jobs) -> None:
    """Every song whose drums fell behind the map while the site was away."""
    for ref in jobs.store.refs():
        with contextlib.suppress(Exception):
            keep_current(jobs, ref, SITE)


__all__ = ["KIND", "at_start", "due", "keep_current", "needs", "on_change", "place"]
