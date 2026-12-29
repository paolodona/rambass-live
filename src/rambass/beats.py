"""Finding the beats of a recording, in pure numpy, so the site can do it.

``practice/align.yaml`` used to be made on Paolo's PC by librosa's beat tracker (``rambass align
--fit``), because nothing else in the repo could find a beat. That left two problems the live site
measured on Tutti In Fila (116.03 BPM, 147 bars) on 2026-12-23:

* the drums enter at bar 7, so the map had bar 1 and then nothing until bar 9 beat 2 -- the whole
  intro was warped by extrapolation;
* the anchor at bar 9 beat 2 said the band was 466 ms behind the grid while its neighbours said
  390, 361, 355 and 349. One bad beat, and the smoothing followed it: the warped intro came out
  about 100 ms early.

The tracker here does not have to *discover* the tempo, which is what makes it small. The song's
tempo is fixed and known (CLAUDE.md: "the programmed drums are metronomically correct, at one
fixed tempo per song") and bar 1 is a measurement. So every beat of the grid is looked for near
where the local tempo puts it -- predicted from the beats already found, so the search follows a
band that drifts -- and each one found carries a confidence. Where the drum stem is silent, the
band stem's envelope is used instead, which is how an intro gets beats. Then the anchors are fitted
with the same smoothing the warp uses (:func:`~rambass.align.smooth_anchors`), and any anchor the
smooth path cannot explain is dropped and the path fitted again, until none is left: a beat the
detector got wrong is *rejected*, not followed.

numpy tier: it imports no librosa, no scipy. Memory is the reason the stems are decoded mono at
:data:`ENVELOPE_RATE` -- a six-minute stem is 32 MB as floats, and the STFT is taken a block of
frames at a time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml

from .align import (
    DEFAULT_LAM,
    AlignMap,
    Anchor,
    _pinned_solve,
    residual_holdout_ms,
)
from .project import ProjectError
from .timeline import Timeline

#: The stems are decoded mono at this rate for finding beats. 11 kHz of bandwidth keeps every
#: drum's attack; the full rate would only cost memory.
ENVELOPE_RATE = 22050
#: The analysis frame. 23 ms holds the attack of a kick and is short enough to split a flam.
FRAME_SECONDS = 0.023
#: One envelope value every 2.9 ms. The search sharpens a peak between frames as well.
HOP_SECONDS = 0.0029
#: Where in its frame a hit sits when that frame's flux peaks, as a fraction of the frame.
#: Measured on synthetic hits (tests/test_beats.py): the rise is steepest when the hit is
#: entering the back of the Hann window, so stamping a frame at its middle reported every hit
#: 8 ms early.
ONSET_POINT = 0.84
#: How far from where the local tempo puts it a beat is looked for, as a fraction of a beat.
SEARCH_BEATS = 0.2
#: How many of the beats found last decide where the next one should be.
MEMORY = 8
#: A peak has to stand this far above its surroundings (1 - median/peak) to count as a beat.
MIN_CONFIDENCE = 0.5
#: Under this, relative to the loud part of the stem, the drum stem is taken as silent and the
#: band's envelope is listened to instead. Demucs leaves bleed in a drum stem at around -40 dB.
SILENT_DB = -30.0
#: How much louder than the 25 ms before it a frame has to be for its peak to be a new hit.
RISE_DB = 3.0
#: An anchor further than this many robust standard deviations from the smooth path is dropped.
REJECT_SIGMAS = 3.5
#: ... but never for less than this: the drummer's own micro-timing is ~18 ms (CLAUDE.md).
REJECT_FLOOR_MS = 30.0


@dataclass
class Envelope:
    """Spectral flux of one recording: how much new sound starts in each frame.

    ``values[i]`` belongs to the time :meth:`time_of` gives it; ``loudness`` is the frame's level
    in dB, which is how a silent stretch is told from a quiet one.
    """

    values: np.ndarray
    loudness: np.ndarray
    hop: float
    offset: float

    def time_of(self, index) -> np.ndarray | float:
        return np.asarray(index) * self.hop + self.offset

    def index_of(self, seconds: float) -> int:
        return int(round((seconds - self.offset) / self.hop))

    @property
    def duration(self) -> float:
        return float(self.time_of(len(self.values)))


def onset_envelope(samples, sample_rate: int, *, frame_seconds: float = FRAME_SECONDS,
                   hop_seconds: float = HOP_SECONDS) -> Envelope:
    """Log-magnitude spectral flux, a block of frames at a time.

    Mono in (a stereo array is averaged). Half-wave rectified, summed over bins: the standard
    onset function, and the one librosa's tracker is built on too.
    """
    x = np.asarray(samples, dtype=np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1, dtype=np.float32)
    n = 1 << max(4, int(round(np.log2(frame_seconds * sample_rate))))
    hop = max(1, int(round(hop_seconds * sample_rate)))
    count = 1 + max(0, (len(x) - n) // hop) if len(x) >= n else 0
    values = np.zeros(count, dtype=np.float32)
    loudness = np.full(count, -120.0, dtype=np.float32)
    window = np.hanning(n + 1)[:n].astype(np.float32)
    previous = None
    block = 512
    for start in range(0, count, block):
        stop = min(count, start + block)
        index = (np.arange(start, stop) * hop)[:, None] + np.arange(n)[None, :]
        frames = x[index]
        power = np.mean(frames * frames, axis=1)
        loudness[start:stop] = 10.0 * np.log10(power + 1e-12)
        mag = np.log1p(100.0 * np.abs(np.fft.rfft(frames * window, axis=1))).astype(np.float32)
        del frames, index
        before = mag[:1] if previous is None else previous[None, :]
        rise = np.diff(np.vstack([before, mag]), axis=0)
        values[start:stop] = np.maximum(rise, 0.0).sum(axis=1)
        previous = mag[-1]
    return Envelope(values=values, loudness=loudness, hop=hop / sample_rate,
                    offset=ONSET_POINT * n / sample_rate)


def _peak_at(env: Envelope, lo: int, hi: int, centre, spread: float) -> tuple[int, float]:
    """The best frame in ``[lo, hi)``, favouring *centre*: index and its raw value.

    *centre* may be several moments; a frame is then favoured by the nearest of them.
    """
    lo, hi = max(lo, 1), min(hi, len(env.values) - 1)
    if hi <= lo:
        return -1, 0.0
    frames = np.arange(lo, hi)
    times = env.time_of(frames)
    weight = np.max([np.exp(-0.5 * ((times - c) / spread) ** 2)
                     for c in np.atleast_1d(np.asarray(centre, dtype=float))], axis=0)
    # Only real peaks: a slope running into the edge of the window is the next beat's.
    vals = env.values[lo:hi]
    left = env.values[lo - 1:hi - 1]
    right = env.values[lo + 1:hi + 1]
    peaks = (vals >= left) & (vals > right)
    if not peaks.any():
        return -1, 0.0
    scored = np.where(peaks, vals * weight, -1.0)
    best = int(frames[int(np.argmax(scored))])
    return best, float(env.values[best])


def _sharpen(env: Envelope, index: int) -> float:
    """The peak's time between frames, from a parabola through it and its neighbours."""
    a, b, c = (float(env.values[index - 1]), float(env.values[index]),
               float(env.values[index + 1]))
    bend = a - 2 * b + c
    shift = 0.5 * (a - c) / bend if bend < 0 else 0.0
    return float(env.time_of(index + max(-0.5, min(0.5, shift))))


@dataclass(frozen=True)
class Beat:
    """One beat of the grid as found in the recording."""

    bar: int
    beat: float
    at: float
    confidence: float
    heard_in: str  # drums | band


def _loud_reference(env: Envelope) -> float:
    """What "loud" is in this stem: the level that a tenth of its frames reach."""
    if not len(env.loudness):
        return -120.0
    return float(np.percentile(env.loudness, 90))


def _silent(env: Envelope, seconds: float, reference: float, span: float) -> bool:
    lo, hi = env.index_of(seconds - span), env.index_of(seconds + span)
    lo, hi = max(lo, 0), min(hi, len(env.loudness))
    if hi <= lo:
        return True
    return float(env.loudness[lo:hi].max()) < reference + SILENT_DB


def find_beats(drums: Envelope, timeline: Timeline, *, bars: int, start_at: float,
               band: Envelope | None = None, search_beats: float = SEARCH_BEATS,
               min_confidence: float = MIN_CONFIDENCE) -> list[Beat]:
    """Every beat of the grid after bar 1, looked for near where the local tempo puts it.

    The prediction is the grid plus the median offset of the last :data:`MEMORY` beats found
    (bar 1, measured, to begin with), so it follows a band that drifts and does not lurch at one
    odd beat. The peak is chosen favouring that prediction **and**, when the beat right before
    was found, that beat's own offset: in a rallentando the median lags by several beats of
    slowing, and under a fill the note it then favours is a subdivision early -- Manlio's last
    two bars, where every beat from 77.4 on was taken a sextuplet early (review of d88bff0).
    Neither is a fitted rate. A beat with no clear peak near its prediction is **skipped, not
    guessed** -- the same rule as :func:`~rambass.align.fit_anchors`, for the same reason.
    """
    known: list[tuple[float, float]] = [(0.0, float(start_at))]  # (grid, source)
    out: list[Beat] = []
    loud_drums = _loud_reference(drums)
    loud_band = _loud_reference(band) if band is not None else -120.0
    # Each bar by its own time signature: a song that changes metre labels its beats by the bar
    # they are in, not by the first bar's count.
    every = [(bar, float(beat)) for bar in range(1, bars + 1)
             for beat in range(1, timeline.time_signature_at(bar)[0] + 1)][1:]
    for bar, beat in every:
        grid = timeline.bar_beat_to_seconds(bar, beat)
        beat_seconds = timeline.bar_length_seconds(bar) / timeline.time_signature_at(bar)[0]
        # Where the band is against the grid, from the beats found last: the median of their
        # offsets. No rate: a slope fitted through a few beats either side of a silent stretch
        # extrapolates across it and walks the search off the beat, which is how the first
        # version of this lost Tutti In Fila by a whole beat in its intro. The drift is a few
        # ms a beat, and an offset that moves with every beat found follows that by itself.
        recent = known[-MEMORY:]
        predicted = grid + float(np.median([s - g for g, s in recent]))
        # ... and where the beat just before this one was, when it was found (see above). Only
        # the beat right before: across a gap it would be the extrapolation the median avoids.
        centres = [predicted]
        last_grid, last_at = known[-1]
        if len(known) > 1 and abs(grid - last_grid - beat_seconds) < 1e-6:
            centres.append(grid + last_at - last_grid)
        env, heard = drums, "drums"
        if _silent(drums, predicted, loud_drums, beat_seconds / 2):
            if band is None or _silent(band, predicted, loud_band, beat_seconds / 2):
                continue
            env, heard = band, "band"
        reach = search_beats * beat_seconds
        lo, hi = env.index_of(predicted - reach), env.index_of(predicted + reach) + 1
        found, value = _peak_at(env, lo, hi, centres, reach / 2)
        if found < 0 or value <= 0:
            continue
        around = env.values[max(env.index_of(predicted - beat_seconds), 0):
                            max(env.index_of(predicted + beat_seconds), 1)]
        floor = float(np.median(around)) if len(around) else 0.0
        confidence = max(0.0, 1.0 - floor / value)
        if confidence < min_confidence:
            continue
        at = _sharpen(env, found)
        out.append(Beat(bar=bar, beat=beat, at=at, confidence=round(confidence, 3),
                        heard_in=heard))
        known.append((grid, at))
    return out


@dataclass
class Rejection:
    bar: int
    beat: float
    at: float
    off_ms: float


def _left_out(anchors: list[Anchor], timeline: Timeline, lam: float) -> np.ndarray:
    """Each anchor's distance from the smooth path fitted *without it*, in ms. Bar 1: 0.

    The smoothing spline is a linear smoother, so this needs no refit per anchor: with ``H``
    the inverse of the system :func:`~rambass.align.smooth_anchors` solves (bar 1 pinned), the
    left-out residual is the plain one over ``1 - H_ii``. Only ``diag(H)`` is needed, and the
    system is banded, so :func:`~rambass.align._pinned_solve` gets it in O(N) with no BLAS.

    Leaving out is the point of it. An anchor next to a gap is one the path is free to bend
    towards -- the librosa map's bar 9 beat 2, 466 ms behind the grid after eight bars with no
    anchor at all, sat 35 ms off the path fitted through it and 77 ms off the path fitted
    without it.
    """
    grid = np.array([a.grid_seconds(timeline) for a in anchors], dtype=float)
    at = np.array([a.at for a in anchors], dtype=float)
    if lam <= 0.0 or not np.all(np.diff(grid) > 0):
        return np.zeros(len(anchors))
    fitted, leverage = _pinned_solve(grid, at, lam, leverage=True)
    fitted, leverage = fitted[1:], np.clip(leverage, 0.0, 0.999)
    out = np.zeros(len(anchors))
    out[1:] = (at[1:] - fitted) / (1.0 - leverage) * 1000.0
    return out


def reject_outliers(anchors: list[Anchor], timeline: Timeline, *, lam: float = DEFAULT_LAM,
                    sigmas: float = REJECT_SIGMAS, floor_ms: float = REJECT_FLOOR_MS,
                    most: float = 0.25) -> tuple[list[Anchor], list[Rejection]]:
    """The anchors the smooth path can explain, and the ones it cannot.

    Fit the path (the warp's own smoothing, :func:`~rambass.align.smooth_anchors`), measure
    every anchor's distance from the path fitted **without it** (:func:`_left_out`), and drop
    the worst one if it is further than *sigmas* robust standard deviations (1.4826 x the median
    absolute distance) and *floor_ms*. Then fit again: one bad anchor drags the path towards
    itself, which is exactly how its honest neighbours start to look wrong, so only the worst
    goes each round. Bar 1 is never dropped -- it is the measured anchor (CLAUDE.md: "bar 1 is
    pinned exactly"). At most *most* of the anchors go: a map that would lose more than that is
    a wrong tempo or a wrong bar 1, not a few bad beats, and the rejection would only hide it.
    """
    kept = sorted(anchors, key=lambda a: a.position)
    dropped: list[Rejection] = []
    limit_count = int(most * len(kept))
    while len(kept) >= 4 and len(dropped) < limit_count:
        off = _left_out(kept, timeline, lam)
        spread = 1.4826 * float(np.median(np.abs(off[1:])))
        limit = max(sigmas * spread, floor_ms)
        worst = int(np.argmax(np.abs(off[1:]))) + 1
        if abs(off[worst]) <= limit:
            break
        gone = kept.pop(worst)
        dropped.append(Rejection(gone.bar, gone.beat, gone.at, round(float(off[worst]), 1)))
    return kept, dropped


def guess_bar_one(env: Envelope, bpm: float) -> float:
    """Where bar 1 probably is, for a song nobody has marked: the first strong onset.

    A guess and said to be one: which beat of the bar the music starts on is a musical
    question (docs/drums.md). It is used only when somebody asks for it (``rambass align --fit
    --refit-bar-one``), never by the site: on Tutti In Fila, whose drums enter at bar 7, it
    found 14.270 s against the true 0.352 s.
    """
    if not len(env.values):
        return 0.0
    level = float(np.percentile(env.values, 99))
    start = np.flatnonzero(env.values >= 0.3 * level)
    first = int(start[0]) if len(start) else 0
    # Of the peaks in the first beat after that, the strongest.
    beat = 60.0 / bpm if bpm > 0 else 0.5
    found, _value = _peak_at(env, first - 2, env.index_of(float(env.time_of(first)) + beat / 2),
                             float(env.time_of(first)), beat)
    return _sharpen(env, found) if found > 0 else float(env.time_of(first))


@dataclass
class Fit:
    """What :func:`fit_map` found, and how it decided."""

    amap: AlignMap
    beats: list[Beat] = field(default_factory=list)
    rejected: list[Rejection] = field(default_factory=list)
    bar_one_guessed: bool = False

    @property
    def from_band(self) -> int:
        return sum(1 for b in self.beats if b.heard_in == "band")


def fit_map(drums: Envelope, timeline: Timeline, *, bars: int, start_at: float | None,
            band: Envelope | None = None, lam: float = DEFAULT_LAM, source: str = "") -> Fit:
    """One anchor per beat found, the outliers rejected, bar 1 kept exactly."""
    if bars < 1:
        raise ProjectError("The song has no bars yet, so there are no beats to find. Fill in how "
                           "many bars it has.")
    guessed = start_at is None
    if guessed:
        start_at = guess_bar_one(drums, timeline.bpm)
    beats = find_beats(drums, timeline, bars=bars, start_at=float(start_at), band=band)
    anchors = [Anchor(bar=1, beat=1.0, at=float(start_at))] + [
        Anchor(bar=b.bar, beat=b.beat, at=b.at) for b in beats]
    kept, rejected = reject_outliers(anchors, timeline, lam=lam)
    gone = {(r.bar, r.beat) for r in rejected}
    amap = AlignMap(anchors=kept, source=source, detected_bpm=timeline.bpm)
    worst, mean = residual_holdout_ms(amap, timeline)
    amap.residual_max_ms, amap.residual_mean_ms = worst, mean
    amap.note = ("leave-one-out over the anchors -- the gap between them is the only thing "
                 "interpolation can get wrong")
    return Fit(amap=amap, beats=[b for b in beats if (b.bar, b.beat) not in gone],
               rejected=rejected, bar_one_guessed=guessed)


def recording_bars(timeline: Timeline, anchors: list[Anchor], seconds: float) -> int:
    """The bar a recording *seconds* long ends in, counted on from the last beat found in it.

    From that beat and not from bar 1: a take slower than its tempo has fewer bars than the
    clock alone would make of it."""
    last = max(anchors, key=lambda a: a.position)
    end = last.grid_seconds(timeline) + max(seconds - last.at, 0.0)
    return max(timeline.bars_for_duration(end - 1e-3), last.bar)


# ── lined up? ─────────────────────────────────────────────────────────────
def every_nth_beat(anchors: list[Anchor], timeline: Timeline, every: int) -> list[Anchor]:
    """Keep bar 1 and every *every*-th beat after it (``rambass align --fit --every-beats``).

    Beats are counted in each bar's own metre, as :func:`find_beats` labels them: counted with the
    first bar's, a change to 3/4 kept the wrong beats from there on."""
    if every <= 1:
        return list(anchors)
    starts, total = {}, 0
    for bar in range(1, max((a.bar for a in anchors), default=1) + 1):
        starts[bar] = total
        total += timeline.time_signature_at(bar)[0]
    return [a for a in anchors if a.position == (1, 1.0)
            or (starts.get(a.bar, 0) + int(a.beat) - 1) % every == 0]


def onset_times(env: Envelope, *, gap: float = 0.05, strength: float = 4.0) -> np.ndarray:
    """Every clear onset: a local peak this many times above the median of the second around it,
    no closer than *gap* to a stronger one."""
    values = env.values
    if len(values) < 3:
        return np.zeros(0)
    peaks = np.flatnonzero((values[1:-1] >= values[:-2]) & (values[1:-1] > values[2:])) + 1
    if not len(peaks):
        return np.zeros(0)
    # The median of a second around each peak, from a coarse grid of medians: exact enough
    # for a threshold, and no per-peak sort of half a second of frames.
    step = max(1, int(round(0.5 / env.hop)))
    blocks = [float(np.median(values[i:i + 2 * step])) for i in range(0, len(values), step)]
    floor = np.array(blocks)[np.clip((peaks - step) // step, 0, len(blocks) - 1)]
    strong = peaks[values[peaks] > strength * np.maximum(floor, 1e-6)]
    # A new sound gets louder. The ripple in a hit's own decaying tail is a peak of flux too,
    # but the level there only falls: 3 dB over the quietest of the 25 ms before is the test.
    back = max(1, int(round(0.025 / env.hop)))
    before = np.array([env.loudness[max(i - back, 0):i + 1].min() for i in strong])
    strong = strong[env.loudness[strong] - before >= RISE_DB] if len(strong) else strong
    order = strong[np.argsort(-values[strong])]
    taken: list[int] = []
    width = gap / env.hop
    occupied = np.zeros(len(values), dtype=bool)
    for index in order:
        lo, hi = int(max(index - width, 0)), int(min(index + width + 1, len(values)))
        if occupied[lo:hi].any():
            continue
        occupied[index] = True
        taken.append(int(index))
    taken.sort()
    return np.array([_sharpen(env, i) for i in taken if 0 < i < len(values) - 1])


@dataclass(frozen=True)
class LineUp:
    """How close the stretched original drums land to the new part's kick and snare."""

    count: int
    hits: int
    median_ms: float
    p90_ms: float
    signed_median_ms: float

    def to_dict(self) -> dict:
        return {"count": self.count, "hits": self.hits, "median_ms": self.median_ms,
                "p90_ms": self.p90_ms, "signed_median_ms": self.signed_median_ms}


def line_up(onsets, hits, *, window: float = 0.1) -> LineUp:
    """Each hit's nearest onset within *window* seconds; the absolute offsets' median and p90.

    Signed is onset minus hit: **positive means the original drums land after the new part**.
    A hit with no onset near it is not counted (``count`` against ``hits``): a hit the
    transcription added, or one the separation lost, says nothing about the warp.
    """
    onsets = np.sort(np.asarray(onsets, dtype=float))
    hits = np.asarray(hits, dtype=float)
    if not len(onsets) or not len(hits):
        return LineUp(0, int(len(hits)), 0.0, 0.0, 0.0)
    where = np.clip(np.searchsorted(onsets, hits), 1, len(onsets) - 1)
    left, right = onsets[where - 1], onsets[where]
    nearest = np.where(np.abs(left - hits) <= np.abs(right - hits), left, right)
    off = (nearest - hits) * 1000.0
    off = off[np.abs(off) <= window * 1000.0]
    if not len(off):
        return LineUp(0, int(len(hits)), 0.0, 0.0, 0.0)
    return LineUp(count=int(len(off)), hits=int(len(hits)),
                  median_ms=round(float(np.median(np.abs(off))), 1),
                  p90_ms=round(float(np.percentile(np.abs(off), 90)), 1),
                  signed_median_ms=round(float(np.median(off)), 1))


# ── a song: decoding, fitting, checking ──────────────────────────────────
def stem_envelope(path, *, load=None) -> Envelope:
    """Decode *path* mono at :data:`ENVELOPE_RATE` and keep only its envelope.

    The samples are let go before this returns: a six-minute stem is 32 MB here (ffmpeg hands it
    over as bytes and numpy copies them once, so 64 MB for a moment), and the envelope is half a
    megabyte. *load* is ``audio.load_mono`` when not given, looked up when called.
    """
    if load is None:
        from . import audio

        load = audio.load_mono
    samples, rate = load(path, ENVELOPE_RATE)
    env = onset_envelope(samples, rate)
    del samples
    return env


#: Said when there is no bar 1 to keep and nobody asked for a guess.
NO_BAR_ONE = ("Nobody has measured where bar 1 is in the recording yet, so its beats cannot be "
              "found. Writing out the drums from the recording measures it.")


def fit_song(song, *, keep_bar_one: bool = True, lam: float = DEFAULT_LAM, load=None) -> Fit:
    """Find this song's beats from its stems: ``rambass align --fit`` and the site's job.

    The drum stem first, the band's stem where the drums are silent. With no drum stem the whole
    recording stands in for it, as the old fit did, and nothing stands in for the band.

    Bar 1 is kept, and with none to keep this **refuses** (:data:`NO_BAR_ONE`) rather than
    guessing: :func:`guess_bar_one` put Tutti In Fila's bar 1 at 14.270 s against the true
    0.352 s, because its drums enter at bar 7, and the map it made still looked healthy (517
    anchors, 39 ms leave-one-out) -- while everything downstream reads align.yaml's bar 1 as a
    measurement. *keep_bar_one* False is the explicit request to guess (``--refit-bar-one``).
    """
    drums_path = song.stem_path("drums")
    reference = drums_path or song.source_path()
    if not reference:
        raise ProjectError("The drums of the recording are not here on their own yet. Split the "
                           "recording into instruments first.")
    band_path = song.stem_path("no_drums") if drums_path else None
    start = song.align_anchor() if keep_bar_one else None
    if keep_bar_one and start is None:
        raise ProjectError(NO_BAR_ONE)
    drums = stem_envelope(reference, load=load)
    band = stem_envelope(band_path, load=load) if band_path else None
    timeline, bars = song.timeline(), song.bars
    if not bars:
        # No length: look to the end of the recording, with room for a band that played faster
        # than its tempo. Beats past the last sample are not found, so the room costs nothing.
        rough = timeline.bars_for_duration(max(drums.duration - (start or 0.0), 0.0))
        bars = int(rough * 1.05) + 2
    found = fit_map(drums, timeline, bars=bars, start_at=start, band=band, lam=lam,
                    source=song.source_audio or reference.name)
    if not song.bars:
        found.amap.bars = recording_bars(timeline, found.amap.anchors, drums.duration)
    return found


#: Where the gauge is kept: with the warp it measured, and only valid for that warp.
CHECK = "practice/align-check.yaml"
#: What the gauge listens for in the new part: the drums that carry the beat.
CHECKED = ("kick", "snare")


def part_hits(song) -> tuple[list[float], str] | None:
    """The kick and snare of the song's best drum MIDI, in musical seconds, and its path."""
    midi = song.best_drum_midi()
    if not midi.is_file():
        return None
    from .drummap import GENERAL_MIDI, load_drum_map
    from .midiio import read_drum_midi
    from .project import Project

    try:
        drum_map = load_drum_map(song.drum_map, Project.discover(song.directory))
    except (ProjectError, OSError, ValueError):
        drum_map = GENERAL_MIDI
    performance = read_drum_midi(midi, drum_map)
    # One time a kick and a snare share is one beat to find, not two.
    times = sorted({round(hit.time, 4) for hit in performance.hits
                    if hit.instrument in CHECKED})
    return times, midi.relative_to(song.directory).as_posix()


def measure_line_up(song, warped, *, load=None) -> tuple[LineUp, str] | None:
    """How close *warped* (the stretched drum stem) lands to the new part. None without one."""
    found = part_hits(song)
    if found is None or not found[0]:
        return None
    hits, midi = found
    env = stem_envelope(warped, load=load)
    return line_up(onset_times(env), hits), midi


def save_check(song, lined: LineUp, midi: str, warped) -> Path:
    """Write :data:`CHECK`, tied to the fingerprint of the warp it measured."""
    from .provenance import fingerprint

    path = song.path(*CHECK.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    part = song.path(*midi.split("/"))
    data = {"warp": fingerprint(warped), "measured_against": midi,
            "part": fingerprint(part) if part.is_file() else "", "hits": lined.hits,
            "matched": lined.count, "median_ms": lined.median_ms, "p90_ms": lined.p90_ms,
            "signed_median_ms": lined.signed_median_ms}
    head = ("# How close the original drums, stretched onto the grid, land to the new part's\n"
            "# kick and snare. Written with the warp; positive signed_median_ms is late.\n")
    path.write_text(head + yaml.safe_dump(data, sort_keys=False), encoding="utf-8",
                    newline="\n")
    return path


def check_due(song) -> bool:
    """Is there a part to measure the stretched drums against that the gauge has not measured?

    The gauge rests on the part as well as the warp: a part written, changed or replaced by a more
    finished one after the warp is measured again, and that does not need the warp made again."""
    from .provenance import same_file

    found = part_hits(song)
    if found is None or not found[0]:
        return False
    check = load_check(song)
    if check is None:
        return True
    return (check.get("measured_against") != found[1]
            or not same_file(song.path(*found[1].split("/")), str(check.get("part", ""))))


def load_check(song) -> dict | None:
    """The gauge, or None when there is none or it measured a warp that has been made again."""
    from .provenance import same_file

    path = song.path(*CHECK.split("/"))
    warped = song.path("practice", "drums-aligned.wav")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(data, dict) or not warped.is_file():
        return None
    if not same_file(warped, str(data.get("warp", ""))):
        return None
    return data
