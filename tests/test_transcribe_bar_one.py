"""`rambass drums transcribe` measures bar 1 whether or not the drums were split into parts.

The site never guesses bar 1 (`beats.NO_BAR_ONE`): with none in `practice/align.yaml` it asks for
the drums to be written out, because the transcription measures it. Review of 0d4b6b3: only the
part-stem path ever wrote it, and nothing the site makes produces part stems -- so on a song brought
in through the site the button re-transcribed the part and the page asked again, for ever.

Measured on the real drum stems alone (no parts), `transcribe.detect_anchor` puts bar 1 at
0.364 s on Tutti In Fila (the part-stem run recorded 0.352) and 0.708 s on Manlio (0.692): the
drum stem is enough to measure it.
"""

from __future__ import annotations

import wave

import numpy as np
import pytest

from rambass import provenance, transcribe
from rambass.cli import main
from rambass.manifest import load_song
from rambass.transcribe import TranscriptionReport

RATE = 22050
AT = 0.3  # bar 1, in seconds into the stem; the song is at 120 BPM


def kit_wav(path, at=AT, bpm=120.0, bars=16):
    """Kick on 1 and 3, snare on 2 and 4, nothing else, bar 1 at *at*."""
    beat = 60.0 / bpm
    out = np.zeros(int((at + bars * 4 * beat + 1.0) * RATE), dtype=np.float32)
    n = int(0.12 * RATE)
    t = np.arange(n) / RATE
    kick = np.sin(2 * np.pi * 60 * t) * np.exp(-t / 0.05) * 0.8
    noise = np.random.default_rng(3).standard_normal(n)
    snare = (noise * 0.4 + np.sin(2 * np.pi * 200 * t) * 0.4) * np.exp(-t / 0.04)
    for k in range(bars * 4):
        start = int(round((at + k * beat) * RATE))
        out[start:start + n] += kick if k % 2 == 0 else snare
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes((np.clip(out, -1, 1) * 32767).astype("<i2").tobytes())


def _decode(path, sample_rate=22050):
    with wave.open(str(path)) as handle:
        data = np.frombuffer(handle.readframes(handle.getnframes()), "<i2")
    return data.astype(np.float32) / 32767.0, handle.getframerate()


@pytest.fixture
def stem(cwd_song):
    path = cwd_song.directory / "stems" / "drums.wav"
    kit_wav(path)
    return path


def run(*args) -> int:
    return main(list(args))


def test_without_part_stems_the_transcription_measures_bar_one(stem, cwd_song, monkeypatch):
    pytest.importorskip("librosa")
    monkeypatch.setattr(transcribe, "load_mono", _decode)
    assert run("drums", "transcribe", cwd_song.slug) == 0
    song = load_song(cwd_song.directory)
    assert song.align_anchor() == pytest.approx(AT, abs=0.03)
    # Stamped with the stem it was written from, so the site can tell a transcription of *this*
    # stem that could not measure bar 1 from one that never ran.
    made = provenance.read_stamps(song)["midi/drums-raw.mid"]
    assert "stems/drums.wav" in made["inputs"]


def _fake(ratio, calls):
    def transcribe_drums(path, *, offset, **_kwargs):
        from rambass.midiio import DrumPerformance

        calls.append(offset)
        report = TranscriptionReport(duration=10.0, confidence={"ratio": ratio})
        return DrumPerformance(hits=[], timeline=_kwargs["timeline"]), report
    return transcribe_drums


def test_a_bar_one_that_does_not_hold_up_is_not_written(stem, cwd_song, monkeypatch):
    """Same gate as the part path: a part that does not sit on beats says its anchor is wrong."""
    calls = []
    monkeypatch.setattr(transcribe, "detect_anchor", lambda *a, **k: (0.25, {"on_beat": 0.2}))
    monkeypatch.setattr(transcribe, "transcribe_drums", _fake(1.1, calls))
    assert run("drums", "transcribe", cwd_song.slug) == 0
    assert calls == [0.25]
    assert load_song(cwd_song.directory).align_anchor() is None
    assert "midi/drums-raw.mid" in provenance.read_stamps(load_song(cwd_song.directory))


def test_a_bar_one_in_the_map_is_used_and_not_measured_over(stem, cwd_song, monkeypatch):
    """A human may have corrected it by ear; the old single-stem route ignored the map and took
    `analyze_tempo`'s first strong downbeat, which `analyze.find_grid_anchor` exists to replace."""
    (cwd_song.directory / "practice").mkdir()
    (cwd_song.directory / "practice" / "align.yaml").write_text(
        "anchors:\n  - {bar: 1, at: 0.31}\n", encoding="utf-8")
    calls = []

    def refuse(*_a, **_k):
        raise AssertionError("measured over a bar 1 somebody wrote down")

    monkeypatch.setattr(transcribe, "detect_anchor", refuse)
    monkeypatch.setattr(transcribe, "transcribe_drums", _fake(5.0, calls))
    assert run("drums", "transcribe", cwd_song.slug) == 0
    assert calls == [0.31]
    text = (cwd_song.directory / "practice" / "align.yaml").read_text(encoding="utf-8")
    assert text == "anchors:\n  - {bar: 1, at: 0.31}\n"
