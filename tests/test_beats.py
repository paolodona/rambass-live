"""Finding the beats in pure numpy (`rambass.beats`), so the site can do it without librosa.

Measured on the live server's Tutti In Fila (116.03 BPM, 147 bars) on 2026-12-23: librosa's map
had bar 1 and then nothing until bar 9 beat 2 (the drums enter at bar 7), and its bar 9 beat 2
said 466 ms behind the grid where its neighbours said 390, 361, 355, 349. These pin down what
replaced it, on signals whose truth is known.
"""

from __future__ import annotations

import tracemalloc

import numpy as np
import pytest

from rambass import beats
from rambass.align import Anchor, smooth_anchors
from rambass.timeline import Timeline

RATE = beats.ENVELOPE_RATE


def hits_at(times, seconds, *, rate=RATE, seed=1, tone=0.0, level=0.6):
    """A burst of decaying noise (a drum) -- or of a tone (the band) -- at each time."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(seconds * rate), dtype=np.float32)
    length = int(0.15 * rate)
    decay = np.exp(-np.arange(length) / (0.03 * rate))
    for at in times:
        start = int(round(at * rate))
        if start < 0 or start + length > len(out):
            continue
        if tone:
            burst = np.sin(2 * np.pi * tone * np.arange(length) / rate) * decay
        else:
            burst = rng.standard_normal(length) * decay
        out[start:start + length] += (level * burst).astype(np.float32)
    out += (1e-4 * rng.standard_normal(len(out))).astype(np.float32)
    return out


def take(timeline, bars, *, bar_one=0.5, lag=None, skip=()):
    """Where each beat of *bars* bars was played: bar 1 at *bar_one*, then *lag(grid)* late."""
    per = timeline.time_signature[0]
    out = {}
    for index in range(bars * per):
        bar, beat = index // per + 1, float(index % per + 1)
        if (bar, beat) in skip:
            continue
        grid = timeline.bar_beat_to_seconds(bar, beat)
        out[(bar, beat)] = bar_one + grid + (lag(grid) if lag else 0.0)
    return out


def test_a_hit_is_found_where_it_starts_not_where_its_frame_is():
    """ONSET_POINT: stamping each frame at its middle reported every hit 8 ms early."""
    truth = [1.0 + 0.7 * k + 0.0123 * k for k in range(10)]
    env = beats.onset_envelope(hits_at(truth, 10.0), RATE)
    found = beats.onset_times(env)
    assert len(found) == len(truth)
    assert np.max(np.abs(found - np.array(truth))) * 1000 < 2.0


def test_the_beats_follow_a_band_that_drifts():
    """Manlio drifts -88..+258 ms across the song: the search has to move with it."""
    timeline = Timeline(bpm=120.0)
    bars = 32
    drift = take(timeline, bars, lag=lambda g: 0.25 * g / 64.0 - 0.05)  # 300 ms over the song
    env = beats.onset_envelope(hits_at(drift.values(), 70.0), RATE)
    fit = beats.fit_map(env, timeline, bars=bars, start_at=drift[(1, 1.0)])
    assert len(fit.amap.anchors) == bars * 4
    errors = [abs(a.at - drift[a.position]) * 1000 for a in fit.amap.anchors]
    assert max(errors) < 3.0
    assert not fit.rejected


def test_bar_one_is_kept_exactly():
    timeline = Timeline(bpm=120.0)
    played = take(timeline, 8)
    env = beats.onset_envelope(hits_at(played.values(), 20.0), RATE)
    fit = beats.fit_map(env, timeline, bars=8, start_at=0.512345)
    first = min(fit.amap.anchors, key=lambda a: a.position)
    assert (first.position, first.at) == ((1, 1.0), 0.512345)
    assert not fit.bar_one_guessed


def test_where_the_drums_are_silent_the_band_gives_the_beats():
    """Tutti In Fila: the drums enter at bar 7, and the map had nothing before bar 9."""
    timeline = Timeline(bpm=116.03)
    played = take(timeline, 16, lag=lambda g: 0.03 * np.sin(g / 5))
    drums = {p: at for p, at in played.items() if p[0] >= 7}
    drum_env = beats.onset_envelope(hits_at(drums.values(), 40.0), RATE)
    band_env = beats.onset_envelope(hits_at(played.values(), 40.0, tone=220.0, seed=2), RATE)
    fit = beats.fit_map(drum_env, timeline, bars=16, start_at=played[(1, 1.0)], band=band_env)
    intro = [b for b in fit.beats if b.bar < 7]
    assert len(intro) == 6 * 4 - 1  # every beat but bar 1, which is the measured one
    assert {b.heard_in for b in intro} == {"band"}
    assert {b.heard_in for b in fit.beats if b.bar >= 8} == {"drums"}
    assert max(abs(b.at - played[(b.bar, b.beat)]) for b in fit.beats) * 1000 < 3.0


def test_without_a_band_a_silent_intro_has_no_anchors_rather_than_guessed_ones():
    timeline = Timeline(bpm=120.0)
    played = take(timeline, 12)
    drums = [at for p, at in played.items() if p[0] >= 5]
    env = beats.onset_envelope(hits_at(drums, 30.0), RATE)
    fit = beats.fit_map(env, timeline, bars=12, start_at=played[(1, 1.0)])
    assert [a.position for a in fit.amap.anchors if a.bar < 5] == [(1, 1.0)]


def test_one_displaced_beat_is_rejected_not_followed():
    """The server's bar 9 beat 2: one hit 80 ms late among neighbours that agree. Followed, it
    dragged the smoothed intro ~100 ms early."""
    timeline = Timeline(bpm=116.03)
    played = take(timeline, 16, bar_one=0.352, lag=lambda g: 0.0)
    moved = dict(played)
    moved[(9, 2.0)] = played[(9, 2.0)] + 0.08
    env = beats.onset_envelope(hits_at(moved.values(), 40.0), RATE)
    fit = beats.fit_map(env, timeline, bars=16, start_at=played[(1, 1.0)])
    assert [(r.bar, r.beat) for r in fit.rejected] == [(9, 2.0)]
    assert (9, 2.0) not in {a.position for a in fit.amap.anchors}
    path = {a.position: a.at for a in smooth_anchors(fit.amap.anchors, timeline)}
    assert abs(path[(9, 3.0)] - played[(9, 3.0)]) * 1000 < 5.0


def test_the_anchor_the_server_measured_is_rejected_by_the_smooth_path():
    """librosa's own numbers: bar 1, eight bars of nothing, then 466 at bar 9 beat 2 and 390,
    361, 355, 349 ... ms. Next to the gap the path bends to the outlier: 35 ms off the path fitted
    through it, which the plain residual let stay, and 78 ms off the path fitted without it."""
    timeline = Timeline(bpm=116.03)
    offsets = [466, 390, 361, 355, 349, 366, 336, 330, 324, 317, 311, 328, 321, 315, 309, 326,
               320, 337, 331, 347, 341, 358, 329, 346, 363, 356, 374]
    per = 4
    anchors = [Anchor(1, 0.352)]
    for k, ms in enumerate(offsets):
        index = 8 * per + 1 + k  # bar 9 beat 2 onwards
        bar, beat = index // per + 1, float(index % per + 1)
        anchors.append(Anchor(bar, timeline.bar_beat_to_seconds(bar, beat) + ms / 1000, beat))
    kept, dropped = beats.reject_outliers(anchors, timeline)
    assert [(r.bar, r.beat) for r in dropped] == [(9, 2.0)]
    assert kept[0] == anchors[0]


def test_rejection_never_drops_bar_one_and_stops_at_the_drummers_own_timing():
    """REJECT_FLOOR_MS: the per-anchor noise measured on Manlio is sd 18 ms. Honest scatter of
    that size is the groove (CLAUDE.md), not an outlier."""
    timeline = Timeline(bpm=60.0)
    rng = np.random.default_rng(4)
    anchors = [Anchor(1, 0.700)] + [
        Anchor(1 + k // 4, 0.692 + k + float(rng.normal(0, 0.008)), float(k % 4 + 1))
        for k in range(1, 120)]
    kept, dropped = beats.reject_outliers(anchors, timeline)
    assert kept[0].at == 0.700
    assert dropped == []


def test_a_song_nobody_marked_gets_bar_one_at_its_first_hit():
    timeline = Timeline(bpm=120.0)
    played = take(timeline, 8, bar_one=2.345)
    env = beats.onset_envelope(hits_at(played.values(), 25.0), RATE)
    fit = beats.fit_map(env, timeline, bars=8, start_at=None)
    assert fit.bar_one_guessed
    assert abs(fit.amap.offset - 2.345) * 1000 < 3.0


def test_the_gauge_reports_count_median_p90_and_which_way():
    hits = np.arange(1, 101) * 0.5
    off = np.concatenate([np.full(50, 0.010), np.full(40, -0.020), np.full(10, 0.040)])
    lined = beats.line_up(hits + off, hits)
    assert (lined.count, lined.hits) == (100, 100)
    assert (lined.median_ms, lined.p90_ms) == (pytest.approx(15.0), pytest.approx(22.0, abs=0.5))
    assert lined.signed_median_ms == pytest.approx(0.0, abs=10.1)
    late = beats.line_up(hits + 0.030, hits)
    assert late.signed_median_ms == pytest.approx(30.0)  # positive: the original lands after


def test_a_hit_with_nothing_near_it_is_not_counted():
    lined = beats.line_up([1.0, 2.0], [1.005, 2.004, 3.0], window=0.1)
    assert (lined.count, lined.hits) == (2, 3)
    assert beats.line_up([], [1.0]).count == 0


def test_finding_the_beats_of_six_minutes_fits_in_little_memory():
    """The site runs in a 768 MB container. Measured: the envelope of a six-minute stem at
    22.05 kHz adds well under 40 MB to the 32 MB the stem itself takes."""
    timeline = Timeline(bpm=116.03)
    seconds = 360.0
    samples = hits_at(np.arange(0.5, seconds - 1, 60 / 116.03), seconds)
    tracemalloc.start()
    try:
        env = beats.onset_envelope(samples, RATE)
        beats.fit_map(env, timeline, bars=170, start_at=0.5)
        _now, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 40 * 1024 * 1024


# ── the review of af82148 ─────────────────────────────────────────────────
def _dense_reference(grid, at, lam):
    """The smoothing system written out in full, bar 1 pinned: what the banded code must equal."""
    n = len(grid)
    penalty = np.zeros((n - 2, n))
    for i in range(n - 2):
        left, right = grid[i + 1] - grid[i], grid[i + 2] - grid[i + 1]
        span = left + right
        penalty[i, i:i + 3] = (2.0 / (left * span), -2.0 / (left * right), 2.0 / (right * span))
        penalty[i] *= np.sqrt(span / 2.0)
    system = np.eye(n) + lam * penalty.T @ penalty
    inverse = np.linalg.inv(system[1:, 1:])
    fitted = inverse @ (at[1:] - system[1:, 0] * at[0])
    return fitted, np.diag(inverse)


def _uneven_anchors(count, seed=4):
    rng = np.random.default_rng(seed)
    positions = sorted(rng.choice(np.arange(1, count * 2), size=count - 1, replace=False))
    anchors = [Anchor(bar=1, beat=1.0, at=0.4)]
    for k in positions:
        anchors.append(Anchor(bar=1 + int(k) // 4, beat=float(int(k) % 4 + 1),
                              at=0.4 + 0.5 * int(k) + float(rng.normal(0, 0.02))))
    return anchors


def test_the_banded_smoothing_is_the_dense_one():
    """The system is pentadiagonal, so it is solved banded: the dense inverse cost O(N^3) per
    rejected anchor and ran 150x slower under multi-threaded OpenBLAS. Same numbers, though."""
    timeline = Timeline(bpm=120.0)
    anchors = _uneven_anchors(200)
    grid = np.array([a.grid_seconds(timeline) for a in anchors])
    at = np.array([a.at for a in anchors])
    fitted, leverage = _dense_reference(grid, at, 1.0)
    smoothed = smooth_anchors(anchors, timeline, lam=1.0)
    assert smoothed[0].at == anchors[0].at
    assert np.allclose([a.at for a in smoothed[1:]], fitted, atol=1e-9)
    left = beats._left_out(anchors, timeline, 1.0)
    expected = (at[1:] - fitted) / (1.0 - np.clip(leverage, 0.0, 0.999)) * 1000.0
    assert left[0] == 0.0
    assert np.allclose(left[1:], expected, atol=1e-6)


def test_rejecting_outliers_in_a_long_song_takes_moments():
    """Measured on the review: 1800 beats with 5% outliers took 101 s single-threaded and 225 s
    with default threading on the dense inverse, on the site's one light-job thread."""
    import time

    timeline = Timeline(bpm=120.0)
    rng = np.random.default_rng(9)
    anchors = [Anchor(bar=1, beat=1.0, at=0.5)]
    for k in range(1, 1500):
        off = float(rng.normal(0, 0.015))
        if k % 20 == 7:
            off += float(rng.choice([-1, 1])) * 0.12
        anchors.append(Anchor(bar=1 + k // 4, beat=float(k % 4 + 1), at=0.5 + 0.5 * k + off))
    began = time.perf_counter()
    kept, dropped = beats.reject_outliers(anchors, timeline)
    took = time.perf_counter() - began
    assert took < 5.0
    assert len(dropped) >= 70 and all(abs(r.off_ms) > 30 for r in dropped)
    assert kept[0].at == 0.5


def test_a_change_of_metre_labels_every_beat_by_its_own_bar():
    """Bar and beat come from the bar's own time signature, not the song's first one."""
    from rambass.timeline import TempoChange

    timeline = Timeline(bpm=120.0, changes=[TempoChange(bar=3, time_signature=(3, 4))])
    truth = {}
    for bar in range(1, 7):
        for beat in range(1, timeline.time_signature_at(bar)[0] + 1):
            truth[(bar, float(beat))] = 0.5 + timeline.bar_beat_to_seconds(bar, float(beat))
    env = beats.onset_envelope(hits_at(truth.values(), 15.0), RATE)
    found = beats.find_beats(env, timeline, bars=6, start_at=0.5)
    assert {(b.bar, b.beat) for b in found} == set(truth) - {(1, 1.0)}
    assert max(abs(b.at - truth[(b.bar, b.beat)]) for b in found) * 1000 < 3.0


def test_thinning_counts_beats_in_each_bars_own_metre():
    """`rambass align --fit --every-beats` counted beats with the first bar's metre, so after a
    change to 3/4 it kept the wrong ones (review of 0d4b6b3)."""
    from rambass.timeline import TempoChange

    timeline = Timeline(bpm=120.0, changes=[TempoChange(bar=3, time_signature=(3, 4))])
    every = [Anchor(bar, at=0.0, beat=float(beat)) for bar in range(1, 6)
             for beat in range(1, timeline.time_signature_at(bar)[0] + 1)]
    kept = beats.every_nth_beat(every, timeline, 2)
    # Bars 1-2 are 4/4 (beats 0-7), bars 3-5 are 3/4 (beats 8-16): every second one of those.
    assert [(a.bar, a.beat) for a in kept] == [
        (1, 1.0), (1, 3.0), (2, 1.0), (2, 3.0), (3, 1.0), (3, 3.0), (4, 2.0), (5, 1.0), (5, 3.0)]
    assert beats.every_nth_beat(every, timeline, 1) == every


class _Unmarked:
    """A song with stems and no bar 1 anywhere."""

    source_audio = "take.wav"
    bars = 8

    def __init__(self, folder, start=None):
        self.folder, self.start = folder, start

    def stem_path(self, name):
        return self.folder / f"{name}.wav"

    def source_path(self):
        return None

    def align_anchor(self):
        return self.start

    def timeline(self):
        return Timeline(bpm=120.0)

    def total_bars(self):
        return 8


def test_with_no_bar_one_the_fit_refuses_rather_than_guessing(tmp_path):
    """Measured on the review: the guess put Tutti In Fila's bar 1 at 14.270 s against the true
    0.352 s (the drums enter at bar 7), and the map still looked healthy. Bar 1 is a
    measurement; the fit guesses it only when asked to."""
    played = take(Timeline(bpm=120.0), 8, bar_one=2.345)
    samples = hits_at(played.values(), 25.0)

    def load(_path, _rate):
        return samples, RATE

    with pytest.raises(beats.ProjectError, match="bar 1"):
        beats.fit_song(_Unmarked(tmp_path), load=load)
    asked = beats.fit_song(_Unmarked(tmp_path), keep_bar_one=False, load=load)
    assert asked.bar_one_guessed
    kept = beats.fit_song(_Unmarked(tmp_path, start=2.345), load=load)
    assert not kept.bar_one_guessed and kept.amap.offset == 2.345


# ── the closing fill of Manlio (review of d88bff0) ────────────────────────
def _rallentando_into_a_fill(*, bars=12, fill_from=11, step_ms=25.0, off_level=0.5):
    """60 BPM, steady, then from bar *fill_from* every beat *step_ms* later than the one before
    (a rallentando into the stop) under a sextuplet fill whose notes off the beat are a little
    quieter than the ones on it -- Manlio's last two bars, where the kit envelope reads 260, 253,
    301 on the beat against 214, 226, 229 a sextuplet before it."""
    timeline = Timeline(bpm=60.0)
    lag = {}
    late = 0.0
    for index in range(bars * 4):
        bar = index // 4 + 1
        if bar >= fill_from:
            late += step_ms / 1000.0
        lag[index] = late
    played = take(timeline, bars, bar_one=0.7, lag=lambda g: lag[int(round(g))])
    on_beat = list(played.values())
    fill = []
    for (bar, _beat), at in played.items():
        if bar >= fill_from:
            fill.extend(at + k * (1.0 + step_ms / 1000.0) / 6 for k in range(1, 6))
    samples = (hits_at(on_beat, bars * 4 + 3.0, level=0.6)
               + hits_at(fill, bars * 4 + 3.0, level=0.6 * off_level, seed=3))
    return timeline, played, beats.onset_envelope(samples, RATE)


def test_a_rallentando_into_a_fill_keeps_to_the_beat_not_the_sextuplet_before_it():
    """Manlio's bars 77-78 at 60 BPM: the band slows into the stop by 20-40 ms a beat under a
    sextuplet fill. The search is centred on the median offset of the last eight beats, which
    lags a rallentando by half a dozen beats' worth of slowing, and its preference for the
    centre then took the quieter note one sextuplet *before* each beat: 77.4 at 307.640 instead
    of 307.795, 78.1 at 308.656 instead of 308.837, 78.2 at 309.647 instead of the final accent at
    309.823 -- and placed by that map, the accent landed on 78.2.333."""
    timeline, played, env = _rallentando_into_a_fill()
    fit = beats.fit_map(env, timeline, bars=12, start_at=played[(1, 1.0)])
    found = {a.position: a.at for a in fit.amap.anchors}
    for position in [(bar, float(beat)) for bar in (11, 12) for beat in range(1, 5)]:
        assert position in found, position
        assert abs(found[position] - played[position]) * 1000 < 5.0, position


def test_one_late_beat_does_not_pull_the_next_one_off_its_beat():
    """The second centre is the beat just found, and one odd beat must not lead the search off:
    the steady passage around it keeps the median, and the next beat is still the one on time."""
    timeline = Timeline(bpm=60.0)
    played = take(timeline, 8, bar_one=0.7)
    moved = dict(played)
    moved[(4, 2.0)] = played[(4, 2.0)] + 0.09
    fill = [at + k / 6 for (bar, _b), at in played.items() if bar in (4, 5) for k in range(1, 6)]
    samples = hits_at(moved.values(), 36.0) + hits_at(fill, 36.0, level=0.3, seed=3)
    fit = beats.fit_map(beats.onset_envelope(samples, RATE), timeline, bars=8,
                        start_at=played[(1, 1.0)])
    found = {a.position: a.at for a in fit.amap.anchors}
    for position in [(4, 3.0), (4, 4.0), (5, 1.0)]:
        assert abs(found[position] - played[position]) * 1000 < 5.0, position
