"""The band under the new drums, lined up with the click on the server (docs/hosted.md, "Jobs").

`practice/no_drums-aligned.wav` is the recording's band without its drums, stretched onto the
fixed grid, so new drums can be judged against it. It used to be made only by `rambass align
--warp` on Paolo's PC, and nothing on the site noticed when it fell behind: Tutti In Fila's was
made at 12:41 on 2026-12-22, the stems were split again at 12:46, and the band drifted under the
new drums until somebody asked why. Paolo: "How would my bandmates that don't run it locally do
this?"

So the warp is a light job here (`warp_bed` is numpy and ffmpeg, both in the image), and the site
starts it by itself: when the map, the drumless band or the song's tempo or length changes, and
at start-up for any song left behind -- which is how new code reaches the warps. Finding the
beats in the first place needs librosa, which stays off the server: that is the PC's
`align_fit` job (`worker.py`), and the map it sends back is one more change this one acts on.
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING

from .. import provenance
from ..align import load_align, warp_bed
from ..manifest import MANIFEST_NAME, Song
from ..project import ProjectError
from ..review import ALIGNED_BED, warp_state
from .errors import ApiError

if TYPE_CHECKING:
    from .db.models import FileVersion
    from .jobs import JobRun, Jobs

log = logging.getLogger("live.align")

KIND = "align_warp"
MAP, BED = "practice/align.yaml", "stems/no_drums.wav"
#: What the warp rests on: a change to one of these is when it may have fallen behind.
WATCHED = frozenset({MANIFEST_NAME, MAP, BED})
#: `provenance`'s own list for the step, so a running job starts over on the same changes.
FIELDS = provenance.step_for(ALIGNED_BED).fields
SITE = "The site"

LINED_UP = "The band is lined up with the click."
NO_BEATS = ("Nobody has found the beats of the recording yet, so the band cannot be lined up "
            "with the click. Paolo's computer finds them, and then the site lines the band up by "
            "itself.")
NO_BED = ("The band without its drums is not here yet. Split off the drums, and the site lines "
          "the band up by itself after.")
BEHIND = ("The band was lined up for an older version of this song, so it would drift against "
          "the new drums. It is being lined up again.")
MAKING = "The band is being lined up with the click."
UNUSABLE = ("Somewhere in the song the beats found in the recording are too far apart to line "
            "the band up. Find the beats again.")


def needs(song: Song) -> str:
    """What has to happen before the band can be lined up, as a sentence, or ""."""
    if song.drums_origin in ("a-cappella", "backing-track"):
        return "This song's drums are finished already, so there is no band to line up."
    if load_align(song.path(MAP)).mode == "none":
        return NO_BEATS
    if not song.stem_path("no_drums"):
        return NO_BED
    return ""


def make(run: JobRun) -> str:
    """`practice/no_drums-aligned.wav`, exactly as `rambass align <song> --warp` makes it."""
    song = run.work(MAP, BED)
    try:
        made = warp_bed(song)
    except ProjectError as exc:
        from .jobs import JobFailed

        # warp_bed's own refusals are sentences for the band; warp_plan's name a file and a
        # factor, which is for whoever reads the log.
        if "practice/" not in str(exc):
            raise JobFailed(str(exc)) from exc
        log.warning("%s: %s", run.ref, exc)
        raise JobFailed(UNUSABLE) from exc
    provenance.stamp(song, made.path, step="align warp",
                     inputs=[song.path(MAP), song.stem_path("no_drums")])
    run.save(song, ALIGNED_BED)
    return LINED_UP


def band(song: Song) -> dict:
    """What the drums page says about the band under the new part, and which job puts it right.

    `{state, kind, params, why}`: state is `warp_state`'s; kind is the job that comes next (None
    when there is nothing to do); why is the sentence for the page when the band cannot play."""
    state = warp_state(song)
    out = {"state": state.state, "kind": None, "params": {}, "why": ""}
    if state.state in ("current", "n/a"):
        return out
    if load_align(song.path(MAP)).mode == "none":
        out.update(kind="align_fit", why=NO_BEATS)
    elif not song.stem_path("no_drums"):
        out.update(kind="stems", params={"only_drums": True}, why=NO_BED)
    else:
        out.update(kind=KIND, why=BEHIND if state.state == "behind" else MAKING)
    return out


def keep_current(jobs: Jobs, ref: str, author: str) -> bool:
    """Start the warp if this song's is behind or missing and can be made. Never raises."""
    try:
        song = jobs.store.song(*ref.split("/"))
        if warp_state(song).state not in ("behind", "missing") or needs(song):
            return False
        jobs.enqueue(ref, KIND, {}, author or SITE)
        return True
    except (ApiError, ProjectError, OSError, ValueError):
        log.exception("%s: the band was not lined up again", ref)
        return False


def on_change(jobs: Jobs, row: FileVersion) -> None:
    """Store listener: the map, the drumless band or `song.yaml` changed."""
    if row.removed or row.path not in WATCHED or row.ref not in jobs.store.refs():
        return
    keep_current(jobs, row.ref, row.author)


def at_start(jobs: Jobs) -> None:
    """Every song whose band fell behind while the site was away, or under code that changed."""
    for ref in jobs.store.refs():
        with contextlib.suppress(Exception):
            keep_current(jobs, ref, SITE)


__all__ = ["KIND", "at_start", "band", "keep_current", "make", "needs", "on_change"]
