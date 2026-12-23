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
