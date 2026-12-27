"""Words with the time each is sung: phrases for the video, lines for the teleprompter.

The listening itself needs a model and is not run here; everything after it is pure.
"""

from __future__ import annotations

import sys
import types

import numpy as np
import pytest

from rambass import lyrics
from rambass.lyrics import LyricLine, Word, phrases, prompter, snap_words

RATE = 8000


def words(text: str, start: float = 0.0, each: float = 0.3, gaps: dict | None = None):
    out, at = [], start
    for n, word in enumerate(text.split()):
        at += (gaps or {}).get(n, 0)
        out.append(Word(round(at, 3), round(at + each, 3), word))
        at += each
    return out


def cues(*rows):
    return [LyricLine(*row) for row in rows]


def texts(lines):
    return [line.text.replace("\n", " ") for line in lines]


# ── phrases for the video ────────────────────────────────────────────────
def test_a_phrase_starts_when_its_first_word_is_sung_not_by_the_length_of_the_text():
    """Manlio's first draft put "Io ho lavorato a Roma ... non c'era" up for 14 seconds: one block,
    with the word times known and unused."""
    heard = words("Io ho lavorato a Roma e anche a Milano", 20.93, gaps={5: 6.0})
    got = phrases(heard)
    assert texts(got) == ["Io ho lavorato a Roma", "e anche a Milano"]
    assert got[1].start == heard[5].start
    assert got[0].end < got[1].start - 4, "the first phrase stays up through the pause"


def test_phrases_are_short_and_do_not_end_on_a_word_that_belongs_to_the_next():
    sung = "sembro pure più giovane nonostante le tante cose che ho fatto in vita mia"
    got = phrases(words(sung))
    assert all(len(t.split()) <= 5 for t in texts(got))
    assert " ".join(texts(got)) == sung
    assert not any(t.split()[-1] in ("le", "che", "in", "più") for t in texts(got)[:-1])


def test_a_punch_line_after_a_full_stop_is_its_own_phrase():
    assert texts(phrases(words("Io ero solo. Che palle!"))) == ["Io ero solo.", "Che palle!"]


def test_a_quick_phrase_still_reads_and_never_covers_the_next():
    got = phrases([Word(1.0, 1.05, "Sì."), Word(1.2, 1.5, "Certo.")])
    assert got[0].end < got[1].start
    assert got[1].end - got[1].start >= lyrics.MIN_DURATION


# ── where a word really begins ───────────────────────────────────────────
def voice(*parts, seconds=4.0):
    """Silence with a voice in `parts`: [(start, end)]."""
    rng = np.random.default_rng(1)
    out = rng.normal(0, 0.0005, int(seconds * RATE))
    for start, end in parts:
        n = np.arange(int(start * RATE), int(end * RATE))
        out[n] += 0.3 * np.sin(2 * np.pi * 220 * n / RATE)
    return out.astype(np.float32)


def test_a_word_moves_to_where_the_voice_comes_in():
    """The listener is often early after a pause: it gives the silence to the next word."""
    heard = [Word(0.5, 1.0, "uno"), Word(1.75, 2.6, "due")]
    got = snap_words(heard, voice((0.5, 1.0), (2.0, 2.6)), RATE)
    assert got[1].start == pytest.approx(2.0, abs=0.03)
    assert got[0].start == pytest.approx(0.5, abs=0.03)


def test_a_word_in_the_middle_of_held_singing_stays():
    heard = [Word(0.5, 1.0, "uno"), Word(1.0, 1.6, "due")]
    got = snap_words(heard, voice((0.5, 1.6)), RATE)
    assert got[1] == heard[1]


def test_snapping_never_puts_words_out_of_order_or_inside_out():
    heard = [Word(0.95, 1.0, "a"), Word(1.0, 1.04, "b"), Word(1.04, 1.5, "c")]
    got = snap_words(heard, voice((1.05, 1.5)), RATE)
    assert all(a.end <= b.start for a, b in zip(got, got[1:], strict=False))
    assert all(w.end > w.start for w in got)


# ── the listener ─────────────────────────────────────────────────────────
def test_listening_keeps_every_word_and_drafts_from_them(monkeypatch, tmp_path):
    class Model:
        def __init__(self, *_args, **_kw):
            pass

        def transcribe(self, *_args, **kw):
            assert kw["word_timestamps"]
            one = types.SimpleNamespace(start=0, end=9, text=" Ciao a tutti", words=[
                types.SimpleNamespace(start=0.0, end=0.4, word=" Ciao"),
                types.SimpleNamespace(start=5.0, end=5.2, word=" a"),
                types.SimpleNamespace(start=5.2, end=5.6, word=" tutti")])
            two = types.SimpleNamespace(start=10, end=12, text="due parole", words=None)
            return iter([one, two]), types.SimpleNamespace(duration=12.0, language="it",
                                                           language_probability=1.0)

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    said = []
    heard, _report = lyrics.listen(tmp_path / "x.wav", progress=said.append)
    assert [w.text for w in heard] == ["Ciao", "a", "tutti", "due", "parole"]
    assert (heard[3].start, heard[4].end) == (10, 12)
    assert said[-1] == pytest.approx(1.0)
    assert texts(phrases(heard)) == ["Ciao", "a tutti", "due parole"]


def test_what_was_heard_is_written_and_read_back(tmp_path):
    path = tmp_path / "lyrics-heard.yaml"
    lyrics.save_heard(path, words("perché no: \"sì\""), recording="stems/vocals.wav")
    back = lyrics.load_heard(path)
    assert back.recording == "stems/vocals.wav"
    assert back.words == words("perché no: \"sì\"")
    path.write_text("words: 3\n", encoding="utf-8")
    assert lyrics.load_heard(path) is None


# ── the teleprompter ─────────────────────────────────────────────────────
SONG = cues((8, 9, "Io ho lavorato"), (9, 10, "a Roma"), (10.1, 11, "e anche a Milano."),
            (11.2, 12, "Eppure in Riviera"), (12, 13, "non c'ero"),
            (20, 21, "Io sono"), (21, 22, "Manlio"))


def test_the_singer_reads_whole_lines_where_the_wall_shows_phrases():
    got = prompter(SONG)
    assert texts(got) == ["Io ho lavorato a Roma e anche a Milano.",
                          "Eppure in Riviera non c'ero", "Io sono Manlio"]
    assert (got[0].start, got[0].end) == (8, 11)


def test_a_section_starts_a_new_line():
    assert texts(prompter(SONG, sections=[9.0]))[:2] == [
        "Io ho lavorato", "a Roma e anche a Milano."]


def test_lines_chosen_by_hand_survive_new_times_new_spelling_and_other_subtitles():
    by_hand = cues((8, 9, "Io ho lavorato"), (9, 13, "a Roma e anche a Milano. Eppure in Riviera "
                                              "non c'ero"), (20, 22, "Io sono Manlio"))
    # Everything half a second later, a word put right, two subtitles merged and one split.
    now = cues((8.5, 10.5, "Io ho lavorato a Roma"), (10.6, 11.5, "e anche a MILANO!"),
               (11.7, 12.5, "Eppure in Riviera"), (12.5, 13.5, "non c'era"),
               (20.5, 21, "Io"), (21, 22.5, "sono Manlio"))
    got = prompter(now, previous=by_hand)
    assert texts(got) == ["Io ho lavorato", "a Roma e anche a MILANO! Eppure in Riviera non c'era",
                          "Io sono Manlio"]
    assert 8.5 < got[1].start < 10.5 and got[2].start == 20.5


def test_the_words_of_the_teleprompter_are_the_words_of_the_video():
    everything = " ".join(c.text for c in SONG).split()
    assert " ".join(texts(prompter(SONG))).split() == everything
    assert prompter([]) == []
