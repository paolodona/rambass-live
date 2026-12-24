"""The transcribed hits go on the grid through the beat map the warp uses.

Until 2026-12-24 `transcribe_parts` placed hits with an estimate of its own: bar 1 out of
`practice/align.yaml`, then `dewander` (the band's pulse measured over 10 s windows, mean
removed), `best_anchor_shift` and `parity_advice`. That is a second, independent reading of where
the grid sits in the recording, and it disagreed with the map the warp stretches the original by
-- a steady ~40 ms on Tutti In Fila -- so the stretched original and the new part could not both
be right. Now, when the map is usable, a hit heard at a moment of the recording goes to the grid
position the warp puts that moment at: exactly the inverse of the warp's own clock.

All pure: no librosa, no audio file. The real numbers are in docs/transcription-lessons.md.
"""

from __future__ import annotations

import numpy as np
import pytest

from rambass import transcribe
from rambass.align import (
    AlignMap,
    Anchor,
    _source_clock,
    smooth_anchors,
    warp_plan,
)
from rambass.midiio import Hit
from rambass.placement import grid_clock
from rambass.timeline import Timeline
from rambass.transcribe import (
    Heard,
    TranscriptionReport,
    best_anchor_shift,
    clean_merged_hits,
    dewander,
    load_heard,
    parity_advice,
    place_heard,
    save_heard,
)

BPM = 100.0
BEAT = 60.0 / BPM
BARS = 24
TIMELINE = Timeline(bpm=BPM)


def drifting_map(*, at=0.5, lag=0.0, wobble=0.030, bars=BARS) -> AlignMap:
    """An anchor on every beat: bar 1 at *at*, then a slow drift of up to *wobble* seconds and a
    constant *lag* -- the band behind the beat by that much from beat 2 on."""
    anchors = [Anchor(bar=1, beat=1.0, at=at)]
    for k in range(1, bars * 4):
        grid = k * BEAT
        drift = wobble * np.sin(grid / 9.0)
        anchors.append(Anchor(bar=1 + k // 4, beat=1.0 + k % 4,
                              at=at + grid + lag + drift))
    return AlignMap(anchors=anchors)


# ── the clock ────────────────────────────────────────────────────────────
def test_a_moment_on_a_beat_of_the_warp_lands_on_that_beat_of_the_grid():
    """The warp's clock (grid -> recording) and this one (recording -> grid) are one map: every
    smoothed anchor, which is a segment edge of the warp, comes back to its grid position."""
    amap = drifting_map()
    clock = grid_clock(amap, TIMELINE, bars=BARS)
    assert clock is not None
    for anchor in smooth_anchors(amap.anchors, TIMELINE):
        assert clock(anchor.at) == pytest.approx(anchor.grid_seconds(TIMELINE), abs=1e-9)


def test_the_clock_is_the_inverse_of_the_warps_everywhere():
    amap = drifting_map(wobble=0.06)
    warp = _source_clock(warp_plan(amap, TIMELINE, bars=BARS))
    clock = grid_clock(amap, TIMELINE, bars=BARS)
    # Before bar 1 (a count-in, a sung intro), inside, and past the end of the song.
    for grid in np.linspace(-3.0, (BARS + 2) * 4 * BEAT, 157):
        assert clock(warp(float(grid))) == pytest.approx(grid, abs=1e-9)


def test_the_clock_takes_many_moments_at_once():
    amap = drifting_map()
    clock = grid_clock(amap, TIMELINE, bars=BARS)
    moments = np.array([0.2, 0.5, 3.3, 40.0])
    assert np.allclose(clock(moments), [clock(float(m)) for m in moments])


def test_a_map_that_cannot_place_hits_gives_no_clock():
    """No map, bar 1 alone, a handful of anchors, or one the warp refuses: the old placement."""
    assert grid_clock(AlignMap(), TIMELINE, bars=BARS) is None
    assert grid_clock(AlignMap(anchors=[Anchor(1, 0.5)]), TIMELINE, bars=BARS) is None
    sparse = AlignMap(anchors=[Anchor(1, 0.5), Anchor(9, 0.5 + 32 * BEAT),
                               Anchor(17, 0.5 + 64 * BEAT)])
    assert grid_clock(sparse, TIMELINE, bars=BARS) is None
    broken = drifting_map()
    broken.anchors[40] = Anchor(broken.anchors[40].bar, broken.anchors[40].at + 2.0,
                                broken.anchors[40].beat)
    assert grid_clock(broken, TIMELINE, bars=BARS) is None


# ── placing ──────────────────────────────────────────────────────────────
def heard_on_beats(amap: AlignMap, *, instruments=("kick", "snare")) -> list[Hit]:
    """A hit on every beat of the recording, where the warp puts that beat."""
    warp = _source_clock(warp_plan(amap, TIMELINE, bars=BARS))
    return [Hit(instruments[k % len(instruments)], warp(k * BEAT), 100)
            for k in range(BARS * 4)]


def test_a_hit_on_a_beat_of_the_recording_lands_exactly_on_that_grid_slot():
    amap = drifting_map(wobble=0.05)
    clock = grid_clock(amap, TIMELINE, bars=BARS)
    hits, report = place_heard(heard_on_beats(amap), TIMELINE, clock=clock, offset=amap.offset)
    times = sorted(hit.time for hit in hits)
    assert times == pytest.approx([k * BEAT for k in range(BARS * 4)], abs=1e-9)
    assert report.placed_by_map == len(amap.anchors)
    # Nothing of the old estimate is applied on top of the map.
    assert report.anchor_shift_ms == 0.0 and report.parity_shift_ms == 0.0
    assert report.followed_ms == 0.0


def test_a_constant_lag_is_translated_not_quantised_to_the_wrong_slot():
    """A drummer 90 ms behind the beat for the whole song, on a 16th grid of 150 ms: the old
    route would need its anchor shift to find that, and 90 ms is past half a 16th, so the nearest
    16th is the wrong one. Through the map the lag is part of where the beat *is*."""
    amap = drifting_map(lag=0.090, wobble=0.0)
    clock = grid_clock(amap, TIMELINE, bars=BARS)
    heard = heard_on_beats(amap)
    hits, _report = place_heard(heard, TIMELINE, clock=clock, offset=amap.offset)
    sixteenth = BEAT / 4
    slots = sorted(round(hit.time / sixteenth) for hit in hits)
    assert slots[1:] == [4 * k for k in range(1, BARS * 4)]


def test_without_a_clock_the_placement_is_the_old_one_step_for_step():
    """The fallback is today's path unchanged: dewander, bar 1, the nudge, the parity check, and
    the merged clean-up, in that order."""
    rng = np.random.default_rng(7)
    offset = 0.41
    heard = []
    for k in range(200):
        instrument = ("kick", "hihat_closed", "snare", "hihat_closed")[k % 4]
        heard.append(Hit(instrument, offset + k * BEAT / 2 + 0.017 + rng.normal(0, 0.004),
                         int(rng.integers(60, 120))))
    wander = [(5.0, 12.0), (25.0, -8.0), (45.0, 20.0)]

    hits, report = place_heard(heard, TIMELINE, offset=offset, wander=wander, merged=True,
                               subdivision=4)

    moved = dewander([h.time for h in heard], wander) - offset
    expected = [Hit(h.instrument, float(t), h.velocity) for h, t in zip(heard, moved, strict=True)]
    shift = best_anchor_shift([h.time for h in expected], BEAT / 4)
    expected = [Hit(h.instrument, h.time + shift, h.velocity) for h in expected]
    parity, _advice = parity_advice(expected, BEAT)
    expected = [Hit(h.instrument, h.time + parity, h.velocity) for h in expected]
    expected, _notes = clean_merged_hits(expected, TIMELINE, subdivision=4)
    assert hits == expected
    assert report.anchor_shift_ms == pytest.approx(shift * 1000.0)
    assert report.followed_ms == 20.0


def test_the_merged_clean_up_runs_on_placed_hits_either_way():
    """`clean_merged_hits` reasons about grid slots (`resolve_collisions`), so it runs after the
    placement, through the map as much as without it."""
    amap = drifting_map()
    clock = grid_clock(amap, TIMELINE, bars=BARS)
    heard = heard_on_beats(amap) + [Hit("crash", amap.anchors[8].at + 0.004, 110)]
    _hits, report = place_heard(heard, TIMELINE, clock=clock, offset=amap.offset, merged=True)
    assert "dropped" in report.collision_report


# ── the parts path keeps detection evidence on the recording's clock ─────
def test_side_sticks_are_judged_where_the_detector_fired_and_placed_by_the_attack(
        tmp_path, monkeypatch):
    """`sidestick_evidence` cuts the kit, snare and hat audio at each hit, at the moment the
    detector fired -- what its constants were measured against, map or no map. What the map
    places is the *attack* (`report.heard`), which sits :data:`~rambass.transcribe.ATTACK_LEAD`
    later; and the side-stick names carry over to it."""
    amap = drifting_map(lag=0.05)
    clock = grid_clock(amap, TIMELINE, bars=BARS)
    fired = [Hit("snare", amap.anchors[k].at - 0.03, 100) for k in (1, 3, 5, 7)]
    attacks = [Hit("snare", amap.anchors[k].at, 100) for k in (1, 3, 5, 7)]
    seen = {}

    def per_part(path, *, offset, **_kwargs):
        from rambass.midiio import DrumPerformance

        snare = "snare" in str(path)
        hits = [Hit(h.instrument, h.time - offset, h.velocity) for h in fired] if snare else []
        report = TranscriptionReport(duration=60.0, heard=list(attacks) if snare else [])
        return DrumPerformance(hits, TIMELINE), report

    def evidence(hits, *, offset, **_kwargs):
        seen["moments"] = [h.time + offset for h in hits]
        return [(0.1, -20.0)] * len(hits)

    monkeypatch.setattr(transcribe, "transcribe_drums", per_part)
    monkeypatch.setattr(transcribe, "sidestick_evidence", evidence)
    monkeypatch.setattr(transcribe, "load_mono", lambda path, rate: (np.zeros(10), rate))
    performance, reports = transcribe.transcribe_parts(
        {"snare": tmp_path / "snare.wav", "hihat": tmp_path / "hihat.wav"},
        timeline=TIMELINE, offset=amap.offset, kit_mix=tmp_path / "kit.wav", clock=clock)
    assert seen["moments"] == pytest.approx([h.time for h in fired])
    assert {h.instrument for h in performance.hits} == {"sidestick"}
    assert sorted(h.time for h in performance.hits) == pytest.approx(
        [float(clock(h.time)) for h in attacks])
    # What was heard is kept on the recording's clock, side-sticks named, for the server.
    assert [h.time for h in reports["kit"].heard] == pytest.approx([h.time for h in attacks])
    assert {h.instrument for h in reports["kit"].heard} == {"sidestick"}


# ── the attack, not the frame ────────────────────────────────────────────
def clicks(times, *, rate=22050, seconds=12.0, rng=None):
    rng = rng or np.random.default_rng(11)
    out = rng.standard_normal(int(seconds * rate)).astype(np.float32) * 1e-4
    n = int(0.06 * rate)
    burst = rng.standard_normal(n).astype(np.float32) * np.exp(-np.arange(n) / (0.01 * rate))
    for t in times:
        start = int(round(t * rate))
        out[start:start + n] += burst
    return out


def test_the_lead_is_where_a_centred_frame_hears_an_attack():
    """The transcriber's flux is a 2048-sample STFT stamped at the frame's **centre**, and a
    log-flux frame hears an attack as it enters the window, which `rambass.beats` measured at
    :data:`~rambass.beats.ONSET_POINT` of the frame. So a detection is early by (0.84 - 0.5) of
    2048 samples at 22.05 kHz: 31.6 ms. Measured on the real part stems against the map's own
    onset detector, before this existed: kick 32.3 ms (Manlio) and 29.0 ms (Tutti In Fila),
    snare 28.6 / 29.4, hi-hat 29.9 / 25.1 -- every instrument, both songs. It is the gap the
    old placement's anchor nudge kept absorbing (+27 ms on Manlio, +24 on Tutti In Fila)."""
    from rambass.beats import ONSET_POINT

    assert transcribe.ATTACK_LEAD == pytest.approx((ONSET_POINT - 0.5) * 2048 / 22050)
    assert transcribe.ATTACK_LEAD * 1000 == pytest.approx(31.6, abs=0.1)


def test_a_detection_is_moved_to_the_attack_the_map_would_hear():
    """Frame times jitter by a hop (11.6 ms) around the lead; the attack is found on the map's
    own onset envelope of the same stem, so the hit and the map's beat are one measurement."""
    from rambass.beats import onset_envelope
    from rambass.placement import attacks

    rng = np.random.default_rng(4)
    truth = np.arange(0.5, 11.0, 0.37)
    env = onset_envelope(clicks(truth, rng=rng), 22050)
    fired = truth - transcribe.ATTACK_LEAD + rng.uniform(-0.008, 0.008, len(truth))
    found = attacks(env, fired, lead=transcribe.ATTACK_LEAD, search=transcribe.ATTACK_SEARCH)
    assert np.max(np.abs(found - truth)) < 0.004


def test_with_nothing_to_find_the_attack_is_the_lead_alone():
    from rambass.beats import onset_envelope
    from rambass.placement import attacks

    env = onset_envelope(np.zeros(22050 * 3, dtype=np.float32), 22050)
    assert attacks(env, [1.0], lead=0.03, search=0.02) == pytest.approx([1.03])


# ── what was heard, kept ─────────────────────────────────────────────────
def test_what_was_heard_round_trips_through_its_file(tmp_path):
    heard = Heard(hits=[Hit("kick", 0.6923456, 101), Hit("sidestick", 12.25, 45)],
                  merged=True, offset=0.692)
    path = tmp_path / "midi" / "drums-detected.yaml"
    save_heard(path, heard)
    back = load_heard(path)
    assert back.merged and back.offset == pytest.approx(0.692)
    assert [(h.instrument, h.velocity) for h in back.hits] == [("kick", 101), ("sidestick", 45)]
    assert back.hits[0].time == pytest.approx(0.6923456, abs=1e-6)
    assert b"\r\n" not in path.read_bytes()


def test_a_missing_or_broken_file_of_what_was_heard_is_none(tmp_path):
    assert load_heard(tmp_path / "nope.yaml") is None
    broken = tmp_path / "broken.yaml"
    broken.write_text("hits: [[kick]]\n", encoding="utf-8")
    assert load_heard(broken) is None
