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
from rambass.review import warp_state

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
    assert warp_state(song).state == "current"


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
