"""Finding bar 1 in a recording that is on a fixed tempo (`rambass.bar_one`)."""

from __future__ import annotations

import numpy as np
import pytest

from rambass.bar_one import find_bar_one
from rambass.beats import onset_envelope

RATE = 22050


def hits(times, loud=0.8, seconds=30.0, seed=1):
    out = np.zeros(int(seconds * RATE), dtype=np.float32)
    noise = np.random.default_rng(seed).uniform(-1, 1, 1500).astype(np.float32)
    burst = noise * np.exp(-np.arange(1500) / 250).astype(np.float32)
    for at in times:
        start = int(at * RATE)
        out[start:start + 1500] += loud * burst[: len(out) - start]
    return out


BEAT = 60 / 112


def band(first=1.96, beats=48, offbeats=False):
    on = [first + i * BEAT for i in range(beats)]
    off = [at + BEAT / 2 for at in on] if offbeats else []
    drums = onset_envelope(hits(on) + hits(off, 0.3), RATE)
    bass = onset_envelope(hits(on[::2], 0.5, seed=2), RATE)
    return drums, bass


def test_bar_one_is_the_first_beat_of_the_band():
    drums, bass = band()
    assert find_bar_one([drums, bass], 112) == pytest.approx(1.96, abs=0.03)


def test_a_drum_pickup_off_the_beat_is_not_bar_one():
    """ForMayGrana: the drums come in an eighth before the band does."""
    on = [1.96 + i * BEAT for i in range(48)]
    drums = onset_envelope(hits([1.96 - BEAT / 2, *on]), RATE)
    bass = onset_envelope(hits(on, 0.5, seed=2), RATE)
    assert find_bar_one([drums, bass], 112) == pytest.approx(1.96, abs=0.03)


def test_eighths_between_the_beats_do_not_move_the_grid_half_a_beat():
    drums, bass = band(offbeats=True)
    assert find_bar_one([drums, bass], 112) == pytest.approx(1.96, abs=0.03)


def test_pushed_kick_and_bass_do_not_move_the_beat():
    """ForMayGrana, marked by ear at 0.08 s: the band sounds from the start, snare and hats are on
    the beats from 2.22 s, and kick and bass push half a beat ahead of them."""
    on = [0.08 + i * BEAT for i in range(4, 52)]
    pushes = [on[0] + i * 4 * BEAT - BEAT / 2 for i in range(12)]
    held = np.zeros(int(30 * RATE), dtype=np.float32)
    held[int(0.02 * RATE):int(2 * RATE)] = 0.2 * np.sin(
        2 * np.pi * 220 * np.arange(int(0.02 * RATE), int(2 * RATE)) / RATE)
    drums = onset_envelope(hits(on) + hits(pushes, 0.9, seed=4), RATE)
    bass = onset_envelope(hits(pushes, 0.9, seed=2), RATE)
    other = onset_envelope(held, RATE)
    assert find_bar_one([drums, bass, other], 112) == pytest.approx(0.08, abs=0.03)


def test_nothing_is_said_about_a_recording_that_is_not_on_this_tempo():
    rng = np.random.default_rng(3)
    drums = onset_envelope(hits(sorted(rng.uniform(1, 28, 60))), RATE)
    assert find_bar_one([drums], 112) is None
    assert find_bar_one([onset_envelope(np.zeros(RATE * 5, dtype=np.float32), RATE)], 112) is None
