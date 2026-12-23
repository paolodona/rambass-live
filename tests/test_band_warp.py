"""The band under the new drums, made and kept current without anybody's PC.

Paolo, 2026-12-23: "Why do I need to do it locally when the tool is supposed to be working on
the VPS completely? How would my bandmates that don't run it locally do this if a song is out of
sync and the warp file is stale?" The warp is pure numpy and ffmpeg, so the site makes it; what
decides whether it has to is here, in the core tier, so the console and the site cannot disagree.
"""

from __future__ import annotations

import tracemalloc
import wave

import numpy as np
import pytest

from rambass import provenance
from rambass.align import AlignMap, Anchor, save_align, warp_bed
from rambass.audio import write_wav
from rambass.cli import main
from rambass.manifest import load_song, save_song
from rambass.project import ProjectError
from rambass.review import ALIGNED_BED, WARPED_DRUMS, warp_state

RATE = 8000


def _bed(song, seconds=80.0, value=0.25):
    """A band without drums: a quiet tone, stereo, as the stems step writes it."""
    path = song.path("stems", "no_drums.wav")
    write_wav(path, np.full((int(seconds * RATE), 2), value, dtype=np.float32), RATE)
    return path


def _map(song, at=0.5, drift=0.0):
    """Bar 1 at `at`, then an anchor a bar for 16 bars that drifts by `drift` seconds a bar."""
    beat = 60.0 / song.bpm
    anchors = [Anchor(bar=1, beat=1.0, at=at)] + [
        Anchor(bar=bar, beat=1.0, at=at + (bar - 1) * (4 * beat + drift))
        for bar in range(2, 17)]
    path = song.path("practice", "align.yaml")
    save_align(path, AlignMap(anchors=anchors, source="take.wav", detected_bpm=song.bpm))
    return path


def _decode(path, sample_rate=48000, channels=2):
    """`load_audio` without ffmpeg, for a WAV this test wrote itself."""
    with wave.open(str(path)) as handle:
        rate = handle.getframerate()
        data = np.frombuffer(handle.readframes(handle.getnframes()), "<i2")
        data = data.reshape(-1, handle.getnchannels()).astype(np.float32) / 32767.0
    return data, rate


def _warped(song):
    """What the site and the CLI both do: warp, then stamp what it was made from."""
    out = warp_bed(song, load=_decode).path
    provenance.stamp(song, out, step="align warp",
                     inputs=[song.path("practice", "align.yaml"),
                             song.path("stems", "no_drums.wav")])
    return out


# ── writing a long file in little memory ─────────────────────────────────
def _whole_array_bytes(samples: np.ndarray) -> bytes:
    """What `write_wav` wrote before it went block by block: the reference it must still match."""
    data = np.asarray(samples, dtype=np.float32)
    peak = float(np.max(np.abs(data)))
    if peak > 1.0:
        data = data / peak
    return np.clip(data * 32767.0, -32768, 32767).astype("<i2").tobytes()


@pytest.mark.parametrize("loud", [0.5, 3.0])
def test_a_wav_written_in_blocks_is_the_same_wav(tmp_path, loud):
    """Including the case that is normalised to the peak of the whole file, not of one block."""
    rng = np.random.default_rng(1)
    samples = (rng.standard_normal((300_001, 2)) * 0.2).astype(np.float32)
    samples[250_000, 1] = loud  # the peak sits in the last block
    path = write_wav(tmp_path / "x.wav", samples, 48000)
    with wave.open(str(path)) as handle:
        assert handle.readframes(handle.getnframes()) == _whole_array_bytes(samples)


def test_writing_a_wav_needs_a_fraction_of_its_size_again(tmp_path):
    """Measured 2026-12-23: a 6-minute stereo bed at 48 kHz is 130 MB of float32, and writing it
    the old way took 386 MB more -- abs, the scaled copy, the clipped copy and the integers, each
    the whole song. With the input still held that is ~650 MB in a container capped at 768 MB,
    beside the site itself. In blocks it is a small fraction of the file, whatever its length."""
    samples = np.zeros((48000 * 60, 2), dtype=np.float32)
    tracemalloc.start()
    try:
        write_wav(tmp_path / "x.wav", samples, 48000)
        _now, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < samples.nbytes * 0.25


# ── the warp, one function for the command and the site ──────────────────
def test_the_warped_bed_puts_bar_1_at_sample_0_and_lasts_the_song(song):
    _bed(song)
    _map(song, at=0.5)
    made = warp_bed(song, load=_decode)
    assert made.path == song.path("practice", "no_drums-aligned.wav")
    with wave.open(str(made.path)) as handle:
        seconds = handle.getnframes() / handle.getframerate()
    # 32 bars at 120 BPM, and the grid starts at musical bar 1 with no count-in.
    assert seconds == pytest.approx(32 * 2.0, abs=0.01)
    assert made.segments >= 1 and made.rate_min <= made.rate_max


def test_no_map_or_no_bed_is_a_sentence_not_a_traceback(song):
    with pytest.raises(ProjectError, match="beats"):
        warp_bed(song, load=_decode)
    _map(song)
    with pytest.raises(ProjectError, match="without its drums"):
        warp_bed(song, load=_decode)


# ── is the band under the new drums current? ─────────────────────────────
def test_a_warp_made_from_what_is_there_now_is_current(song):
    _bed(song)
    _map(song)
    assert warp_state(song).state == "missing"
    _warped(song)
    state = warp_state(song)
    assert (state.state, state.reasons) == ("current", ())


@pytest.mark.parametrize("change", ["bed", "map", "tempo", "bars", "code", "unstamped"])
def test_each_thing_the_warp_rests_on_makes_it_behind(song, monkeypatch, change):
    """Tutti In Fila, 2026-12-22: the stems were split again at 12:46, half an hour after the
    warp, and the band played against the new drums was a stretch of a file that was gone."""
    _bed(song)
    _map(song)
    _warped(song)
    if change == "bed":
        _bed(song, value=0.5)
    elif change == "map":
        _map(song, drift=0.01)
    elif change in ("tempo", "bars"):
        again = load_song(song.dir)
        if change == "tempo":
            again.bpm = 121.0
        else:
            again.bars = 40
        save_song(again, song.dir)
    elif change == "code":
        real = provenance.code_hash
        monkeypatch.setattr(provenance, "code_hash", lambda modules: real(modules) + "x")
    else:
        song.path("provenance.yaml").unlink()
    state = warp_state(load_song(song.dir))
    assert state.state == "behind" and state.reasons


def test_a_drum_stem_split_again_does_not_make_the_warp_behind(song):
    """The map describes the recording, which a new split does not change. `rambass stale` calls
    the map stale then, and the warp with it; but the warp made again from that same map is the
    same file, so a cascade here would make the band vanish for a job that changes nothing."""
    drums = song.path("stems", "drums.wav")
    write_wav(drums, np.zeros((RATE, 2), dtype=np.float32), RATE)
    _bed(song)
    provenance.stamp(song, _map(song), step="align fit", inputs=[drums])
    _warped(song)
    write_wav(drums, np.full((RATE, 2), 0.1, dtype=np.float32), RATE)
    assert {s.artifact: s.state for s in provenance.stale_report(song)}[
        "practice/no_drums-aligned.wav"] == "stale"
    assert warp_state(song, ALIGNED_BED).state == "current"


def test_a_song_that_never_warps_says_so(song):
    """Diversamente Giovani: practice there is vocals and bass from the master, never a warp."""
    song.drums_origin = "backing-track"
    assert warp_state(song).state == "n/a"


# ── a map that was corrected by ear is not measured over ─────────────────
def test_measuring_again_leaves_a_map_changed_by_hand(cwd_song, capsys):
    """What the site's "find the beats" job runs. It refuses before it listens to anything, so
    this needs no librosa; the sentence is the one a bandmate reads on the drums page."""
    song = cwd_song
    write_wav(song.path("stems", "drums.wav"), np.zeros((RATE, 2), dtype=np.float32), RATE)
    path = _map(song)
    provenance.stamp(song, path, step="align fit", inputs=[song.path("stems", "drums.wav")])
    path.write_text(path.read_text(encoding="utf-8") + "# moved by ear\n", encoding="utf-8")
    assert main(["align", song.slug, "--fit", "--unless-edited"]) == 2
    said = capsys.readouterr().err.strip().splitlines()[-1]
    assert "changed by hand" in said
    assert not any(mark in said for mark in "/\\`_<>{}[]")  # the worker passes it on as it is


# ── the original drums, stretched with the same map ──────────────────────
def _drums(song, offset=0.5, late=0.0, value=0.6):
    """A drum stem with a hit on every beat of the song, bar 1 at *offset*, *late* behind."""
    seconds = offset + 32 * 2.0 + 1.0
    out = np.zeros((int(seconds * RATE), 2), dtype=np.float32)
    length = int(0.08 * RATE)
    burst = (np.random.default_rng(3).standard_normal(length)
             * np.exp(-np.arange(length) / (0.02 * RATE)) * value).astype(np.float32)
    for beat in range(32 * 4):
        start = int(round((offset + late + beat * 0.5) * RATE))
        out[start:start + length] += burst[:, None]
    path = song.path("stems", "drums.wav")
    write_wav(path, out, RATE)
    return path


def _midi(song):
    """The new part: a kick on every beat, snare on 2 and 4, on the grid."""
    from rambass.drummap import GENERAL_MIDI
    from rambass.midiio import DrumPerformance, Hit, write_drum_midi

    hits = [Hit(time=beat * 0.5, instrument="snare" if beat % 2 else "kick", velocity=100)
            for beat in range(32 * 4)]
    write_drum_midi(song.drum_midi_path("quantized"), DrumPerformance(hits, song.timeline()),
                    GENERAL_MIDI)


def _mono(path, sample_rate=22050):
    data, rate = _decode(path)
    return data.mean(axis=1), rate


def test_both_warps_are_made_with_one_map_and_checked(song):
    """Paolo's drums page: the original drums and the band on the same clock as the new part,
    so switching between them is a mute and lands on the same moment."""
    from rambass.align import warp_song
    from rambass.beats import load_check

    _bed(song)
    _drums(song)
    _map(song, at=0.5)
    _midi(song)
    made = warp_song(song, load=_decode, load_mono=_mono)
    assert [r.path for r in made.results] == [song.path(ALIGNED_BED), song.path(WARPED_DRUMS)]
    stamps = provenance.read_stamps(song)
    assert stamps[WARPED_DRUMS]["inputs"] == {
        "practice/align.yaml": provenance.fingerprint(song.path("practice", "align.yaml")),
        "stems/drums.wav": provenance.fingerprint(song.path("stems", "drums.wav"))}
    assert warp_state(load_song(song.dir)).state == "current"
    check = load_check(load_song(song.dir))
    assert check["measured_against"] == "midi/drums-quantized.mid"
    assert check["matched"] >= 120 and check["median_ms"] < 5 and check["p90_ms"] < 8


def test_the_check_says_which_way_the_original_lands(song):
    """Positive is late: the original drums after the new part. Here the map is 30 ms early,
    so the stretched drums land 30 ms late."""
    from rambass.align import warp_song
    from rambass.beats import load_check

    _bed(song)
    _drums(song, late=0.03)
    _map(song, at=0.5)
    _midi(song)
    warp_song(song, load=_decode, load_mono=_mono)
    check = load_check(load_song(song.dir))
    assert check["signed_median_ms"] == pytest.approx(30, abs=4)


def test_a_check_of_a_warp_made_again_since_is_not_shown(song):
    from rambass.align import warp_song
    from rambass.beats import load_check

    _bed(song)
    _drums(song)
    _map(song)
    _midi(song)
    warp_song(song, load=_decode, load_mono=_mono)
    write_wav(song.path(WARPED_DRUMS), np.zeros((RATE, 2), dtype=np.float32), RATE)
    assert load_check(load_song(song.dir)) is None


def test_with_no_drum_part_the_warps_are_made_and_nothing_is_checked(song):
    from rambass.align import warp_song
    from rambass.beats import load_check

    _bed(song)
    _drums(song)
    _map(song)
    made = warp_song(song, load=_decode, load_mono=_mono)
    assert made.line_up is None and load_check(load_song(song.dir)) is None
    assert warp_state(load_song(song.dir)).state == "current"


def test_the_band_is_current_only_when_both_warps_are(song):
    """A drum stem split again leaves the band's warp as it was, but the stretched drums are a
    stretch of a stem that is gone."""
    from rambass.align import warp_song

    _bed(song)
    _drums(song)
    _map(song)
    assert warp_state(song).state == "missing"
    warp_song(song, load=_decode, load_mono=_mono)
    assert warp_state(load_song(song.dir)).state == "current"
    _drums(song, value=0.3)
    again = load_song(song.dir)
    assert warp_state(again, ALIGNED_BED).state == "current"
    assert warp_state(again, WARPED_DRUMS).state == "behind"
    state = warp_state(again)
    assert state.state == "behind" and any("drums.wav" in r for r in state.reasons)
    song.path(WARPED_DRUMS).unlink()
    assert warp_state(load_song(song.dir)).state == "missing"


def test_the_two_warps_are_made_one_after_the_other(song):
    """The site runs in 768 MB. Two six-minute stereo files at once would be twice the ~325 MB
    one takes, so the second is not decoded until the first is written and let go."""
    from rambass.align import warp_song

    _bed(song)
    _drums(song)
    _map(song)
    held: list[int] = []
    alive: list = []

    def load(path, sample_rate=48000, channels=2):
        data, rate = _decode(path)
        alive[:] = [ref for ref in alive if ref() is not None]
        held.append(len(alive))
        import weakref

        alive.append(weakref.ref(data))
        return data, rate

    warp_song(song, load=load, load_mono=_mono)
    assert held == [0, 0]


def test_the_command_finds_the_beats_with_the_sites_fitter(cwd_song, monkeypatch):
    """One fitter: `rambass align --fit` is the same numpy code the site runs, and needs no
    librosa at all."""
    import sys

    from rambass import audio

    song = cwd_song
    monkeypatch.setitem(sys.modules, "librosa", None)
    monkeypatch.setattr(audio, "load_mono", _mono)
    _bed(song)
    _drums(song, offset=0.5)
    path = song.path("practice", "align.yaml")
    save_align(path, AlignMap(anchors=[Anchor(bar=1, beat=1.0, at=0.5)]))
    assert main(["align", song.slug, "--fit"]) == 0
    from rambass.align import load_align

    made = load_align(path)
    assert made.offset == 0.5 and len(made.anchors) == 32 * 4
    assert provenance.read_stamps(song)["practice/align.yaml"]["step"] == "align fit"


def test_the_command_warps_both_and_checks_them(cwd_song, monkeypatch):
    from rambass import audio
    from rambass.beats import load_check

    song = cwd_song
    monkeypatch.setattr(audio, "load_mono", _mono)
    monkeypatch.setattr(audio, "load_audio", _decode)
    _bed(song)
    _drums(song)
    _map(song)
    _midi(song)
    assert main(["align", song.slug, "--warp"]) == 0
    again = load_song(song.dir)
    assert warp_state(again).state == "current"
    assert load_check(again)["matched"] > 100


def test_a_thinned_map_reports_its_own_residual(cwd_song, monkeypatch):
    """`--every-beats` thins the anchors after the fit measured them; the leave-one-out residual
    saved with the map has to describe the map that was saved, not the one before thinning."""
    from rambass import audio
    from rambass.align import load_align, residual_holdout_ms

    song = cwd_song
    monkeypatch.setattr(audio, "load_mono", _mono)
    _bed(song)
    _drums(song, offset=0.5)
    path = song.path("practice", "align.yaml")
    save_align(path, AlignMap(anchors=[Anchor(bar=1, beat=1.0, at=0.5)]))
    from rambass import align as align_module

    saved = []
    real_save = align_module.save_align
    monkeypatch.setattr(align_module, "save_align",
                        lambda target, amap: (saved.append(amap), real_save(target, amap))[1])
    assert main(["align", song.slug, "--fit", "--every-beats", "4"]) == 0
    [made] = saved  # as saved, before the file rounds each anchor to the millisecond
    assert len(made.anchors) == 32 and len(load_align(path).anchors) == 32
    worst, mean = residual_holdout_ms(made, song.timeline())
    assert (made.residual_max_ms, made.residual_mean_ms) == (worst, mean)


def test_the_command_will_not_guess_bar_one_unless_asked(cwd_song, monkeypatch, capsys):
    from rambass import audio

    song = cwd_song
    monkeypatch.setattr(audio, "load_mono", _mono)
    _bed(song)
    _drums(song, offset=0.5)
    path = song.path("practice", "align.yaml")
    assert main(["align", song.slug, "--fit"]) == 0
    assert not path.exists()
    assert "--refit-bar-one" in capsys.readouterr().out
    assert main(["align", song.slug, "--fit", "--refit-bar-one"]) == 0
    assert path.exists()
