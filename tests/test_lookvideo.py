"""The video in a song's own look: a browser draws the frames, ffmpeg makes the film.

Nothing here starts a browser or ffmpeg.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from rambass import lookvideo
from rambass.project import ProjectError


def test_a_browser_named_by_hand_is_the_one_used(tmp_path, monkeypatch):
    browser = tmp_path / "chrome.exe"
    browser.write_text("")
    monkeypatch.setenv("RAMBASS_BROWSER", str(browser))
    assert lookvideo.find_browser() == str(browser)


def test_a_browser_named_by_hand_and_missing_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("RAMBASS_BROWSER", str(tmp_path / "nothing"))
    with pytest.raises(ProjectError, match="RAMBASS_BROWSER"):
        lookvideo.find_browser()


def test_no_browser_says_what_to_do(monkeypatch):
    monkeypatch.delenv("RAMBASS_BROWSER", raising=False)
    monkeypatch.setattr(lookvideo.shutil, "which", lambda _name: None)
    monkeypatch.setattr(lookvideo, "_installed", lambda: [])
    with pytest.raises(ProjectError, match="--plain"):
        lookvideo.find_browser()


def test_the_film_is_the_frames_then_the_sound(tmp_path):
    silent = lookvideo.encode_command("ffmpeg", tmp_path / "a.mp4", fps=30, duration=2.0, crf=20)
    assert silent[silent.index("-i") + 1] == "pipe:0"
    assert "yuv420p" in silent and "-c:a" not in silent
    loud = lookvideo.encode_command("ffmpeg", tmp_path / "a.mp4", fps=30, duration=2.0, crf=20,
                                    audio=tmp_path / "base.wav")
    assert str(tmp_path / "base.wav") in loud and "-c:a" in loud


def test_the_page_is_given_the_song_and_only_the_looks(tmp_path):
    song = {"ref": "tutti-in-fila/09-manlio", "title": "Manlio", "bpm": 60, "countIn": 4,
            "lines": [{"start": 5, "end": 6, "text": "io"}]}
    got: list[bytes] = []
    with lookvideo.serving(song, frames=3, fps=30, width=640, height=360,
                           take=got.append) as (url, state):
        def read(path):
            with urllib.request.urlopen(url + path, timeout=5) as reply:
                return reply.read()

        assert b"drawWall" in read("")
        assert json.loads(read("job.json"))["song"]["ref"] == song["ref"]
        assert b"export" in read("looks/wall.js")
        assert read("fonts/looks/anton.woff2")[:4] == b"wOF2"
        for outside in ("looks/../../CLAUDE.md", "fonts/looks/../README.md", "api.js"):
            with pytest.raises(urllib.error.HTTPError):
                read(outside)
        with pytest.raises(urllib.error.HTTPError):       # without the secret in the address
            urllib.request.urlopen(url.rsplit("/", 2)[0] + "/job.json", timeout=5)
        for _again in range(2):       # the same frame twice is one frame
            urllib.request.urlopen(urllib.request.Request(url + "frame/0", data=b"anBlZw=="),
                                   timeout=5)
        assert got == [b"jpeg"] and state.count == 1
        urllib.request.urlopen(urllib.request.Request(url + "done", data=b""), timeout=5)
        assert state.over.is_set() and "1 of 3" in state.error
