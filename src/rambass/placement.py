"""Placing the transcribed hits on the grid through the beat map (``drums.placement: map``).

Two things, both numpy and both pure: :func:`grid_clock`, the exact inverse of the warp's own
clock (recording seconds -> grid seconds), and :func:`attacks`, which moves a detection of the
drum transcription to the attack the map's beat finder would hear. They live here rather than
in ``align.py`` and ``beats.py`` on purpose: those two modules are in the code fingerprint of
the site's ``align fit`` and ``align warp`` steps, so code added to them for the transcription
would mark every map and every warp behind on the next deploy and refit and re-warp every song
(minutes of WSOLA each, on the one light-job thread) for output that had not changed (review of
d88bff0).
"""

from __future__ import annotations

import numpy as np

from .align import DEFAULT_LAM, AlignMap, warp_plan
from .beats import Envelope, _peak_at, _sharpen
from .project import ProjectError
from .timeline import Timeline

#: The fewest anchors per bar, on average, for a map to place the transcribed hits. A per-beat
#: map has four (Manlio: 303 over 78 bars); bar 1 alone, or a few hand-placed bar lines, is an
#: offset with a slope and cannot follow a take that drifts -88..+258 ms, where the old
#: placement's own wander measurement can.
CLOCK_ANCHORS_PER_BAR = 1.0


def _plan_edges(plan) -> tuple[np.ndarray, np.ndarray, float, float]:
    """The plan's knots as ``(target, source)`` arrays, plus the first and last rate.

    The same knots ``align._source_clock`` interpolates through, so this clock and the warp's
    are one piecewise-linear map read in the two directions.
    """
    points: list[tuple[float, float]] = []
    for segment in plan:
        points.append((segment.target_start, segment.source_start))
        points.append((segment.target_end, segment.source_end))
    points.sort()
    edges_target, edges_source = [points[0][0]], [points[0][1]]
    for target, source in points[1:]:
        if target > edges_target[-1]:
            edges_target.append(target)
            edges_source.append(source)
    return (np.asarray(edges_target, dtype=float), np.asarray(edges_source, dtype=float),
            plan[0].rate, plan[-1].rate)


def grid_clock(amap: AlignMap, timeline: Timeline, *, bars: int, lam: float = DEFAULT_LAM):
    """``recording seconds -> grid seconds``: the exact inverse of the warp's clock, or None.

    With ``drums.placement: map`` the transcription places every hit it heard with this, so a
    hit exactly on a beat of the recording lands exactly where the warp puts that beat, and the
    new part and the stretched original cannot disagree about where the grid is. Placed the
    transcription's own way (the default) they sat a steady ~40 ms from this map on Tutti In
    Fila. Same plan as the render, so the same smoothing (*lam*): the knots are the smoothed
    anchors, not the measured ones.

    None when the map cannot do it: not piecewise, fewer than :data:`CLOCK_ANCHORS_PER_BAR`
    anchors a bar, or a plan the warp would refuse. Takes one moment or an array of them.
    """
    if amap.mode != "piecewise" or len(amap.anchors) < max(2, CLOCK_ANCHORS_PER_BAR * bars):
        return None
    try:
        plan = warp_plan(amap, timeline, bars=bars, lam=lam)
    except ProjectError:
        return None
    if not plan:
        return None
    xs, ys, first, last = _plan_edges(plan)
    if len(ys) < 2 or not np.all(np.diff(ys) > 0):
        return None

    def clock(seconds):
        source = np.asarray(seconds, dtype=float)
        grid = np.interp(source, ys, xs)
        grid = np.where(source < ys[0], xs[0] + (source - ys[0]) / first, grid)
        grid = np.where(source > ys[-1], xs[-1] + (source - ys[-1]) / last, grid)
        return float(grid) if grid.ndim == 0 else grid

    clock.anchors = len(amap.anchors)  # what placed the hits, for the report
    return clock


def attacks(env: Envelope, times, *, lead: float, search: float) -> np.ndarray:
    """Where each detection's attack is on this envelope: the peak nearest ``t + lead``, within
    *search* seconds of it, sharpened like the beats are -- or ``t + lead`` with none there.

    For the drum transcription (``transcribe.ATTACK_LEAD``): its detector stamps a frame at its
    centre and fires early, and placing its hits through a map these beats made would put every
    one of them that early on the grid. Measured against the beat finder's detector on the same
    stem, so the hit and the beat it is placed by are one measurement.
    """
    out = []
    for moment in np.asarray(times, dtype=float):
        centre = moment + lead
        lo, hi = env.index_of(centre - search), env.index_of(centre + search) + 1
        index, _ = _peak_at(env, lo, hi, centre, search)
        out.append(_sharpen(env, index) if index > 0 else centre)
    return np.asarray(out, dtype=float)


__all__ = ["CLOCK_ANCHORS_PER_BAR", "attacks", "grid_clock"]
