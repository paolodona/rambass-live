"""Mapping bars to seconds *in the original recording*, and warping onto the grid.

The second deliberate exception to "positions are in bars, never seconds"
(CLAUDE.md). These seconds describe an immutable audio file rather than a
position in the musical grid, and only the **source** side is ever stored: the
target side is computed from :class:`~rambass.timeline.Timeline` at build time,
so a BPM edit keeps re-warping correctly instead of silently stopping.

Why piecewise rather than one offset. Manlio's own ``practice/align.yaml``
already recorded the limit: measured against the drum stem, the band's pulse
drifts **-88 to +258 ms** across the song. A reference laid at a single offset
lines up at the start and flams by a quarter second by the end, which reads as
"the click does not line up with the mix" exactly when someone is trying to judge
timing — and that is the one job this file has.

Scope, from docs/practice-tracks.md and CLAUDE.md: **this must never gate the
gig.** Nothing here writes to ``render/``, nothing here edits a musical field in
``song.yaml``, and no stage of it is in :data:`~rambass.manifest.STAGES`. A
warped reference is allowed to be imperfect; the drums are not.

Pure numpy, so it is testable without librosa, ffmpeg or an audio file. The beats
that become the anchors are found by :mod:`rambass.beats`, numpy too, so the site
finds them itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml

from .project import ProjectError
from .timeline import Timeline

#: Refuse a segment that has to stretch or squash by more than this. A bad anchor
#: makes an unlistenable file, and an unlistenable file reads as a tool bug rather
#: than as bad data — so it is an error with the bar number in it. The real drift
#: on this material is a few percent; 25% is far outside anything a band does.
MAX_RATE = 1.25
#: How close a detected beat has to be to a bar line to anchor it, in beats.
ANCHOR_TOLERANCE = 0.35


@dataclass(frozen=True)
class Anchor:
    """One musical position, and where it sits in the recording. Source only.

    ``beat`` exists because a bar is not fine enough. Measured on Manlio, warping
    the drum stem and then asking how far each backbeat lands from its grid line:
    a single offset gives a p90 of 107 ms, an anchor on every bar gives 58 ms, and
    an anchor on every *beat* gives 38 ms — under the 50 ms that
    docs/practice-tracks.md sets as the limit. A bar of this shuffle is four
    seconds long, so a linear segment across it cannot follow where the take put
    beats 2 and 4, and the bar lines being exact does not help the beats between
    them.
    """

    bar: int
    at: float
    beat: float = 1.0

    def to_dict(self) -> dict:
        out: dict = {"bar": self.bar}
        if self.beat != 1.0:
            out["beat"] = round(self.beat, 3)
        out["at"] = round(self.at, 3)
        return out

    @classmethod
    def from_dict(cls, data: dict) -> Anchor:
        return cls(bar=int(data["bar"]), at=float(data["at"]),
                   beat=float(data.get("beat", 1.0)))

    def grid_seconds(self, timeline: Timeline) -> float:
        """Where this anchor is on the *fixed* grid. Computed, never stored."""
        return timeline.bar_beat_to_seconds(self.bar, self.beat)

    @property
    def position(self) -> tuple[int, float]:
        return (self.bar, self.beat)


@dataclass
class AlignMap:
    """The anchors plus what was measured about them."""

    anchors: list = field(default_factory=list)
    source: str = ""
    detected_bpm: float = 0.0
    residual_max_ms: float | None = None
    residual_mean_ms: float | None = None
    note: str = ""

    @property
    def mode(self) -> str:
        """``none``, ``offset`` or ``piecewise`` — what this map can actually do."""
        if not self.anchors:
            return "none"
        return "offset" if len(self.anchors) == 1 else "piecewise"

    @property
    def offset(self) -> float:
        """Where musical bar 1 sits in the recording. Every mode has one."""
        if not self.anchors:
            return 0.0
        first = min(self.anchors, key=lambda a: a.position)
        return first.at

    def source_at(self, grid_seconds: float, timeline: Timeline) -> float:
        """Seconds into the recording for a position on the fixed grid.

        Linear between anchors, and extrapolated at the ends at the nearest
        segment's own rate — the honest thing, since a take that was drifting at
        bar 70 was probably still drifting at bar 78. Interpolating on *grid
        seconds* rather than on bar numbers is what lets an anchor sit mid-bar.
        """
        if not self.anchors:
            return grid_seconds
        ordered = sorted(self.anchors, key=lambda a: a.position)
        if len(ordered) == 1:
            return grid_seconds + ordered[0].at
        xs = np.array([a.grid_seconds(timeline) for a in ordered], dtype=float)
        ys = np.array([a.at for a in ordered], dtype=float)
        first_rate = _rate(xs[0], ys[0], xs[1], ys[1])
        last_rate = _rate(xs[-2], ys[-2], xs[-1], ys[-1])
        return float(np.interp(
            grid_seconds, xs, ys,
            left=ys[0] + (grid_seconds - xs[0]) * first_rate,
            right=ys[-1] + (grid_seconds - xs[-1]) * last_rate))

    def source_time(self, bar: float, timeline: Timeline) -> float:
        """Backwards-compatible bar-only form of :meth:`source_at`."""
        return self.source_at(timeline.bar_beat_to_seconds(int(bar), 1.0), timeline)


def _rate(x0: float, y0: float, x1: float, y1: float) -> float:
    span = x1 - x0
    return (y1 - y0) / span if span else 1.0


def fit_anchors(
    beats,
    timeline: Timeline,
    *,
    bars: int,
    every_beats: int = 4,
    tolerance: float = ANCHOR_TOLERANCE,
    start_at: float | None = None,
) -> list[Anchor]:
    """Anchor every *every_beats* beats to the detected beat nearest that line.

    In **beats**, not bars, and 4 is one anchor per bar in 4/4. Finer is better
    here up to the resolution of the beat detector itself — see :class:`Anchor`
    for the measurement.

    *beats* is a list of beat times in the recording — ``analyze``'s output, or
    anything else that says where the pulse was. Bars with no beat within
    *tolerance* beats of their line are **skipped rather than guessed**: a silent
    stretch has nothing to fit, and an invented anchor there warps audio nobody
    measured. :meth:`AlignMap.source_time` interpolates across the gap, which is
    the same answer with none of the false confidence.

    Each bar is predicted **from the previous anchor at the local rate**, and
    that is the whole design. Two obvious alternatives were tried first and both
    fail on exactly the material this exists for. Searching near each bar's
    *nominal* grid position cannot follow drift: at 1% per bar the take is 3.5
    beats away from the grid by bar 8, far outside any sane tolerance, so
    everything after the first few bars is skipped — a fitter that only works on
    takes that did not need fitting. Indexing straight into the beat list
    (bar *n* starts at beat ``(n-1) * beats_per_bar``) follows drift perfectly and
    breaks on a dropout instead: one missed beat shifts every later bar by a beat
    and the map comes out confidently wrong. Predicting forward and snapping to a
    real beat handles both, because the prediction tracks the take while the
    tolerance still refuses a bar the detector never saw.

    *start_at* is where bar 1 beat 1 is **known** to be, from
    :func:`~rambass.analyze.find_grid_anchor` or from an ear, and it is used
    exactly rather than snapped. Passing it matters more than it looks. The first
    *detected* beat is not bar 1: on Manlio's re-separated drum stem
    ``beat_track`` reports its first beat at **3.831 s**, because the song opens
    on a single kick that the new separation left less prominent, so the tracker
    starts three beats late. Chaining from ``times[0]`` then built the whole map
    3.1 s off — and patching bar 1 back afterwards, which is what the caller used
    to do, left a map whose first segment claimed 4.1 s of recording for one beat
    of grid. Without it, ``times[0]`` is the only thing available and is used, so
    a song nobody has measured yet still gets a usable map.

    Bar 1 is always attempted, because every downstream consumer needs to know
    where the music starts.
    """
    times = np.asarray(sorted(float(b) for b in beats), dtype=float)
    if not times.size or bars < 1:
        return []
    per_bar = timeline.time_signature[0]
    beat_seconds = 60.0 / timeline.bpm if timeline.bpm > 0 else 0.5
    reach = tolerance * beat_seconds
    step = max(int(every_beats), 1)

    out: list[Anchor] = []
    predicted, rate = float(times[0] if start_at is None else start_at), 1.0
    previous_grid: float | None = None
    previous_at = 0.0
    for index_beat in range(0, bars * per_bar, step):
        bar = index_beat // per_bar + 1
        beat = index_beat % per_bar + 1.0
        grid = timeline.bar_beat_to_seconds(bar, beat)
        if previous_grid is not None:
            predicted = previous_at + (grid - previous_grid) * rate
        # The known anchor is a measurement. Snapping it to whatever the tracker
        # happened to find nearby is how the 3.1 s error got in.
        if previous_grid is None and start_at is not None:
            anchor = Anchor(bar=bar, beat=beat, at=float(start_at))
            out.append(anchor)
            previous_grid, previous_at = grid, anchor.at
            continue
        index = int(np.argmin(np.abs(times - predicted)))
        if abs(times[index] - predicted) > reach:
            continue
        anchor = Anchor(bar=bar, beat=beat, at=float(times[index]))
        if previous_grid is not None and grid > previous_grid:
            rate = (anchor.at - previous_at) / (grid - previous_grid)
        out.append(anchor)
        previous_grid, previous_at = grid, anchor.at
    return out


def residual_ms(amap: AlignMap, beats, timeline: Timeline) -> tuple[float, float]:
    """``(worst, mean)`` error in ms between the map and the detected beats.

    The worst case is the number that matters and docs/practice-tracks.md sets 50
    ms as the limit: a mean hides the one bar that is 200 ms out, and that is the
    bar you would hear.
    """
    times = sorted(float(b) for b in beats)
    if not times or not amap.anchors:
        return (0.0, 0.0)
    beat_seconds = 60.0 / timeline.bpm if timeline.bpm > 0 else 0.5
    errors = []
    for at in times:
        # Snap this recorded beat to the grid beat it is nearest, then ask the
        # map where it thinks that grid beat is. The gap is the error.
        grid = round((at - amap.offset) / beat_seconds) * beat_seconds
        errors.append(abs(at - amap.source_at(grid, timeline)) * 1000.0)
    return (max(errors), sum(errors) / len(errors))


def residual_holdout_ms(amap: AlignMap, timeline: Timeline) -> tuple:
    """Leave-one-out error over the anchors. ``(worst, mean)`` in ms, or (None, None).

    :func:`residual_ms` compares the map with the beats it was fitted from, which
    is informative at one anchor every few bars and circular at one anchor per
    beat: the map passes exactly through every one of them. Manlio's first
    per-beat fit duly reported "0 ms worst / 0 ms mean" for 307 anchors, which is
    true and says nothing about whether the map is any good.

    So drop each interior anchor in turn and ask the remaining map where that
    beat should be. That measures the only thing interpolation can get wrong —
    the gap between anchors — and it is the number to compare against the 50 ms
    in docs/practice-tracks.md.

    Needs three anchors: with two there is nothing to leave out and still have a
    line, and refusing beats reporting a zero that means "not measured".
    """
    ordered = sorted(amap.anchors, key=lambda a: a.position)
    if len(ordered) < 3:
        return (None, None)
    errors = []
    for index in range(1, len(ordered) - 1):
        held = ordered[index]
        without = AlignMap(anchors=ordered[:index] + ordered[index + 1:])
        predicted = without.source_at(held.grid_seconds(timeline), timeline)
        errors.append(abs(held.at - predicted) * 1000.0)
    if not errors:
        return (None, None)
    return (max(errors), sum(errors) / len(errors))


#: How hard the warp path is smoothed, in the penalty
#: ``sum (s_i - at_i)^2 + lam * integral (s'')^2``. On by default, because the
#: unsmoothed path is not merely harsher — it is measurably *less* accurate.
#:
#: Simulating a drummer who sits 100 ms behind the beat for 16 bars and then
#: catches up at a section change, with the per-anchor noise measured on Manlio
#: (sd 18 ms): interpolating every anchor scores a perfect 0 ms against the
#: detected beats and p90 **27.7 ms** against where the band actually played,
#: because it reproduces the detector's noise faithfully and bakes it into the
#: audio. At lam 1.0 that becomes p90 **14.5 ms** — twice as accurate — while
#: the rate wobble inside the constant-lag section drops from +/-2.3% to
#: +/-0.5%. On Manlio's own committed map the rate swing falls from 0.905-1.142
#: to 0.948-1.073 and the worst beat-to-beat step from 14.0% to under 4%.
#:
#: Higher is smoother and slower to respond to a real section change; 10.0
#: roughly halves the wobble again at the cost of smearing a boundary over more
#: beats. 0.0 restores the old interpolation exactly.
DEFAULT_LAM = 1.0


def _second_difference(grid: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The operator whose squared sum approximates ``integral (s'')^2 dt``, as its three bands.

    Row ``i`` is ``(a[i], b[i], c[i])`` at columns ``i, i + 1, i + 2``. Unevenly spaced on
    purpose: an anchor may be missing where the detector found no beat, and three-point second
    differences over uneven spacing are the standard weighting. Each row is scaled by
    ``sqrt(mean spacing)`` so the sum approximates the integral rather than a raw count, which
    is what keeps *lam* meaning the same thing at one anchor per beat and one per bar.
    """
    left = grid[1:-1] - grid[:-2]
    right = grid[2:] - grid[1:-1]
    span = left + right
    scale = np.sqrt(span / 2.0)
    return (2.0 / (left * span) * scale, -2.0 / (left * right) * scale,
            2.0 / (right * span) * scale)


def _smoothing_bands(grid: np.ndarray, lam: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``I + lam * P.T @ P`` as its main, first and second diagonals (it is pentadiagonal)."""
    n = len(grid)
    a, b, c = _second_difference(grid)
    main, first, second = np.ones(n), np.zeros(max(n - 1, 0)), np.zeros(max(n - 2, 0))
    main[:-2] += lam * a * a
    main[1:-1] += lam * b * b
    main[2:] += lam * c * c
    first[:-1] += lam * a * b
    first[1:] += lam * b * c
    second += lam * a * c
    return main, first, second


def _pinned_solve(grid: np.ndarray, at: np.ndarray, lam: float, *,
                  leverage: bool = False) -> tuple[np.ndarray, np.ndarray | None]:
    """The smoothed path with the first anchor held exactly, and optionally ``diag`` of the
    inverse of the system the free anchors solve (their leverages).

    Banded, in O(N): the system is pentadiagonal, so an LDL^T factor has two sub-diagonals, and
    the inverse's diagonal comes from the same factor by the Takahashi recurrence. It used to be
    a dense solve -- fine at one call, but the beat finder's outlier rejection refits once per
    anchor it drops, and a dense inverse there was O(N^3) a round: 101 s for 1800 beats, and 150
    times slower again under multi-threaded OpenBLAS. No BLAS is involved now.
    """
    main, first, second = _smoothing_bands(grid, lam)
    # The free anchors: drop row and column 0; what anchor 0 contributes moves to the right.
    d, e, f = main[1:].tolist(), first[1:].tolist(), second[1:].tolist()
    rhs = (at[1:] - 0.0).tolist()
    if len(rhs) >= 1:
        rhs[0] -= first[0] * at[0]
    if len(rhs) >= 2:
        rhs[1] -= second[0] * at[0]
    m = len(d)
    # LDL^T with unit lower L: l1[i] = L[i+1, i], l2[i] = L[i+2, i].
    diag = [0.0] * m
    l1 = [0.0] * m
    l2 = [0.0] * m
    for i in range(m):
        value = d[i]
        if i >= 1:
            value -= l1[i - 1] * l1[i - 1] * diag[i - 1]
        if i >= 2:
            value -= l2[i - 2] * l2[i - 2] * diag[i - 2]
        diag[i] = value
        if i + 1 < m:
            off = e[i] - (l1[i - 1] * l2[i - 1] * diag[i - 1] if i >= 1 else 0.0)
            l1[i] = off / value
        if i + 2 < m:
            l2[i] = f[i] / value
    y = [0.0] * m
    for i in range(m):
        value = rhs[i]
        if i >= 1:
            value -= l1[i - 1] * y[i - 1]
        if i >= 2:
            value -= l2[i - 2] * y[i - 2]
        y[i] = value
    x = [0.0] * m
    for i in range(m - 1, -1, -1):
        value = y[i] / diag[i]
        if i + 1 < m:
            value -= l1[i] * x[i + 1]
        if i + 2 < m:
            value -= l2[i] * x[i + 2]
        x[i] = value
    fitted = np.empty(len(at), dtype=float)
    fitted[0] = at[0]
    fitted[1:] = x
    if not leverage:
        return fitted, None
    # Takahashi: Z = inverse, from the bottom up, only within the band.
    z0 = [0.0] * m  # Z[i, i]
    z1 = [0.0] * m  # Z[i, i + 1]
    z2 = [0.0] * m  # Z[i, i + 2]
    for i in range(m - 1, -1, -1):
        a1 = l1[i] if i + 1 < m else 0.0
        a2 = l2[i] if i + 2 < m else 0.0
        z11 = z0[i + 1] if i + 1 < m else 0.0
        z22 = z0[i + 2] if i + 2 < m else 0.0
        z12 = z1[i + 1] if i + 2 < m else 0.0
        z1[i] = -(a1 * z11 + a2 * z12) if i + 1 < m else 0.0
        z2[i] = -(a1 * z12 + a2 * z22) if i + 2 < m else 0.0
        z0[i] = 1.0 / diag[i] - a1 * z1[i] - a2 * z2[i]
    return fitted, np.array(z0)


def smooth_anchors(anchors, timeline: Timeline, *,
                   lam: float = DEFAULT_LAM) -> list[Anchor]:
    """The anchors with their ``at`` fitted to a smooth path instead of joined.

    Paolo: *"listening to the warped track is jarring as it speeds up and down
    in an unnatural way."* The cause is that a piecewise-linear path through
    every anchor has a **discontinuous rate** — the slope steps at every knot,
    310 of them on Manlio, by a mean of 2.7% and a maximum of 14.0%.

    Those steps are not tempo. The beat-to-beat rate series on Manlio has a
    lag-1 autocorrelation of **+0.03**: white noise. Real drift is
    autocorrelated, because a band that slows down stays slow for a few bars.
    What the per-beat rate tracks is per-anchor noise — the beat detector's
    placement plus the drummer's own micro-timing, sd 18 ms — so the old path
    modulated playback speed by up to 14% in response to a signal carrying no
    tempo information, and then wrote that noise into the file.

    So this fits a **penalised least-squares (smoothing) spline**: minimise
    ``sum (s_i - at_i)^2 + lam * integral (s'')^2``. Every anchor still votes;
    none of them dictates. Penalising the *second* derivative is the point —
    it is the rate's own rate of change, so a constant lag and a steady
    accelerando both cost nothing, while a once-per-beat zigzag is expensive.
    That is exactly the split the material needs: a drummer sitting 100 ms
    behind the beat is **translated**, not slow, and translation is carried by
    the path's intercept at rate 1.000.

    Going *finer* is the trap, and it is why ``--every-beats`` is not the knob:
    subdividing to 16ths adds more knots each carrying the same noise over a
    shorter span, so the rate swings get worse, not better.

    Not a filter over the anchors, because they are not evenly spaced — a bar
    the detector never saw is simply absent, and a moving average across that
    gap would weight it wrong.

    Returns a list ordered by musical position. ``lam <= 0`` or fewer than three
    anchors returns them unchanged: a second difference needs three points, and
    a one-anchor map is an offset that still has to warp.
    """
    ordered = sorted(anchors, key=lambda a: a.position)
    if lam <= 0.0 or len(ordered) < 3:
        return ordered
    grid = np.array([a.grid_seconds(timeline) for a in ordered], dtype=float)
    at = np.array([a.at for a in ordered], dtype=float)
    if not np.all(np.diff(grid) > 0):
        return ordered
    # The first anchor is held **exactly**, so smoothing preserves
    # :attr:`AlignMap.offset` rather than nudging it. Two reasons, and the
    # second is the one that bit. It is the anchor most likely to be a
    # measurement instead of a detection -- `fit_anchors` takes `start_at` and
    # refuses to snap it, because chaining from the tracker's first beat once
    # built a map 3.1 s off -- and a spline is least constrained at its ends, so
    # it is also the anchor smoothing moves most. Unpinned it moved bar 1 of a
    # test fixture by +16 ms, which pushed the downbeat to target -0.016 s and
    # cut it off the front of the render entirely.
    fitted, _ = _pinned_solve(grid, at, lam)
    return [Anchor(bar=a.bar, beat=a.beat, at=float(value))
            for a, value in zip(ordered, fitted)]


@dataclass(frozen=True)
class WarpSegment:
    """One span of the recording, and the span of the grid it becomes."""

    source_start: float
    source_end: float
    target_start: float
    target_end: float

    @property
    def rate(self) -> float:
        """Source seconds per target second. >1 means the take was slower here."""
        span = self.target_end - self.target_start
        return (self.source_end - self.source_start) / span if span else 1.0


def warp_plan(amap: AlignMap, timeline: Timeline, *, bars: int,
              lam: float = DEFAULT_LAM) -> list[WarpSegment]:
    """Turn a map into segments to stretch. Target side computed, never stored.

    The last segment runs to the end of the song rather than to the last anchor,
    because the tail is music too. With a single anchor there is nothing to
    interpolate, so the whole song is one segment at rate 1.0 — an offset, which
    is what a one-anchor map is.

    *lam* smooths the path first — see :func:`smooth_anchors` for why that is on
    by default. It changes where the segment edges *land*, never how many there
    are, so the stored anchors stay the map and this stays a rendering choice.
    """
    ordered = smooth_anchors(amap.anchors, timeline, lam=lam)
    if not ordered:
        return []
    # The tail is extrapolated from the smoothed path, or the last segment would
    # be aimed by the one anchor smoothing was most likely to have moved.
    smoothed = AlignMap(anchors=ordered)
    end_target = timeline.bar_beat_to_seconds(bars + 1, 1.0)
    if len(ordered) == 1:
        return [WarpSegment(source_start=ordered[0].at,
                            source_end=ordered[0].at + end_target,
                            target_start=0.0, target_end=end_target)]

    out: list[WarpSegment] = []
    edges = [(a.grid_seconds(timeline), a.at, a.position) for a in ordered]
    edges.append((end_target, smoothed.source_at(end_target, timeline),
                  (bars + 1, 1.0)))
    for (grid, at, position), (next_grid, next_at, _) in zip(edges, edges[1:]):
        if next_grid <= grid:
            continue
        segment = WarpSegment(source_start=at, source_end=next_at,
                              target_start=grid, target_end=next_grid)
        if not 1.0 / MAX_RATE <= segment.rate <= MAX_RATE:
            raise ProjectError(
                f"the anchor at bar {position[0]} beat {position[1]:g} would "
                f"stretch its segment by {segment.rate:.2f}x, which is not "
                f"drift — check practice/align.yaml by ear, or re-fit it"
            )
        out.append(segment)
    return out


def plan_problem(amap: AlignMap, timeline: Timeline, *, bars: int,
                 lam: float = DEFAULT_LAM) -> str | None:
    """The message :func:`warp_plan` would raise, or ``None`` if it would not.

    So that a fit can check its own output before overwriting a good map. Hit for
    real: ``align --fit --every-beats 4`` wrote a map whose first segment needed a
    1.77x stretch, the next ``--warp`` refused it, and by then the working map was
    gone. The fit is what knows it produced something unusable.
    """
    try:
        warp_plan(amap, timeline, bars=bars, lam=lam)
    except ProjectError as problem:
        return str(problem)
    return None


#: WSOLA frame length, seconds. Long enough to hold a couple of periods of the
#: lowest note that matters — a bass low E is 41 Hz, 24 ms a period — and short
#: enough that one frame sits inside one drum hit.
FRAME_SECONDS = 0.046
#: How far the analysis position may move to find the waveform that best
#: continues the previous output frame. This is also the most a transient can be
#: displaced by the warp, so it is the accuracy cost of preserving pitch: 10 ms,
#: against the 50 ms that docs/practice-tracks.md sets as the limit.
SEARCH_SECONDS = 0.010


def _plan_edges(plan) -> tuple[np.ndarray, np.ndarray, float, float]:
    """The plan's knots as ``(target, source)`` arrays, plus the first and last rate."""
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


def _source_clock(plan):
    """``target seconds -> source seconds``, continuous across the whole plan.

    The plan already *is* the piecewise-linear map, in the direction the render
    needs it. Rebuilding one interpolator over all of its edges — rather than
    walking segment by segment — is what makes the warp a single continuous pass
    over the output, so 308 segments are 308 rate changes rather than 308 seams.
    Off the ends it extrapolates at the nearest segment's own rate, the same
    choice :meth:`AlignMap.source_at` makes and for the same reason.
    """
    xs, ys, first, last = _plan_edges(plan)

    def clock(target: float) -> float:
        return float(np.interp(
            target, xs, ys,
            left=ys[0] + (target - xs[0]) * first,
            right=ys[-1] + (target - xs[-1]) * last))

    return clock


#: The fewest anchors per bar, on average, for a map to place the transcribed hits. A per-beat
#: map has four (Manlio: 303 over 78 bars); bar 1 alone, or a few hand-placed bar lines, is an
#: offset with a slope and cannot follow a take that drifts -88..+258 ms, where the old
#: placement's own wander measurement can.
CLOCK_ANCHORS_PER_BAR = 1.0


def grid_clock(amap: AlignMap, timeline: Timeline, *, bars: int, lam: float = DEFAULT_LAM):
    """``recording seconds -> grid seconds``: the exact inverse of the warp's clock, or None.

    The transcription places every hit it heard with this, so a hit exactly on a beat of the
    recording lands exactly where the warp puts that beat, and the new part and the stretched
    original cannot disagree about where the grid is. It used to place them with an estimate of
    its own (bar 1, :func:`~rambass.transcribe.dewander`, the anchor nudge and the parity check),
    which sat a steady ~40 ms from this map on Tutti In Fila. Same plan as the render, so the
    same smoothing (*lam*): the knots are the smoothed anchors, not the measured ones.

    None when the map cannot do it: not piecewise, fewer than :data:`CLOCK_ANCHORS_PER_BAR`
    anchors a bar, or a plan the warp would refuse. The caller then places hits the old way.
    Takes one moment or an array of them.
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


def _read(samples: np.ndarray, start: int, length: int) -> np.ndarray:
    """*length* samples from *start*, zero-padded off either end.

    Reading past the end of the file yields silence rather than wrapping,
    because a take that stops before the grid does should go quiet, not repeat.
    Reading before the start is the same case: an anchor can sit later in the
    recording than the grid position it maps to.
    """
    out = np.zeros((length,) + samples.shape[1:], dtype=np.float32)
    low = max(start, 0)
    high = min(start + length, len(samples))
    if high > low:
        out[low - start:high - start] = samples[low:high]
    return out


def warp_samples(samples, sample_rate: int, plan, *,
                 frame_seconds: float = FRAME_SECONDS,
                 search_seconds: float = SEARCH_SECONDS) -> np.ndarray:
    """Stretch the recording onto the grid **without moving its pitch**.

    WSOLA: waveform-similarity overlap-add. Output frames go down at a fixed
    synthesis hop, so the output clock is exact; each one is *copied* from the
    recording at whatever position the map says that moment is, so the waveform
    keeps its own period and therefore its pitch; and the copy point is nudged
    within ±:data:`SEARCH_SECONDS` to the offset whose waveform best continues
    the frame already written, so consecutive frames join in phase instead of
    clicking.

    This function used to resample — read the source at ``position * rate`` and
    interpolate — and its docstring argued for that on the grounds that the
    rates are within a few percent of 1.0. That reasoning was about *timing* and
    never considered pitch, and it was wrong: resampling moves rate and pitch
    together, by ``12*log2(rate)`` semitones. Manlio's fitted map spans rates
    0.929–1.091 over 308 per-beat segments, so a 440 Hz tone came out at 408 Hz
    (−1.31 semitones) and at 480 Hz (+1.51), **2.78 semitones peak to peak,
    wobbling once per beat**. Unlistenable, in the one file whose only job is to
    be listened to.

    Why not the obvious alternatives. A phase vocoder is pitch-preserving and
    takes a varying rate naturally, but it smears transients — and this
    reference exists to judge whether programmed drums sit where the band
    played, so attack definition *is* the signal. ffmpeg ``atempo`` sounds good
    but takes one fixed rate per instance, which is 308 invocations and 308
    joins to click at, and it would move the render out of the pure-numpy tier
    so the tests would need ffmpeg. WSOLA is ~80 lines of numpy and keeps this
    module testable with no audio file on disk, which CLAUDE.md asks for.

    Mono ``(n,)`` in, mono out; ``(n, channels)`` in, the same shape out. The
    search runs once on the mixdown and its offset is applied to every channel:
    choosing per channel would decorrelate the sides and smear the image.
    """
    samples = np.asarray(samples, dtype=np.float32)
    if not len(plan):
        return samples
    mono = samples.ndim == 1
    data = samples[:, None] if mono else samples
    out_length = int(round(max(segment.target_end for segment in plan) * sample_rate))
    out = np.zeros((max(out_length, 0), data.shape[1]), dtype=np.float32)
    if out_length <= 0:
        return out[:, 0] if mono else out

    clock = _source_clock(plan)
    frame = max(8, 2 * int(round(frame_seconds * sample_rate / 2.0)))
    hop = frame // 2
    search = max(1, int(round(search_seconds * sample_rate)))
    # Periodic Hann at half-frame hop sums to exactly 1.0, so nothing needs
    # normalising afterwards — and the synthesis positions are fixed, so that
    # stays true however far the analysis offsets move.
    window = np.hanning(frame + 1)[:frame].astype(np.float32)
    probe = data.mean(axis=1)
    offsets = np.arange(-search, search + 1)
    # Break a tie towards the map's own answer. In silence every candidate
    # correlates at zero, and without this the first offset in the list wins.
    penalty = 0.01 * np.abs(offsets) / float(search)

    template: np.ndarray | None = None
    # Start half a frame early and finish half a frame late so the overlap-add
    # covers sample 0 and the final sample fully. Otherwise the first and last
    # 23 ms fade, and a downbeat at grid 0.0 lands inside the fade.
    for start in range(-hop, out_length + hop, hop):
        ideal = int(round(clock(start / sample_rate) * sample_rate))
        if template is None:
            chosen = ideal
        else:
            region = _read(probe, ideal - search, 2 * search + hop)
            scores = np.correlate(region, template, mode="valid")
            energy = np.concatenate(([0.0], np.cumsum(region.astype(float) ** 2)))
            energy = energy[hop:] - energy[:-hop]
            norm = np.sqrt(energy * float(template @ template)) + 1e-12
            chosen = ideal + int(offsets[int(np.argmax(scores / norm - penalty))])
        piece = _read(data, chosen, frame) * window[:, None]
        low, high = max(start, 0), min(start + frame, out_length)
        if high > low:
            out[low:high] += piece[low - start:high - start]
        # What the recording does *next* after the frame just written. The next
        # frame is chosen to continue it, which is the "similarity" in WSOLA.
        template = _read(probe, chosen + hop, hop)
    return out[:, 0] if mono else out


@dataclass(frozen=True)
class WarpResult:
    """What :func:`warp_bed` wrote, and how hard it had to stretch to do it."""

    path: Path
    segments: int
    rate_min: float
    rate_max: float
    #: The largest change of rate from one segment to the next, as a fraction.
    worst_step: float


def warp_bed(song, amap: AlignMap | None = None, *, stem: str = "no_drums",
             lam: float = DEFAULT_LAM, load=None, write: bool = True) -> WarpResult:
    """Stretch ``stems/<stem>.wav`` onto the grid as ``practice/<stem>-aligned.wav``.

    The one way it is made: ``rambass align --warp`` and the site's ``align_warp``
    job both call this, so the band a bandmate hears on the drums page is the
    file Paolo would have made at his desk. Musical bar 1 lands on sample 0 and
    there is no count-in, which is the clock the candidate render is on.

    *load* decodes the stem (``audio.load_audio`` when not given, looked up when
    called). The decoded recording is let go before the result is written, so
    the most this holds at once is the input, the output and WSOLA's mono probe:
    about 325 MB for a 6-minute stereo bed, measured, in a 768 MB container.
    Raises ProjectError, in words a bandmate can act on, when there is nothing to
    warp yet.
    """
    timeline = song.timeline()
    bars = song.bars or song.total_bars()
    amap = amap if amap is not None else load_align(song.path("practice", "align.yaml"))
    if amap.mode == "none":
        raise ProjectError(
            "Nobody has found the beats of the recording yet, so the band cannot be "
            "lined up with the click.")
    source = song.stem_path(stem)
    if not source:
        raise ProjectError(
            "The band without its drums is not here. Split off the drums first.")
    plan = warp_plan(amap, timeline, bars=bars, lam=lam)
    if load is None:
        from .audio import load_audio as load
    samples, sample_rate = load(source)
    # Both channels in one call: WSOLA picks its offset per frame, and picking it
    # per channel would decorrelate the sides.
    warped = warp_samples(samples, sample_rate, plan)
    del samples
    rates = [segment.rate for segment in plan]
    out = song.path("practice", f"{stem}-aligned.wav")
    if write:
        from .audio import write_wav

        write_wav(out, warped, sample_rate)
    return WarpResult(
        path=out, segments=len(plan),
        rate_min=min(rates, default=1.0), rate_max=max(rates, default=1.0),
        worst_step=max((abs(b - a) for a, b in zip(rates, rates[1:], strict=False)),
                       default=0.0))


#: The stems stretched onto the grid, in the order they are made: the band first, because the
#: band under the new part is what the drums page has always had, then the original drums.
WARPED_STEMS = ("no_drums", "drums")


@dataclass
class WarpSet:
    """What :func:`warp_song` made, and the gauge of the stretched drums (or None)."""

    results: list
    line_up: object = None
    measured_against: str = ""


def warp_song(song, amap: AlignMap | None = None, *, lam: float = DEFAULT_LAM, load=None,
              load_mono=None, write: bool = True, progress=None) -> WarpSet:
    """Both warps, with one map and one plan, one after the other; then the gauge.

    ``practice/no_drums-aligned.wav`` (the band) and ``practice/drums-aligned.wav`` (the
    original drums), so the drums page can put every side on the grid's clock: switching from
    the new part to the original is then a mute that lands on the same beat, which on the
    original's own clock it was not -- 380 ms apart inside one section of Tutti In Fila.

    One after the other and never both at once: one six-minute stereo warp holds ~325 MB, in a
    container capped at 768 MB. The drums are left out when there is no drum stem. Each file is
    stamped as it is made (:mod:`~rambass.provenance`), and when the song has a drum part the
    stretched drums are measured against its kick and snare
    (:func:`~rambass.beats.measure_line_up`) into ``practice/align-check.yaml``.
    """
    from . import provenance

    amap = amap if amap is not None else load_align(song.path("practice", "align.yaml"))
    stems = [stem for stem in WARPED_STEMS if stem == "no_drums" or song.stem_path(stem)]
    results = []
    for index, stem in enumerate(stems):
        if progress is not None:
            progress(index / (len(stems) + 1), stem)
        made = warp_bed(song, amap, stem=stem, lam=lam, load=load, write=write)
        if write:
            relative = made.path.relative_to(song.directory).as_posix()
            known = provenance.step_for(relative)
            provenance.stamp(song, made.path, step=known.name if known else "align warp",
                             inputs=[song.path("practice", "align.yaml"), song.stem_path(stem)])
        results.append(made)
    out = WarpSet(results=results)
    drums = song.path("practice", "drums-aligned.wav")
    if write and "drums" in stems:
        from .beats import measure_line_up, save_check

        if progress is not None:
            progress(len(stems) / (len(stems) + 1), "check")
        measured = measure_line_up(song, drums, load=load_mono)
        if measured is not None:
            out.line_up, out.measured_against = measured
            save_check(song, out.line_up, out.measured_against, drums)
    return out


def edited_by_hand(song) -> bool:
    """Was ``practice/align.yaml`` changed after the fit wrote it? Line endings do not count:
    the site keeps text with LF, and a map written on Windows came out CRLF."""
    from .provenance import read_stamps, same_file

    path = song.path("practice", "align.yaml")
    was = (read_stamps(song).get("practice/align.yaml") or {}).get("self")
    return bool(path.is_file() and was and not same_file(path, was))


def load_align(path) -> AlignMap:
    """Read ``practice/align.yaml``. A missing file is no map, not an error.

    The pre-existing ``mode: offset`` files with one hand-checked anchor keep
    working: mode is derived from how many anchors there are, so it is read for
    information and never trusted over the data.
    """
    path = Path(path)
    if not path.is_file():
        return AlignMap()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        return AlignMap()
    residual = data.get("residual_ms")
    residual = residual if isinstance(residual, dict) else {}
    anchors = []
    for entry in data.get("anchors") or []:
        if not isinstance(entry, dict):
            continue
        try:
            anchors.append(Anchor.from_dict(entry))
        except (TypeError, ValueError, KeyError):
            continue
    return AlignMap(
        anchors=anchors,
        source=str(data.get("source", "")),
        detected_bpm=float(data.get("detected_bpm", 0.0) or 0.0),
        residual_max_ms=(None if residual.get("max") is None
                         else float(residual["max"])),
        residual_mean_ms=(None if residual.get("mean") is None
                          else float(residual["mean"])),
        note=str(residual.get("note", "")),
    )


def save_align(path, amap: AlignMap) -> None:
    """Write ``practice/align.yaml``, source side only, with its own explanation."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Where this song's musical grid sits inside the original recording.",
        "#",
        "# The second deliberate exception to \"positions are in bars, never",
        "# seconds\" (CLAUDE.md, docs/practice-tracks.md): these seconds describe",
        "# an immutable audio file, not a position in the musical grid. Only the",
        "# SOURCE side is stored -- the target side is computed from Timeline at",
        "# build time, so a BPM edit re-warps everything correctly.",
        f'source: "{amap.source}"',
        f"detected_bpm: {amap.detected_bpm:g}",
        f"mode: {amap.mode}             # none | offset | piecewise",
        "anchors:                 # bar -> seconds into the ORIGINAL file",
    ]
    for anchor in sorted(amap.anchors, key=lambda a: a.position):
        beat = "" if anchor.beat == 1.0 else f", beat: {anchor.beat:g}"
        lines.append(f"  - {{bar: {anchor.bar}{beat}, at: {anchor.at:.3f}}}")
    worst = "null" if amap.residual_max_ms is None else f"{amap.residual_max_ms:.1f}"
    mean = "null" if amap.residual_mean_ms is None else f"{amap.residual_mean_ms:.1f}"
    note = amap.note or (
        "worst case is the number that matters -- 50 ms is the limit in "
        "docs/practice-tracks.md")
    lines.append(f'residual_ms: {{max: {worst}, mean: {mean}, note: "{note}"}}')
    # LF on every machine: the site keeps text with LF, and a CRLF map stamped on Windows read as
    # "edited" on the server (provenance.same_file now forgives that, but the bytes should agree).
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
