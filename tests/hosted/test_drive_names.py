"""Where a song file lives in Drive, and names a Windows desktop can hold."""

from __future__ import annotations

import pytest

from rambass.hosted.drive import names


@pytest.mark.parametrize(("given", "wanted"), [
    ("Intro Portamistica Z.Z.I.", "Intro Portamistica Z.Z.I"),  # Windows drops a last dot
    ("AC/DC: live?", "AC-DC- live"),
    ('Say "hi" <now>|*', "Say 'hi' -now--"),
    ("con", "_con"),
    ("LPT1.wav", "_LPT1.wav"),
    ("concerto", "concerto"),
    ("  a \t\n b  ", "a b"),
    ("...", "_"),
    ("Perche\u0301 No", "Perch\u00e9 No"),
])
def test_names_are_safe_on_windows(given, wanted):
    assert names.safe_name(given) == wanted


def test_a_long_name_keeps_its_extension():
    out = names.safe_name("x" * 300 + ".wav")
    assert len(out) == names.MAX_NAME and out.endswith("x.wav")


@pytest.mark.parametrize("name", [
    "Manlio.RPP-bak", "manlio.rpp-bak", "base.wav.reapeaks", "x.tmp", "~$x.docx", ".DS_Store",
    ".~lock.x#", "desktop.ini", "Thumbs.db", "a.crdownload", "x.reapindex", "Set.gdoc",
])
def test_scratch_files_are_ignored(name):
    assert names.ignored(name)
    assert names.drive_place(f"reaper/{name}") is None


@pytest.mark.parametrize(("path", "place"), [
    ("source/Manlio.mp3", ("Audio", "Manlio.mp3")),
    ("render/manlio.wav", ("Audio", "manlio.wav")),
    ("stems/drums.wav", ("Audio/Stems", "drums.wav")),
    ("midi/drums-restored.mid", ("MIDI", "drums-restored.mid")),
    ("lyrics.draft.srt", ("Lyrics", "lyrics.draft.srt")),
    ("video/assets/a.png", ("Video/assets", "a.png")),
    ("practice/align.yaml", ("Practice", "align.yaml")),
    ("reaper/Manlio.RPP", ("Reaper", "Manlio.RPP")),
    ("song.yaml", None),
    ("provenance.yaml", None),
    ("qa/review.yaml", None),
    ("midi/sections/a.mid", None),
])
def test_the_folder_map(path, place):
    assert names.drive_place(path) == place


def test_a_reaper_project_never_goes_up():
    assert not names.goes_up("reaper/Manlio.RPP")
    assert names.goes_up("reaper/notes.txt")


@pytest.mark.parametrize(("folder", "name", "path"), [
    ("Audio", "take 1.wav", "source/take 1.wav"),
    ("Audio", "manlio.wav", "render/manlio.wav"),
    ("Audio", "I Phooffi_base_2.wav", "render/I Phooffi_base_2.wav"),
    ("Audio", "bassline.wav", "source/bassline.wav"),
    ("Audio/Stems", "bass.wav", "stems/bass.wav"),
    ("Audio/Takes", "x.wav", "source/Takes/x.wav"),
    ("Lyrics", "Lyrics.SRT", "lyrics.srt"),
    ("Lyrics", "manlio.srt", None),
    ("Reaper", "Manlio.RPP", "reaper/Manlio.RPP"),
    ("Video", "a/b.mp4", "video/a-b.mp4"),
    ("Holiday", "x.wav", None),
])
def test_where_a_new_file_belongs(folder, name, path):
    assert names.local_path(folder, name, bases=("manlio.wav",)) == path


def test_titles():
    assert names.album_title("tutti-in-fila") == "Tutti in Fila"
    assert names.song_title(9, "Manlio") == "09 Manlio"
