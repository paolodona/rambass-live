"""Where bar 1 is in a recording that holds one tempo throughout: the band's finished bases, made
from productions on a click (Diversamente Giovani). The drum rebuild does not use this -- there
bar 1 is measured by the transcription and never guessed (`beats.guess_bar_one`).

The tempo is known, so only the place of the grid has to be found, and the whole recording says
where that is. Which beat is a one is musical and cannot be heard by a machine, so what comes out
is the first beat at which anything sounds, offered for somebody to confirm.
"""

from __future__ import annotations

import numpy as np

from .beats import SILENT_DB, Envelope, onset_times

#: How much the onsets agree on one place in the beat (0 none, 1 all) before anything is said.
AGREE = 0.25
#: An onset this close to a beat of the grid is on it.
NEAR = 0.06


def find_bar_one(envelopes: list[Envelope], bpm: float) -> float | None:
    """Seconds of the first beat the band plays, or None when the recording does not say.

    *envelopes* are the instruments apart; one of the whole recording will do.
    """
    if bpm <= 0:
        return None
    beat = 60.0 / bpm
    all_times, all_strength = [], []
    for env in envelopes:
        times = onset_times(env)
        if len(times):
            at = np.clip([env.index_of(float(t)) for t in times], 0, len(env.values) - 1)
            all_times.extend(times)
            all_strength.extend(env.values[at] / max(float(np.max(env.values)), 1e-9))
    if len(all_times) < 8:
        return None
    times, strength = np.asarray(all_times, dtype=float), np.asarray(all_strength, dtype=float)
    # Placed at the half beat first, where eighths and beats agree instead of cancelling; then
    # the half that carries more weight is the beat. Not the bass alone: on ForMayGrana kick and
    # bass push half a beat ahead, and going by them put bar 1 on the "and".
    half = beat / 2
    mean = np.sum(strength * np.exp(2j * np.pi * times / half)) / np.sum(strength)
    if abs(mean) < AGREE:
        return None
    phase = (np.angle(mean) / (2 * np.pi)) % 1 * half

    def weight(grid: float) -> float:
        return float(np.sum(strength[np.abs((times - grid + beat / 2) % beat - beat / 2) <= NEAR]))

    phase = max((phase, phase + half), key=weight) % beat
    # Where the band comes in, which may be a held note that no onset marks.
    starts = []
    for env in envelopes:
        if len(env.loudness):
            level = float(np.percentile(env.loudness, 95)) + SILENT_DB
            loud = np.flatnonzero(env.loudness > max(level, -60.0))
            if len(loud):
                starts.append(float(env.time_of(int(loud[0]))))
    if not starts:
        return None
    return float(phase + np.ceil((min(starts) - NEAR - phase) / beat) * beat) % 3600.0
