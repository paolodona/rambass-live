"""ffmpeg follows playlists. A file somebody uploaded as .wav must not make it open other files."""

from __future__ import annotations

import subprocess

import pytest

from rambass import audio
from rambass.audio import AudioError, ffmpeg_path, write_wav

MPD = """<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT1S"
 profiles="urn:mpeg:dash:profile:isoff-main:2011"><Period><AdaptationSet mimeType="audio/mp4">
<Representation id="1" bandwidth="1000"><BaseURL>other.m4a</BaseURL></Representation>
</AdaptationSet></Period></MPD>"""


@pytest.fixture
def playlist(tmp_path):
    try:
        program = ffmpeg_path()
    except AudioError:
        pytest.skip("needs ffmpeg")
    subprocess.run([program, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1",
                    "-c:a", "aac", "-movflags", "+dash", str(tmp_path / "other.m4a")], check=True)
    path = tmp_path / "song.wav"
    path.write_text(MPD, encoding="utf-8")
    opened = subprocess.run([program, "-v", "error", "-i", str(path), "-f", "null", "-"],
                            capture_output=True, check=False)
    if opened.returncode:
        pytest.skip("this ffmpeg does not read such a playlist at all")
    return path


@pytest.mark.parametrize("read", [
    audio.load_mono, audio.load_audio, audio.duration_seconds, audio.measure_loudness,
    lambda path: audio.to_wav(path, path.with_name("out.wav"))])
def test_a_playlist_is_not_followed(playlist, read):
    with pytest.raises(AudioError):
        read(playlist)


def test_a_recording_still_opens(tmp_path):
    try:
        ffmpeg_path()
    except AudioError:
        pytest.skip("needs ffmpeg")
    import numpy as np

    path = write_wav(tmp_path / "a.wav", np.sin(np.arange(8000) / 5) * 0.5, 8000)
    assert audio.duration_seconds(path) == pytest.approx(1)
    assert audio.load_mono(path)[0].size and audio.load_audio(path)[0].size
    assert audio.measure_loudness(path)
    for name in ("b.mp3", "b.m4a", "b.flac", "b.ogg", "b.aiff", "b.mka"):
        subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-i", str(path),
                        str(tmp_path / name)], check=True)
        assert audio.duration_seconds(tmp_path / name) > 0.9, name
