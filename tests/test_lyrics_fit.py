"""The band's own words, timed by what the computer heard (`rambass.lyrics.fit_words`)."""

from __future__ import annotations

import pytest

from rambass.lyrics import Word, _words_in, fit_words, phrases, written_words


def heard(text: str, at: float = 10.0, step: float = 0.5) -> list[Word]:
    return [Word(at + n * step, at + n * step + 0.4, w) for n, w in enumerate(text.split())]


def texts(words):
    return [w.text for w in words]


def test_the_written_spelling_is_kept_and_only_the_times_are_heard():
    fit = fit_words("è itturfiatrugoy\nche ti fa stare bene",
                    heard("e itturfiatrugoi che ti fa stare bene"))
    assert texts(fit.words) == "è itturfiatrugoy che ti fa stare bene".split()
    assert [w.start for w in fit.words] == [10, 10.5, 11, 11.5, 12, 12.5, 13]
    assert fit.guessed == [] and fit.extra == []


def test_words_heard_wrong_take_the_time_the_wrong_ones_had():
    fit = fit_words("Manlio fai sbellicare con le tue stronzate",
                    heard("Manlio pesci merluzzo con le tue stronzate"))
    assert texts(fit.words)[1:3] == ["fai", "sbellicare"]
    assert 10.4 <= fit.words[1].start < fit.words[2].start < 11.5
    assert fit.words[3].start == 11.5


def test_a_word_heard_as_two_and_two_heard_as_one():
    fit = fit_words("il phurgone parte se ne va", heard("il phur gone parte sene va"))
    assert [round(w.start, 2) for w in fit.words[:3]] == [10, 10.5, 11.5]
    assert fit.words[2].text == "parte" and fit.words[-1].start == 12.5
    assert fit.guessed == []


def test_a_line_nobody_heard_is_kept_in_its_place_and_said():
    fit = fit_words("uno spritz a colazione\nson già cioc prima de miodì\npenso a te che canti",
                    heard("uno spritz a colazione") + heard("penso a te che canti", at=20))
    assert fit.guessed == [1]
    middle = fit.words[4:10]
    assert texts(middle) == "son già cioc prima de miodì".split()
    assert middle[0].start >= 11.9 and middle[-1].end <= 20


def test_a_chorus_sung_again_but_written_once_is_said_and_not_made_up():
    chorus = "senza cellulare io non posso più restare"
    fit = fit_words(chorus, heard(chorus) + heard(chorus, at=60))
    assert texts(fit.words) == chorus.split()
    assert [w.start for w in fit.words] == [10 + n / 2 for n in range(7)]     # all in one place
    assert len(fit.extra) == 1 and fit.extra[0].start == 60
    assert fit.extra[0].text == chorus


def test_marks_without_letters_stay_with_the_word_before():
    words, lines = written_words("Adesso , che l'ho … preso\n\n- tutto !\n")
    assert words == ["Adesso ,", "che", "l'ho …", "preso", "- tutto !"]
    assert lines == [0, 0, 0, 0, 1]


def test_times_only_go_forward_and_nothing_is_lost():
    fit = fit_words("a b c d e f g\nh i l m n o\nciao mondo", heard("ciao mondo", at=0.1))
    assert len(fit.words) == 15
    assert all(a.start <= b.start and a.end <= b.start + 1e-6
               for a, b in zip(fit.words, fit.words[1:], strict=False))
    assert fit.words[0].start >= 0


@pytest.mark.parametrize("text, sung", [("", heard("ciao")), ("ciao", [])])
def test_nothing_written_or_nothing_heard(text, sung):
    fit = fit_words(text, sung)
    assert fit.words == []


def test_a_written_line_ends_the_phrase():
    fit = fit_words("vado in giro\ncol mio phurgone", heard("vado in giro col mio phurgone"))
    assert [c.text for c in phrases(fit.words, breaks=fit.breaks)] == [
        "vado in giro", "col mio phurgone"]


def test_an_elided_word_the_listener_cut_in_two_is_one_word():
    """faster-whisper hands over "l" and "'esercito" on their own; only a real word has a space."""
    got = _words_in(1, 3, "", [(1.0, 1.1, " siamo"), (1.1, 1.3, " l"), (1.3, 1.9, "'esercito"),
                               (2.0, 2.2, " 500"), (2.2, 2.6, ".000")])
    assert [(w.start, w.end, w.text) for w in got] == [
        (1.0, 1.1, "siamo"), (1.1, 1.9, "l'esercito"), (2.0, 2.6, "500.000")]


def test_words_that_come_without_spaces_stay_words():
    got = _words_in(1, 3, "", [(1.0, 1.1, "ciao"), (1.1, 1.3, "mondo")])
    assert texts(got) == ["ciao", "mondo"]
