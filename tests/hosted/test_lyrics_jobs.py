"""From a listener's draft to the two lyrics files, and the teleprompter's lines after that."""

from __future__ import annotations

from dataclasses import replace

import pytest
import yaml
from hosted_helpers import MANLIO, TONNO

from rambass import lyrics
from rambass.hosted import jobs as jobs_module
from rambass.lyrics import HEARD_NAME, PROMPTER_NAME, LyricLine, Word

API = f"/api/v1/songs/{MANLIO}"
WORDS = [Word(1.0, 1.4, "Io"), Word(1.4, 2.0, "canto."), Word(4.0, 4.5, "Che"),
         Word(4.5, 5.0, "palle!")]


@pytest.fixture
def store(client):
    return client.app.state.store


@pytest.fixture
def settle(client):
    def _settle():
        assert client.app.state.jobs.wait_idle(20)
    return _settle


def draft(store, words=WORDS, tmp=None, bar1: float | None = 1.0):
    if bar1 is not None:
        store.write(MANLIO, "practice/align.yaml", yaml.safe_dump(
            {"source": "x.wav", "anchors": [{"bar": 1, "beat": 1.0, "at": bar1}]}).encode(),
            author="Ada", base_version=store.version(MANLIO, "practice/align.yaml"))
    path = lyrics.save_heard(tmp / "h.yaml", words, recording="stems/vocals.wav")
    store.write(MANLIO, "lyrics.draft.srt", lyrics.format_srt(lyrics.phrases(words)).encode(),
                author="Ada", base_version=None, source="job")
    store.write(MANLIO, HEARD_NAME, path.read_bytes(), author="Ada", base_version=None,
                source="job")


def read(store, name):
    return lyrics.load(store.path(MANLIO, name))


def test_a_draft_becomes_both_files_on_the_shows_clock(client, store, settle, tmp_path):
    draft(store, tmp=tmp_path)
    settle()
    # Bar 1 is at 1 s of the recording and, two bars of 4/4 at 60 later, at 8 s of the show.
    assert [(c.start, c.text) for c in read(store, "lyrics.srt")] == [
        (8.0, "Io canto."), (11.0, "Che palle!")]
    assert [c.text for c in read(store, PROMPTER_NAME)] == ["Io canto.", "Che palle!"]
    body = client.get(f"{API}/lyrics").json()
    assert body["heard"][2] == [4.0, 4.5, "Che"]
    assert body["timed_on"]["path"] == "stems/vocals.wav"
    assert all(s["path"] != PROMPTER_NAME for s in body["sources"])
    piece = next(p for p in client.get(API).json()["pieces"] if p["key"] == "lyrics")
    assert piece["state"] == "needs_listen" and "nobody has corrected" in piece["summary"]


def test_without_bar_1_the_draft_waits_and_goes_on_when_it_is_known(store, settle, tmp_path):
    draft(store, tmp=tmp_path, bar1=None)
    settle()
    assert store.version(MANLIO, "lyrics.srt") is None
    store.write(MANLIO, "practice/align.yaml", yaml.safe_dump(
        {"source": "x.wav", "anchors": [{"bar": 1, "beat": 1.0, "at": 0.5}]}).encode(),
        author="Ada", base_version=None)
    settle()
    assert read(store, "lyrics.srt")[0].start == 8.5


def test_lyrics_somebody_timed_are_never_written_over_nor_brought_back(client, store, settle,
                                                                       tmp_path):
    mine = lyrics.format_srt([LyricLine(9, 10, "Mio")]).encode()
    row = store.write(MANLIO, "lyrics.srt", mine, author="Ada", base_version=None)
    draft(store, tmp=tmp_path)
    settle()
    assert store.path(MANLIO, "lyrics.srt").read_bytes() == mine
    store.remove(MANLIO, "lyrics.srt", author="Ada", base_version=row.sha256)
    settle()
    assert store.version(MANLIO, "lyrics.srt") is None, "taken away on purpose"


def test_an_old_draft_without_word_times_is_left_for_a_person(client, store, settle):
    store.write(MANLIO, "lyrics.draft.srt", b"1\n00:00:01,000 --> 00:00:14,000\nciao\n",
                author="Ada", base_version=None)
    settle()
    assert store.version(MANLIO, "lyrics.srt") is None


def save(client, rows):
    base = client.get(f"{API}/lyrics").json()["version"]
    got = client.put(f"{API}/lyrics", json={"base_version": base, "cues": [
        {"start": s, "end": e, "text": t} for s, e, t in rows]})
    assert got.status_code == 200, got.text


SONG = [(8, 9, "Io ho lavorato"), (9, 10, "a Roma"), (10.1, 11, "e a Milano")]


def test_lines_chosen_by_hand_stay_and_corrected_words_reach_them(client, store, settle):
    save(client, SONG)
    settle()
    page = client.get(f"{API}/teleprompter").json()
    assert not page["by_hand"] and page["bar_seconds"] == 4.0
    (line,) = page["lines"]
    assert [p["word"] for p in line["parts"]] == [0, 3, 5]
    got = client.put(f"{API}/teleprompter", json={"lyrics": page["lyrics"], "starts": [0, 3]})
    assert got.json()["by_hand"] and len(got.json()["lines"]) == 2
    settle()
    save(client, [(8.5, 9.5, "Io ho lavorato"), (9.5, 10.5, "a ROMA"), (10.6, 11, "e a Milano")])
    settle()
    assert [(c.start, c.text) for c in read(store, PROMPTER_NAME)] == [
        (8.5, "Io ho lavorato"), (9.5, "a ROMA e a Milano")]
    # The site wrote that file last, and the choice is still a person's.
    assert client.get(f"{API}/teleprompter").json()["by_hand"]
    back = client.delete(f"{API}/teleprompter").json()
    assert not back["by_hand"] and len(back["lines"]) == 1
    settle()
    assert len(read(store, PROMPTER_NAME)) == 1


def test_a_choice_made_on_other_lyrics_is_refused(client, settle):
    save(client, SONG)
    old = client.get(f"{API}/teleprompter").json()["lyrics"]
    save(client, SONG[:2])
    got = client.put(f"{API}/teleprompter", json={"lyrics": old, "starts": [0]})
    assert got.status_code == 409 and "choose again" in got.json()["message"]


def test_a_song_without_lyrics_has_an_empty_teleprompter(client):
    assert client.get(f"/api/v1/songs/{TONNO}/teleprompter").json()["lines"] == []


# ── who listens ──────────────────────────────────────────────────────────
PC, EAR = "a" * 32, "b" * 32
ALL = dict.fromkeys(jobs_module.WORKER_KINDS, "")


@pytest.fixture
def sung(songs):
    path = songs / MANLIO / "source" / "a.wav"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF")


def ask(client, kind):
    got = client.post(f"{API}/jobs", json={"kind": kind, "params": {}})
    assert got.status_code == 201, got.text


def test_the_listener_on_the_server_does_not_pass_for_the_pc(client, sung):
    jobs = client.app.state.jobs
    jobs.hello(PC, {**ALL, "lyrics_draft": "Not installed."})
    jobs.hello(EAR, {"lyrics_draft": ""})
    assert jobs.cannot("lyrics_draft") == "" and jobs.cannot("stems") == ""
    seen = client.get(f"{API}/jobs").json()
    assert seen["worker"]["online"] and seen["kinds"]["lyrics_draft"]["worker"]["online"]
    with jobs._change() as db:
        db.get(jobs_module.Worker, PC).seen = 0
    seen = client.get(f"{API}/jobs").json()
    assert not seen["worker"]["online"] and not seen["kinds"]["stems"]["worker"]["online"]
    assert seen["kinds"]["lyrics_draft"]["worker"]["online"]


def test_the_words_wait_until_the_voice_is_split_off(client, sung):
    jobs = client.app.state.jobs
    ask(client, "stems")
    ask(client, "lyrics_draft")
    assert jobs.claim(EAR, {"lyrics_draft": ""}) is None
    task = jobs.claim(PC, ALL)
    assert task["kind"] == "stems"
    jobs.cancel(task["id"])
    assert jobs.claim(EAR, {"lyrics_draft": ""})["kind"] == "lyrics_draft"




# ── a count-in changed after a rehearsal ─────────────────────────────────
def test_a_longer_count_in_moves_every_word_with_it(client, store, settle):
    got = client.put(f"{API}/lyrics", json={"base_version": None, "cues": [
        {"start": 8, "end": 9, "text": "Uno"}, {"start": 9, "end": 10, "text": "due"}],
        "timed_on": {"path": "render/manlio.wav", "bar1": None}})
    assert got.status_code == 200, got.text
    facts = {"base_version": client.get(API).json()["version"], "count_in_bars": 4}
    assert client.patch(f"{API}/facts", json=facts).status_code == 200
    settle()
    assert [c.start for c in read(store, "lyrics.srt")] == [16, 17]
    assert read(store, PROMPTER_NAME)[0].start == 16
    page = client.get(f"{API}/lyrics").json()
    assert page["timed_on"]["count_in"] == page["count_in"] == 16.0
    # Another fact changes nothing about the words.
    version = page["version"]
    facts = {"base_version": client.get(API).json()["version"], "notes": "ciao"}
    client.patch(f"{API}/facts", json=facts)
    assert client.get(f"{API}/lyrics").json()["version"] == version


def test_lyrics_changed_as_the_job_ends_still_reach_the_teleprompter(client, store, settle,
                                                                     monkeypatch):
    """The job has saved its lines and is not yet marked done: a change then must not be lost."""
    kind = jobs_module.KINDS["lyrics_files"]
    run, edited = kind.run, []

    def run_then_edit(job):
        message = run(job)
        if not edited:
            edited.append(True)
            store.write(MANLIO, "lyrics.srt", lyrics.format_srt([LyricLine(9, 10, "Nuovo")])
                        .encode(), author="Ada", base_version=store.version(MANLIO, "lyrics.srt"))
        return message

    monkeypatch.setitem(jobs_module.KINDS, "lyrics_files", replace(kind, run=run_then_edit))
    save(client, SONG)
    settle()
    assert [c.text for c in read(store, PROMPTER_NAME)] == ["Nuovo"]
