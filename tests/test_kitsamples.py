"""One-shots of the studio kit for the site's drum grid (`rambass.kitsamples`)."""

from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")

from rambass import kitsamples as ks  # noqa: E402

RATE = 1000


def fake_audio(slots, level=lambda drum, velocity: velocity / 127, ring=0.3):
    """A stereo render where every slot holds a burst of `ring` seconds at `level`."""
    audio = np.zeros((2, int((slots[-1].at + 12) * RATE)), dtype=np.float32)
    for slot in slots:
        start = int(round(slot.at * RATE))
        audio[:, start:start + int(ring * RATE)] = level(slot.drum, slot.velocity)
    return audio


def test_every_drum_of_the_grid_is_asked_for_at_every_strength():
    slots = ks.plan()
    from rambass.drummap import CANONICAL
    assert {s.drum for s in slots} == set(CANONICAL)
    assert [s.velocity for s in slots if s.drum == "kick"] == list(ks.VELOCITIES)
    assert all(b.at > a.at for a, b in zip(slots, slots[1:], strict=False))


def test_a_cymbal_is_left_to_die_before_the_next_hit():
    # Measured on the band's kit: the ride is still -50 dB under itself 8 seconds later.
    slots = ks.plan()
    for before, after in zip(slots, slots[1:], strict=False):
        cymbal = before.drum.startswith(("ride", "crash", "splash", "china"))
        if cymbal and "choke" not in before.drum:
            assert after.at - before.at >= 9


def test_the_kit_keeps_its_own_balance():
    slots = ks.plan(["kick", "splash"])
    audio = fake_audio(slots, level=lambda drum, v: (0.5 if drum == "kick" else 0.02) * v / 127)
    sounds, manifest = ks.shape(audio, slots, RATE)
    top = {d: np.abs(sounds[layers[-1]["file"]]).max() for d, layers in manifest["drums"].items()}
    assert top["kick"] == pytest.approx(0.98)
    assert top["splash"] == pytest.approx(0.98 * 0.04)


def test_the_layers_say_what_they_were_hit_with_and_what_they_answer_for():
    slots = ks.plan(["snare"])
    sounds, manifest = ks.shape(fake_audio(slots), slots, RATE)
    layers = manifest["drums"]["snare"]
    assert [x["at"] for x in layers] == [30, 55, 80, 105, 127]
    assert [x["upto"] for x in layers] == [42, 67, 92, 116, 127]
    assert manifest["recorded"] is True
    assert set(sounds) == {x["file"] for x in layers}
    assert all(ks.FILE.fullmatch(name) for name in sounds)


def test_a_sample_is_cut_where_it_has_died_away():
    slots = ks.plan(["splash"])
    sounds, manifest = ks.shape(fake_audio(slots, ring=0.4), slots, RATE)
    cut = sounds[manifest["drums"]["splash"][-1]["file"]]
    assert 0.4 <= len(cut) / RATE < 0.6
    assert abs(cut[-1]) < 0.01


def test_a_drum_the_kit_does_not_have_is_left_to_the_page():
    slots = ks.plan(["kick", "cowbell"])
    audio = fake_audio(slots, level=lambda drum, v: 0.0 if drum == "cowbell" else 0.4)
    _, manifest = ks.shape(audio, slots, RATE)
    assert set(manifest["drums"]) == {"kick"}


def test_a_kit_that_plays_nothing_is_an_error_not_an_empty_kit():
    slots = ks.plan(["kick", "snare"])
    with pytest.raises(ks.AudioError):
        ks.shape(np.zeros((2, int((slots[-1].at + 2) * RATE)), dtype=np.float32), slots, RATE)


def test_everything_is_played_in_one_pass():
    # Measured on EZdrummer 3, 2026-12-31: asked a second time, the same instance played the kick
    # or nothing at all, whatever was waited. In one pass all 26 drums sound.
    calls = []

    def plugin(messages, duration, sample_rate, **_):
        assert not calls, "the plug-in was asked a second time"
        calls.append(messages)
        audio = np.zeros((2, int(duration * sample_rate)), dtype=np.float32)
        for m in messages:
            if m.type == "note_on" and m.velocity:
                start = int(m.time * sample_rate)
                audio[:, start:start + 100] = m.velocity / 127
        return audio

    slots = ks.plan(["kick", "snare", "crash_choke"])
    audio = ks.play(plugin, slots, RATE)
    _, manifest = ks.shape(audio, slots, RATE)
    assert set(manifest["drums"]) == {"kick", "snare", "crash_choke"}
    # A choked cymbal is its cymbal grabbed: the same aftertouch a written part has.
    assert any(m.type == "polytouch" and m.value for m in calls[0])


def test_uploading_sends_the_sounds_before_the_list_that_names_them(tmp_path):
    slots = ks.plan(["kick"])
    ks.write(tmp_path, *ks.shape(fake_audio(slots), slots, RATE), encode=lambda s, rate: b"flac")
    sent = []

    class Site:
        def put_kit(self, name, data):
            sent.append(name)

    assert ks.push(Site(), tmp_path) == len(sent)
    assert sent[-1] == "kit.json" and len(sent) == 6
