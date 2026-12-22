"""What the review of the editors and jobs found, held down: each of these was wrong once."""

from __future__ import annotations

import json
import subprocess
import time

import pytest
from hosted_helpers import MANLIO, SUPERMAN, TONNO
from test_drums_api import FREE, URL, hits, save, show
from test_drums_build import CONSOLIDATED, SCRATCH, commands, make
from test_drums_build import project as project  # noqa: F401 -- a fixture
from test_jobs import begin, finished, kind, needs_ffmpeg  # noqa: F401 -- a fixture
from test_lyrics_api import CUES, put
from test_worker import (  # noqa: F401 -- fixtures
    ALL,
    CLI,
    ID,
    STEMS,
    _quick,
    ask,
    bearer,
    claim,
    job,
    pc,
    recording,
    site,
    sound,
    store,
)

from rambass import worker
from rambass.audio import ffmpeg_path
from rambass.hosted import store as store_module
from rambass.hosted.drum_jobs import build
from rambass.manifest import Section, load_song, save_song
from rambass.pieces import pieces_for

API = "/api/v1"
MPD = """<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT1S"
 profiles="urn:mpeg:dash:profile:isoff-main:2011"><Period><AdaptationSet mimeType="audio/mp4">
<Representation id="1" bandwidth="1000"><BaseURL>{secret}</BaseURL><SegmentBase/></Representation>
</AdaptationSet></Period></MPD>"""


# ── recordings that are playlists ────────────────────────────────────────
def _playlist(tmp_path, target):
    """A file called .wav that tells ffmpeg to open another file of this PC."""
    secret = tmp_path / "secret.m4a"
    subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i",
                    "sine=duration=1", "-c:a", "aac", "-movflags", "+dash+faststart",
                    str(secret)], check=True, capture_output=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(MPD.format(secret=secret.name), encoding="utf-8")
    (target.parent / secret.name).write_bytes(secret.read_bytes())


@needs_ffmpeg
def test_the_worker_does_not_open_a_playlist_called_wav(client, pc, songs, store, tmp_path):  # noqa: F811
    path = songs / MANLIO / "source" / "manlio.wav"
    path.parent.mkdir(exist_ok=True)
    path.write_text(MPD.format(secret="secret.m4a"), encoding="utf-8")
    job_id = ask(client)
    pc("pathlib.Path('../ran').write_text('x')\n" + STEMS).loop(once=True)
    done = job(client, job_id)
    assert done["state"] == "failed" and "is not a recording" in done["message"], done
    assert not (tmp_path / "work" / "ran").exists()  # nothing was started on it


# ── a finish that was cut off half way ───────────────────────────────────
def test_a_finish_that_broke_between_two_files_can_be_repeated(client, pc, recording,  # noqa: F811
                                                              store, monkeypatch):  # noqa: F811
    job_id = ask(client, params={"only_drums": True})
    real, broke = store.write, []

    def once_bad(ref, path, *args, **kwargs):
        if path == "stems/no_drums.wav" and not broke:
            broke.append(1)
            raise OSError("the disk went away")
        return real(ref, path, *args, **kwargs)

    monkeypatch.setattr(store, "write", once_bad)
    mine = pc(STEMS + "(song / 'stems' / 'no_drums.wav').write_bytes(b'band')\n"
              "(song / 'provenance.yaml').write_text('stems/drums.wav: {step: stems}\\n')")
    client.app.debug = False
    mine.loop(once=True)
    assert broke
    done = job(client, job_id)
    assert (done["state"], done["message"]) == ("done", "Done."), mine.said
    assert store.path(MANLIO, "stems/drums.wav").read_bytes() == b"drums" * 10
    assert store.path(MANLIO, "stems/no_drums.wav").read_bytes() == b"band"
    assert "stems/drums.wav" in store.path(MANLIO, "provenance.yaml").read_text()
    assert len(store.history(MANLIO, "stems/drums.wav")) == 1


def test_repeating_a_finish_whose_output_is_also_an_input(client, cli_token, pc, songs,  # noqa: F811
                                                         store, monkeypatch):  # noqa: F811
    """Writing out the drums reads `practice/align.yaml` and may write it."""
    sound(songs / MANLIO / "stems" / "drums.wav")
    (songs / MANLIO / "practice").mkdir(exist_ok=True)
    (songs / MANLIO / "practice" / "align.yaml").write_text("anchors: []\n")
    job_id = ask(client, "drums_transcribe")
    real, broke = store.write, []

    def once_bad(ref, path, *args, **kwargs):
        if path == "provenance.yaml" or broke:
            return real(ref, path, *args, **kwargs)
        row = real(ref, path, *args, **kwargs)
        if path == "practice/align.yaml":
            broke.append(1)
            raise OSError("cut off")
        return row

    monkeypatch.setattr(store, "write", once_bad)
    mine = pc("(song / 'midi').mkdir(exist_ok=True)\n"
              "(song / 'midi/drums-raw.mid').write_bytes(b'MThd')\n"
              "(song / 'practice/align.yaml').write_text('anchors: [1]\\n')\n")
    mine.loop(once=True)
    assert broke and job(client, job_id)["state"] == "done", job(client, job_id)


# ── the queue ────────────────────────────────────────────────────────────
def test_asking_again_does_not_forget_what_was_asked_first(client, kind):  # noqa: F811
    """A save right after "Even out the sections" asks for a plain rebuild of the same part."""
    jobs = client.app.state.jobs
    kind("drums_rebuild", lambda run: "", "Rebuild")
    jobs._start = lambda: None  # it stays in the queue
    jobs.enqueue(MANLIO, "drums_rebuild", {"even_out": True}, "A")
    row = jobs.enqueue(MANLIO, "drums_rebuild", {}, "B")
    assert json.loads(row.params) == {"even_out": True}
    row = jobs.enqueue(MANLIO, "drums_rebuild", {"replace": True}, "B")
    assert json.loads(row.params) == {"even_out": True, "replace": True}


def test_closing_the_worker_is_not_a_failed_try(client, cli_token, recording):  # noqa: F811
    job_id = ask(client)
    for _evening in range(5):
        assert claim(client, cli_token)["id"] == job_id
        client.post(f"{CLI}/jobs/{job_id}/fail", headers=bearer(cli_token), json={
            "worker": ID, "message": worker.GOOD_BYE, "again": True, "closing": True})
        assert job(client, job_id)["state"] == "waiting"


def test_a_job_that_keeps_coming_back_is_given_up_with_its_own_reason(client, cli_token,
                                                                     recording):  # noqa: F811
    job_id = ask(client)
    for _try in range(3):
        assert claim(client, cli_token)["id"] == job_id
        client.post(f"{CLI}/jobs/{job_id}/fail", headers=bearer(cli_token),
                    json={"worker": ID, "message": "The song was changed.", "again": True})
    done = job(client, job_id)
    assert (done["state"], done["message"]) == ("failed", "The song was changed.")


def test_a_late_sign_of_life_does_not_stop_the_next_job(client, pc, recording, songs,  # noqa: F811
                                                       monkeypatch):
    sound(songs / SUPERMAN / "source" / "superman.wav")
    first = ask(client)
    monkeypatch.setattr(worker, "BEAT_JOIN_S", 0.05)
    mine = pc("time.sleep(0.4)\n" + STEMS)
    real, late = mine._mine, []

    def slow(method, path, body):
        if path.endswith("heartbeat") and first in path:
            time.sleep(0.8)  # the answer is on its way while the job ends and the next begins
            late.append(1)
            raise worker.Gone
        return real(method, path, body)

    monkeypatch.setattr(mine, "_mine", slow)
    second = ask(client, ref=SUPERMAN)
    mine.loop(once=True)
    assert late and job(client, first)["state"] == "done"
    assert job(client, second)["state"] == "done", mine.said


# ── room on the disk ─────────────────────────────────────────────────────
def test_the_big_version_replaced_longest_ago_goes_first(client, store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store_module, "BLOB_LIMIT", 4)
    path = "render/base.wav"
    row = {}
    for ref, data in ((MANLIO, b"manlio one"), (SUPERMAN, b"superman one"),
                      (SUPERMAN, b"superman two"), (MANLIO, b"manlio two")):
        row[data] = store.write(ref, path, data, author="A", base_version=store.version(ref, path))
    assert store.drop_oldest()
    assert store.blob(row[b"superman one"].sha256) is None  # replaced before Manlio's was
    assert store.blob(row[b"manlio one"].sha256) is not None
    assert store.drop_oldest() and store.blob(row[b"manlio one"].sha256) is None
    assert not store.drop_oldest()


# ── lyrics ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("junk", ["<a " * 80_000, "{\\" * 80_000, "<font " + "x" * 240_000],
                         ids=["tags", "braces", "one tag"])
def test_a_file_made_to_keep_the_site_busy_is_answered_at_once(client, junk):
    text = f"1\n00:00:01,000 --> 00:00:02,000\n{junk}\n"
    begun = time.monotonic()
    got = client.post(f"{API}/songs/{MANLIO}/lyrics/import", json={"name": "x.srt", "text": text})
    assert time.monotonic() - begun < 2
    assert got.status_code == 422 and "too long" in got.json()["message"]


def test_what_the_lines_were_timed_on_can_be_saved_alone(client, store):  # noqa: F811
    on = {"path": "source/manlio.wav", "bar1": 1.5, "count_in": 6.0}
    first = put(client, timed_on=on).json()["version"]
    url = f"{API}/songs/{MANLIO}/lyrics"
    assert client.get(url).json()["timed_on"]["count_in"] == 6.0
    again = put(client, base=first, timed_on={**on, "count_in": 8.0})
    assert again.json()["version"] == first
    assert client.get(url).json()["timed_on"] == {**on, "count_in": 8.0}
    assert len(store.history(MANLIO, "lyrics.srt")) == 2
    put(client, base=first, timed_on={**on, "count_in": 8.0})  # and nothing new says nothing
    put(client, base=first)
    assert len(store.history(MANLIO, "lyrics.srt")) == 2
    assert client.get(url).json()["timed_on"]["count_in"] == 8.0
    changed = put(client, [{**CUES[0], "text": "altro"}], base=first, timed_on=on)
    assert changed.status_code == 200


# ── the drum grid ────────────────────────────────────────────────────────
def test_with_no_length_the_last_section_goes_to_the_last_hit(client, data_dir):
    make(data_dir, bars=0, sections=[Section("intro", 1), Section("verse", 3)],
         drum_additions=[], drum_removals=[])
    page = show(client)
    assert page["bars"] == 0  # still not known
    last = page["sections"][-1]
    assert last["end_bar"] == 19  # the take has its last hit in bar 18
    assert any(bar == 18 for bar, *_ in hits(page))
    assert client.put(f"{URL}/done", json={"bar": 3, "beat": 1, "done": True}).status_code == 200


def test_an_empty_grid_without_a_length_still_has_its_few_bars(client, data_dir):
    make(data_dir, SCRATCH, raw=False, drums_origin="programmed", bars=0, drum_additions=[],
         drum_removals=[], sections=[Section("a", 1)])
    before = show(client, FREE)["sections"][-1]["end_bar"]
    page = save(client, {"kind": "missing-hit", "bar": 40, "beat": 1, "instrument": "kick"},
                url=FREE)
    assert before == 10 and page["sections"][-1]["end_bar"] == 41


def test_one_section_left_is_not_turned_into_one_bar_repeated(client, data_dir, project,  # noqa: F811
                                                             monkeypatch):
    song = make(data_dir)
    commands(monkeypatch, project, song, "clean", "consolidate", "restore")
    assert show(client)["not_evened"] == ""
    song.sections = [Section("song", 1)]
    save_song(song, song.dir)
    song = load_song(song.dir)
    built = build(song, project)
    assert CONSOLIDATED not in built.files and built.before_vote is None
    # The fill in bar 8 is a tom that a vote over the whole song would take out.
    timeline = song.timeline()
    toms = [h for h in built.base.hits if h.instrument == "tom_high"]
    assert toms and {timeline.seconds_to_bar_beat(h.time)[0] for h in toms} == {8}
    assert "only one section" in show(client)["not_evened"]


def test_the_grid_says_when_the_take_is_from_another_tempo(client, data_dir, project,  # noqa: F811
                                                          monkeypatch):
    from rambass import provenance

    song = make(data_dir)
    provenance.stamp(song, song.path("midi", "drums-raw.mid"), step="drums transcribe", inputs=[])
    assert show(client)["take_behind"] is False
    song.bpm = 118.0
    save_song(song, song.dir)
    assert show(client)["take_behind"] is True


# ── songs without words, and the recording ───────────────────────────────
def piece(page, key):
    return next(p for p in page["pieces"] if p["key"] == key)


def test_a_song_without_words_needs_a_title_card(client, songs):
    url = f"{API}/songs/{MANLIO}"
    page = client.get(url).json()
    assert (page["no_words"], page["title_only"]) == (False, False)
    page = client.put(f"{url}/no-words", json={"base_version": page["version"],
                                                "no_words": True}).json()
    assert (page["no_words"], page["title_only"]) == (True, True)
    lyrics = piece(page, "lyrics")
    assert (lyrics["state"], lyrics["blocked_by"]) == ("needs_listen", [])
    assert lyrics["summary"] == "This song has no words."
    assert piece(page, "video")["summary"] == "No title card yet."
    assert piece(page, "video")["upload"]["path"] == "video/manlio-card.png"
    offer = client.get(f"{url}/jobs").json()["kinds"]
    assert offer["video"]["why"] == "This song only needs a title card."
    assert offer["title_card"]["can"]
    card = songs / MANLIO / "video" / "manlio-card.png"
    card.parent.mkdir(exist_ok=True)
    card.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\0IEND\xaeB`\x82")
    page = client.get(url).json()
    assert piece(page, "video")["state"] == "needs_listen"
    # Words that are timed count more than the tick.
    put(client)
    page = client.get(url).json()
    assert page["title_only"] is False and "timed" in piece(page, "lyrics")["summary"]
    back = client.put(f"{url}/no-words", json={"base_version": page["version"],
                                               "no_words": False}).json()
    assert back["no_words"] is False
    stale = client.put(f"{url}/no-words", json={"base_version": page["version"],
                                                "no_words": True})
    assert stale.status_code == 409


def test_saying_nothing_about_words_changes_nothing(songs):
    song = load_song(songs / MANLIO)
    before = {p.key: p.fingerprint for p in pieces_for(song)}
    assert "no_words" not in song.to_dict()["video"]
    song.no_words = True
    save_song(song, song.dir)
    assert load_song(song.dir).no_words is True
    after = {p.key: p.fingerprint for p in pieces_for(load_song(song.dir))}
    assert {k for k in before if before[k] != after[k]} == {"lyrics", "video", "rehearsed"}


def test_the_recording_can_always_be_sent(client, songs):
    url = f"{API}/songs/{SUPERMAN}"  # it has a backing track, so no piece is blocked
    place = client.get(url).json()["recording"]
    assert (place["path"], place["base_version"]) == ("source/superman", None)
    assert ".mp3" in place["accept"]
    file = songs / SUPERMAN / "source" / "Old Take.mp3"
    file.parent.mkdir(exist_ok=True)
    file.write_bytes(b"x")
    place = client.get(url).json()["recording"]
    assert (place["path"], place["accept"]) == ("source/Old Take.mp3", [".mp3"])
    assert place["base_version"]
    assert client.get(f"{API}/songs/{TONNO}").json()["recording"] is None


# ── the show ─────────────────────────────────────────────────────────────
def test_leftover_files_the_song_does_not_use_stay_out_of_the_show(songs):
    from rambass.reaper import build_setlist_script, song_artifacts

    song = load_song(songs / MANLIO)
    song.gx100_not_needed, song.count_in_bars = True, 0
    for name in ("render/sticks.wav", "midi/gx100.mid"):
        song.path(name).parent.mkdir(exist_ok=True)
        song.path(name).write_bytes(b"left over")
    assert not {"sticks", "gx100"} & set(song_artifacts(song))
    script = build_setlist_script([song], measure=None).render()
    assert "sticks.wav" not in script and "gx100.mid" not in script
    count_in = next(p for p in pieces_for(song) if p.key == "count_in")
    assert count_in.summary == "This song starts without a count-in."
    assert "still" in count_in.warnings[0]
    song.gx100_not_needed, song.count_in_bars = False, 2
    assert {"sticks", "gx100"} <= set(song_artifacts(song))
