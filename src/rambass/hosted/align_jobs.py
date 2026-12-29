"""The beats of the recording, and everything lined up with the click, on the server
(docs/hosted.md, "Jobs").

Two light jobs, both started by the site itself:

* `align_fit` finds the beats (`practice/align.yaml`) with `rambass.beats`, which is numpy. It used
  to be the PC's job, because only librosa could find a beat; that map put the intro of Tutti In
  Fila about 100 ms early and the rest of the song 35-55 ms ahead of the new part. There is one
  fitter now, and the site runs it whenever a stem is split again and the map was not moved by
  hand -- and when it is asked to, `replace` included, which is how a map moved by ear is measured
  over on purpose.
* `align_warp` stretches the band without its drums *and* the original drums onto the grid with
  that map (`align.warp_song`), one after the other, and measures how close the stretched drums
  land to the new part (`practice/align-check.yaml`). It used to be made only by `rambass align
  --warp` on Paolo's PC, and nothing on the site noticed when it fell behind: Paolo, "How would my
  bandmates that don't run it locally do this?"

Both start when what they rest on changes, and at start-up for any song left behind -- which is
how new code reaches the maps and the warps. The fit comes first: it is queued before the warp,
the jobs run in order, and the map it writes is one more change the warp acts on.
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING

from .. import provenance
from ..align import (
    edited_by_hand,
    load_align,
    plan_problem,
    save_align,
    warp_original,
    warp_song,
)
from ..beats import NO_BAR_ONE, check_due, fit_song, load_check, measure_line_up, save_check
from ..manifest import DRUM_VARIANT_ORDER, MANIFEST_NAME, Song
from ..pieces import inside
from ..project import ProjectError
from ..review import ALIGNED_BED, warp_state
from ..transcribe import HEARD_PATH
from .errors import ApiError

if TYPE_CHECKING:
    from .db.models import FileVersion
    from .jobs import JobRun, Jobs

log = logging.getLogger("live.align")

KIND, FIT = "align_warp", "align_fit"
MAP, BED, DRUMS = "practice/align.yaml", "stems/no_drums.wav", "stems/drums.wav"
WARPED_DRUMS, CHECK = "practice/drums-aligned.wav", "practice/align-check.yaml"
WHOLE = "practice/original-aligned.wav"
#: The drum parts `beats.part_hits` picks the most finished of, for the gauge.
PARTS = tuple(f"midi/drums-{variant}.mid" for variant in DRUM_VARIANT_ORDER)
NO_BASE = "This song has no backing track yet, so there is nothing that is on the click."
NO_RECORDING = "There is no recording of this song here yet."
NOT_ON_CLICK = "The recording has not been lined up with the click yet."
#: What the warps rest on: a change to one of these is when they may have fallen behind.
WATCHED = frozenset({MANIFEST_NAME, MAP, BED, DRUMS, *PARTS})
#: What the map rests on -- the map too, because bar 1 alone, written by the drum transcription
#: after the stems, is what lets the fit start.
FIT_WATCHED = frozenset({MANIFEST_NAME, MAP, BED, DRUMS})
#: `provenance`'s own lists for the steps, so a running job starts over on the same changes.
FIELDS = provenance.step_for(ALIGNED_BED).fields
FIT_FIELDS = provenance.step_for(MAP).fields
SITE = "The site"

LINED_UP = "The band and the original drums are lined up with the click."
BAND_LINED_UP = "The band is lined up with the click."
NO_BEATS = ("The site has not found the beats of the recording yet, so the band cannot be lined "
            "up with the click. It finds them by itself once the drums are split off.")
NO_BED = ("The band without its drums is not here yet. Split off the drums, and the site lines "
          "the band up by itself after.")
BEHIND = ("The band was lined up for an older version of this song, so it would drift against "
          "the new drums. It is being lined up again.")
MAKING = "The band is being lined up with the click."
DRUMS_MAKING = "The original drums are being lined up with the click."
DRUMS_BEHIND = ("The original drums were lined up for an older version of this song. They are "
                "being lined up again.")
UNUSABLE = ("Somewhere in the song the beats found in the recording are too far apart to line "
            "the band up. Find the beats again.")
EDITED = ("The beat map was changed by hand after it was measured, so it was left as it is. "
          "Find the beats again and replace it to measure over it.")
#: Said when the drums were written out from this very stem and bar 1 still could not be measured:
#: writing them out again gives the same answer, so the page names who can say it instead.
BAR_ONE_UNHEARD = ("The drums were written out, but where bar 1 is in the recording could not be "
                   "measured from them, so the band cannot be lined up with the click. Paolo has "
                   "to find bar 1 by ear on his computer; the site finds the beats after that.")
RAW = "midi/drums-raw.mid"
NO_FIT = ("The beats found in the recording do not fit the song's tempo, so the map was not "
          "changed. Check the tempo and where bar 1 is.")


def _own(song: Song) -> str:
    if song.drums_origin in ("a-cappella", "backing-track"):
        return "This song's drums are finished already, so there is no band to line up."
    return ""


def needs(song: Song) -> str:
    """What has to happen before the band can be lined up, as a sentence, or ""."""
    if why := _own(song):
        return why
    if load_align(song.path(MAP)).mode == "none":
        return NO_BEATS
    if not song.stem_path("no_drums"):
        return NO_BED
    return ""


def fit_needs(song: Song) -> str:
    """What has to happen before the beats can be found, as a sentence, or ""."""
    if why := _own(song):
        return why
    if not song.stem_path("drums"):
        return "Split the recording into instruments first."
    return ""


# ── finding the beats ────────────────────────────────────────────────────
def fit(run: JobRun) -> str:
    """`practice/align.yaml`, exactly as `rambass align <song> --fit` makes it. Bar 1 is kept."""
    from .jobs import JobFailed

    song = run.work(MAP, DRUMS, BED)
    if song.align_anchor() is None:
        # Never guessed here: a guessed bar 1 put Tutti In Fila's 6.73 bars late and the map
        # still looked healthy, while the transcription and the lyrics read it as measured.
        raise JobFailed(NO_BAR_ONE)
    if not run.params.get("replace") and edited_by_hand(song):
        raise JobFailed(EDITED)
    run.progress(0.1, "Listening to the drums and the band.")
    try:
        found = fit_song(song)
    except ProjectError as exc:
        raise JobFailed(str(exc)) from exc
    timeline = song.timeline()
    bars = song.bars or found.amap.bars or song.total_bars()
    if len(found.amap.anchors) < 2:
        raise JobFailed(NO_FIT)
    if problem := plan_problem(found.amap, timeline, bars=bars):
        log.warning("%s: %s", run.ref, problem)
        raise JobFailed(NO_FIT)
    save_align(song.path(MAP), found.amap)
    provenance.stamp(song, song.path(MAP), step="align fit",
                     inputs=[song.stem_path("drums"), song.stem_path("no_drums")])
    run.save(song, MAP)
    log.info("%s: %d beats, %d from the band, %d rejected, holdout %s ms", run.ref,
             len(found.beats), found.from_band, len(found.rejected), found.amap.residual_max_ms)
    return f"Found {len(found.amap.anchors)} beats in the recording."


def fit_due(song: Song) -> bool:
    """Should the site find the beats again by itself? Never over a map moved by hand, and
    never without a bar 1 to keep: that is a measurement, and the site does not guess it."""
    if fit_needs(song) or song.align_anchor() is None:
        return False
    entry = provenance.verdict(song, MAP)
    if entry is None or entry.state in ("ok", "edited"):
        return False
    if entry.state == "unknown":
        # Not stamped: bar 1 alone is what the drum transcription writes, and is a measurement
        # the fit keeps. A whole map nobody stamped may be somebody's work.
        return load_align(song.path(MAP)).mode in ("none", "offset")
    return True  # missing, or stale: a stem split again, the tempo, the code


def keep_fit_current(jobs: Jobs, ref: str, author: str) -> bool:
    """Find the beats if the map is missing or behind and was not moved by hand. Never raises."""
    try:
        song = jobs.store.song(*ref.split("/"))
        if not fit_due(song):
            return False
        jobs.enqueue(ref, FIT, {}, author or SITE)
        return True
    except (ApiError, ProjectError, OSError, ValueError):
        log.exception("%s: the beats were not found again", ref)
        return False


# ── lining up ────────────────────────────────────────────────────────────
def whole_due(song: Song) -> bool:
    """Is the whole recording on the click still to be made? Only asked of current warps."""
    return bool(song.source_path()) and not song.path(*WHOLE.split("/")).is_file()


def _source(song: Song) -> tuple[str, ...]:
    there = song.source_path()
    return (there.relative_to(song.directory).as_posix(),) if there else ()


def make_whole(run: JobRun) -> None:
    """Warps made before the site made this one: add it, and leave them as they are."""
    song = run.work(MAP, *_source(run.song))
    run.progress(0.2, "Lining up the recording.")
    warp_original(song)
    run.save(song, WHOLE)


def make(run: JobRun) -> str:
    """Both warps and the check, exactly as `rambass align <song> --warp` makes them."""
    from .jobs import JobFailed

    if warp_state(run.song).state == "current":
        if whole_due(run.song):
            make_whole(run)
        return measure(run)
    # The part the gauge measures against comes too: `work` copies only what it is told, and
    # without it the check is quietly skipped (deployed 2026-12-24 with no gauge on either song).
    song = run.work(MAP, BED, DRUMS, *PARTS, *_source(run.song))
    said = {"no_drums": "Lining up the band.", "drums": "Lining up the original drums.",
            "original": "Lining up the recording.",
            "check": "Checking the original drums against the new part."}

    def progress(fraction: float, what: str) -> None:
        run.progress(fraction, said.get(what, ""))

    try:
        made = warp_song(song, progress=progress)
    except ProjectError as exc:
        # warp_bed's own refusals are sentences for the band; warp_plan's name a file and a
        # factor, which is for whoever reads the log.
        if "practice/" not in str(exc):
            raise JobFailed(str(exc)) from exc
        log.warning("%s: %s", run.ref, exc)
        raise JobFailed(UNUSABLE) from exc
    paths = [r.path.relative_to(song.directory).as_posix() for r in made.results]
    if made.line_up is not None:
        paths.append(CHECK)
    run.save(song, *paths)
    return LINED_UP if WARPED_DRUMS in paths else BAND_LINED_UP


def measure(run: JobRun) -> str:
    """Only the gauge: the warps are current and the part is newer than what was measured."""
    from ..audio import load_mono

    song = run.work(WARPED_DRUMS, *PARTS)
    warped = song.path(*WARPED_DRUMS.split("/"))
    run.progress(0.5, "Checking the original drums against the new part.")
    measured = measure_line_up(song, warped, load=load_mono)
    if measured is None:
        return LINED_UP
    save_check(song, measured[0], measured[1], warped)
    run.save(song, CHECK)
    return LINED_UP


def lined_up(song: Song) -> str:
    """The gauge as a sentence for the drums page, or "" when there is none for this warp."""
    check = load_check(song)
    if not check or not check.get("matched"):
        return ""
    median = round(float(check.get("median_ms", 0)))
    p90 = round(float(check.get("p90_ms", 0)))
    signed = round(float(check.get("signed_median_ms", 0)))
    matched, hits = int(check.get("matched", 0)), int(check.get("hits", 0))
    out = (f"The original drums, lined up with the click, land within {median} ms of the new "
           f"part's kick and snare for half of the hits, and within {p90} ms for nine in ten. "
           f"That is over the {matched} hits with a drum of the original near them")
    missed = hits - matched
    out += (f"; the new part has {hits}, so {missed} were not measured." if missed > 0
            else ", which is all of them.")
    if abs(signed) >= 15:
        way = "after" if signed > 0 else "before"
        out += f" Most of them come {abs(signed)} ms {way} the new part."
    return out


def written_out_from_this_stem(song: Song) -> bool:
    """Was the first take written out from the drum stem that is here now?

    The transcription measures bar 1 and writes it down when the part holds it up. When it ran on
    this very stem and there is still no bar 1, it could not: running it again would replace the
    take with the same one and leave the same question (review of 0d4b6b3)."""
    stem = song.stem_path("drums")
    stamps = provenance.read_stamps(song)
    if not stem or not song.path(RAW).is_file():
        return False
    name = stem.relative_to(song.directory).as_posix()
    # The take's own stamp, or -- placed again on the site by the beat map (place_jobs) -- the
    # stamp of what was heard, which the take now rests on.
    for made in (stamps.get(RAW, {}).get("inputs"), stamps.get(HEARD_PATH, {}).get("inputs")):
        if isinstance(made, dict) and name in made and provenance.same_file(stem, made[name]):
            return True
    return False


def band(song: Song) -> dict:
    """What the drums page says about the band under the new part, and which job puts it right.

    `{state, kind, params, why, lined_up}`: state is `warp_state`'s; kind is the job that comes
    next (None when there is nothing to do); why is the sentence for the page when the band
    cannot play; lined_up is the gauge of the stretched original drums, or ""."""
    state = warp_state(song)
    out = {"state": state.state, "kind": None, "params": {}, "why": "",
           "lined_up": lined_up(song) if state.state == "current" else ""}
    if state.state in ("current", "n/a"):
        return out
    if load_align(song.path(MAP)).mode == "none":
        if fit_needs(song):
            out.update(kind="stems", params={"only_drums": True}, why=NO_BED)
        elif song.align_anchor() is None and written_out_from_this_stem(song):
            out.update(why=BAR_ONE_UNHEARD)
        elif song.align_anchor() is None:
            out.update(kind="drums_transcribe", why=NO_BAR_ONE)
        else:
            out.update(kind=FIT, why=NO_BEATS)
    elif not song.stem_path("no_drums"):
        out.update(kind="stems", params={"only_drums": True}, why=NO_BED)
    elif warp_state(song, ALIGNED_BED).state == "current":
        # Only the original drums are left: the band plays fine, so say so about the drums.
        out.update(kind=KIND, why=DRUMS_BEHIND if state.state == "behind" else DRUMS_MAKING)
    else:
        out.update(kind=KIND, why=BEHIND if state.state == "behind" else MAKING)
    return out


def on_click(song: Song) -> dict:
    """The one sound a page that judges against the grid may play, or why there is none.

    `{path, why, kind, params}`. A finished base is on the grid by construction; every other song
    plays the current stretched recording. **Nothing stands in for either** (Paolo, 2026-12-29,
    "no fallback anywhere"): the Sections tab played the original under a click and said nothing.
    """
    none = {"path": None, "why": "", "kind": None, "params": {}}
    if song.drums_origin in ("backing-track", "a-cappella"):
        base = inside(song, song.backing_track_path())
        if base is None:
            return {**none, "why": NO_BASE}
        return {**none, "path": base.relative_to(song.directory).as_posix()}
    if not song.source_path():
        return {**none, "why": NO_RECORDING}
    found = band(song)
    if found["state"] != "current":
        return {**none, "why": found["why"] or NOT_ON_CLICK, "kind": found["kind"],
                "params": found["params"]}
    if whole_due(song):
        return {**none, "why": NOT_ON_CLICK, "kind": KIND}
    return {**none, "path": WHOLE}


def keep_current(jobs: Jobs, ref: str, author: str) -> bool:
    """Start the warp if this song's is behind or missing and can be made. Never raises."""
    try:
        song = jobs.store.song(*ref.split("/"))
        state = warp_state(song).state
        if state == "current":
            if not (check_due(song) or whole_due(song)):
                return False
        elif state not in ("behind", "missing") or needs(song):
            return False
        jobs.enqueue(ref, KIND, {}, author or SITE)
        return True
    except (ApiError, ProjectError, OSError, ValueError):
        log.exception("%s: the band was not lined up again", ref)
        return False


def on_change(jobs: Jobs, row: FileVersion) -> None:
    """Store listener: a stem, the map or `song.yaml` changed. The fit is queued first."""
    if row.removed or row.path not in WATCHED or row.ref not in jobs.store.refs():
        return
    if row.path in FIT_WATCHED:
        keep_fit_current(jobs, row.ref, row.author)
    keep_current(jobs, row.ref, row.author)


def at_start(jobs: Jobs) -> None:
    """Every song whose map or warps fell behind while the site was away, or under new code."""
    for ref in jobs.store.refs():
        with contextlib.suppress(Exception):
            keep_fit_current(jobs, ref, SITE)
            keep_current(jobs, ref, SITE)


__all__ = ["FIT", "KIND", "at_start", "band", "fit", "fit_needs", "keep_current",
           "keep_fit_current", "lined_up", "make", "needs", "on_change"]
