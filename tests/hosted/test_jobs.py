"""`hosted/jobs.py`: starting, following, sharing and stopping what the site makes itself."""

from __future__ import annotations

import base64
import threading
import time
import wave

import numpy as np
import pytest
import yaml
from hosted_helpers import MANLIO, MEMBER, SUPERMAN, TONNO
from sqlmodel import Session

from rambass.audio import AudioError, ffmpeg_path
from rambass.hosted import jobs as jobs_module
from rambass.hosted.db.models import Job
from rambass.hosted.jobs import MOVED, JobFailed, Jobs, enqueue, register
from rambass.pieces import pieces_for

API = "/api/v1"
JOBS = f"{API}/songs/{MANLIO}/jobs"


def _ffmpeg() -> bool:
    try:
        return bool(ffmpeg_path())
    except AudioError:
        return False


needs_ffmpeg = pytest.mark.skipif(not _ffmpeg(), reason="needs ffmpeg")


@pytest.fixture
def jobs(client) -> Jobs:
    return client.app.state.jobs


@pytest.fixture
def store(client):
    return client.app.state.store


@pytest.fixture
def kind(monkeypatch):
    """Register a kind for one test only."""
    monkeypatch.setattr(jobs_module, "KINDS", dict(jobs_module.KINDS))
    return register


def begin(client, kind, params=None, ref=MANLIO):
    return client.post(f"{API}/songs/{ref}/jobs", json={"kind": kind, "params": params or {}})


def finished(client, jobs, job_id) -> dict:
    assert jobs.wait_idle()
    return client.get(f"{API}/jobs/{job_id}").json()


def rename(store, **values):
    def edit(song):
        for name, value in values.items():
            setattr(song, name, value)
    store.edit_song(MANLIO, edit, author="B", base_version=store.version(MANLIO, "song.yaml"))


def test_the_count_in_and_the_click_are_made_and_noted(client, jobs, store):
    made = begin(client, "count_in")
    assert made.status_code == 201
    body = made.json()
    assert (body["ref"], body["kind"], body["where"], body["author"]) == (
        MANLIO, "count_in", "server", "A")
    assert body["state"] in ("waiting", "running")
    done = finished(client, jobs, body["id"])
    assert (done["state"], done["progress"], done["message"]) == (
        "done", 1, "The count-in and the rehearsal click are ready.")
    assert done["started_at"] and done["finished_at"]
    with wave.open(str(store.path(MANLIO, "render/sticks.wav"))) as sticks:
        assert (sticks.getframerate(), sticks.getsampwidth()) == (48000, 2)
        # Two bars of four at 60 BPM and a little for the last click to ring.
        assert sticks.getnframes() / 48000 == pytest.approx(8, abs=0.5)
    row = store.history(MANLIO, "render/click.wav")[0]
    assert (row.source, row.author) == ("job", "A")
    stamps = yaml.safe_load(store.path(MANLIO, "provenance.yaml").read_text(encoding="utf-8"))
    assert "render/click.wav" in stamps
    piece = next(p for p in pieces_for(store.song(*MANLIO.split("/"))) if p.key == "count_in")
    assert piece.state == "needs_listen"


def test_no_length_no_click_and_an_a_cappella_no_count_in(client, jobs, store):
    rename(store, bars=0)
    done = finished(client, jobs, begin(client, "count_in").json()["id"])
    assert "how many bars" in done["message"]
    assert store.version(MANLIO, "render/click.wav") is None
    refused = begin(client, "count_in", ref=TONNO)
    assert refused.status_code == 400 and "without a count-in" in refused.json()["message"]
    assert begin(client, "nonsense").json()["error"] == "unknown_kind"


def test_a_length_that_cannot_be_right_is_refused(client, store):
    rename(store, bars=500)
    assert "Check the tempo" in begin(client, "count_in").json()["message"]


@needs_ffmpeg
def test_the_title_card(client, jobs, store):
    done = finished(client, jobs, begin(client, "title_card").json()["id"])
    assert done["state"] == "done", done
    data = store.path(MANLIO, "video/manlio-card.png").read_bytes()
    assert data.startswith(b"\x89PNG") and len(data) > 5000


def test_everybody_shares_one_job_and_only_one_runs(client, member, jobs, kind):
    go, running, most = threading.Event(), [], []

    def slow(run):
        running.append(run.ref)
        most.append(len(running))
        run.progress(0.5, "Halfway.")
        go.wait(10)
        running.remove(run.ref)

    kind("slow", slow, "Slow thing")
    first = begin(client, "slow").json()
    again = begin(member, "slow").json()
    other = begin(member, "slow", ref=SUPERMAN).json()
    assert again["id"] == first["id"] != other["id"]
    wait_for(lambda: client.get(f"{API}/jobs/{first['id']}").json()["message"] == "Halfway.")
    listed = client.get(JOBS).json()
    assert [(j["kind"], j["state"], j["progress"]) for j in listed["jobs"]] == [
        ("slow", "running", 0.5)]
    assert listed["kinds"]["slow"] == {"title": "Slow thing", "where": "server", "can": True,
                                       "why": ""}
    assert listed["worker"] == {"online": False, "last_seen": None}
    go.set()
    assert finished(client, jobs, other["id"])["state"] == "done"
    assert max(most) == 1


def wait_for(test, timeout=10):
    end = time.monotonic() + timeout
    while not test():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_a_song_changed_meanwhile_is_made_again_from_the_change(client, jobs, store, kind):
    seen = []

    def make(run):
        seen.append(run.song.title)
        if len(seen) == 1:
            rename(store, title="New name")
        run.save(data={"lyrics.txt": run.song.title.encode()})

    kind("copy", make)
    assert finished(client, jobs, begin(client, "copy").json()["id"])["state"] == "done"
    assert seen == ["Manlio", "New name"]
    assert store.path(MANLIO, "lyrics.txt").read_text() == "New name"


def test_a_song_that_never_stops_changing(client, jobs, store, kind):
    def make(run):
        rename(store, title=run.song.title + "!")
        run.save(data={"lyrics.txt": b"old"})

    kind("copy", make)
    done = finished(client, jobs, begin(client, "copy").json()["id"])
    assert (done["state"], done["message"]) == ("failed", MOVED)
    assert store.version(MANLIO, "lyrics.txt") is None


def test_a_field_that_does_not_matter_does_not_matter(client, jobs, store, kind):
    seen = []

    def make(run):
        seen.append(1)
        rename(store, notes="louder")
        run.save(data={"lyrics.txt": b"x"})

    kind("copy", make, fields=("tempo",))
    assert finished(client, jobs, begin(client, "copy").json()["id"])["state"] == "done"
    assert seen == [1]


def test_somebodys_newer_result_is_never_written_over(client, jobs, store, kind):
    def make(run):
        store.write(MANLIO, "lyrics.txt", b"by hand", author="Vik", base_version=None)
        run.save(data={"lyrics.txt": b"by machine"})

    kind("copy", make)
    done = finished(client, jobs, begin(client, "copy").json()["id"])
    assert done["state"] == "failed" and "Vik" in done["message"]
    assert store.path(MANLIO, "lyrics.txt").read_bytes() == b"by hand"


def test_asking_again_with_a_change_while_it_runs_makes_it_once_more(client, jobs, kind):
    go, seen = threading.Event(), []

    def make(run):
        seen.append(run.params)
        go.wait(10)

    kind("slow", make)
    first = begin(client, "slow", {"n": 1}).json()
    wait_for(lambda: seen)
    assert begin(client, "slow", {"n": 1}).json()["id"] == first["id"]
    assert begin(client, "slow", {"n": 2}).json()["id"] == first["id"]
    go.set()
    assert finished(client, jobs, first["id"])["state"] == "done"
    assert seen == [{"n": 1}, {"n": 2}]


def test_stopping_one(client, member, jobs, store, kind):
    go, started = threading.Event(), threading.Event()

    def make(run):
        started.set()
        go.wait(10)
        run.save(data={"lyrics.txt": b"x"})

    kind("slow", make)
    job = begin(client, "slow").json()
    assert started.wait(10)
    assert member.delete(f"{API}/jobs/{job['id']}").json()["state"] == "cancelled"
    go.set()
    done = finished(client, jobs, job["id"])
    assert done["state"] == "cancelled" and store.version(MANLIO, "lyrics.txt") is None


def test_failures_in_words(client, jobs, kind):
    def person(_run):
        raise JobFailed("Bar 3 is missing.")

    def machine(_run):
        raise RuntimeError("C:/secret/path exploded")

    kind("person", person)
    kind("machine", machine)
    assert finished(client, jobs, begin(client, "person").json()["id"])["message"] == (
        "Bar 3 is missing.")
    broke = finished(client, jobs, begin(client, "machine").json()["id"])
    assert broke["state"] == "failed" and "secret" not in broke["message"]


def test_a_restart_makes_what_it_cut_off_again_but_not_for_ever(client, engine, jobs, kind):
    seen = []
    kind("slow", lambda run: seen.append(run.ref))
    with Session(engine) as db:
        db.add(Job(id="cut", ref=MANLIO, kind="slow", place="server", state="running", author="A",
                   attempts=1))
        db.add(Job(id="bad", ref=SUPERMAN, kind="slow", place="server", state="running",
                   author="A", attempts=3))
        db.commit()
    jobs.start()
    assert finished(client, jobs, "cut")["state"] == "done"
    assert client.get(f"{API}/jobs/bad").json()["state"] == "failed"
    assert seen == [MANLIO]


def test_the_function_other_code_calls(client, jobs, kind):
    kind("quick", lambda _run: "Ready.")
    job = enqueue(client.app, MANLIO, "quick", {}, "A")
    assert finished(client, jobs, job.id)["message"] == "Ready."


def test_who_may(anonymous, client):
    from fastapi.testclient import TestClient
    fresh = TestClient(client.app, base_url="https://live.test")
    assert fresh.get(JOBS).status_code == 401
    assert fresh.post(JOBS, json={"kind": "count_in"}).status_code == 401
    assert fresh.get(f"{API}/worker").status_code == 401
    assert client.get(f"{API}/songs/tutti-in-fila/99-x/jobs").status_code == 404
    assert client.get(f"{API}/jobs/nope").status_code == 404
    assert MEMBER  # the member fixture covers the rest


# ── the outline of a recording ───────────────────────────────────────────
def tone(path, seconds=2.0, rate=48000):
    t = np.arange(int(seconds * rate)) / rate
    loud = np.where(t < seconds / 2, 0.0, 0.5)
    samples = (np.sin(2 * np.pi * 200 * t) * loud * 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.tobytes())


@needs_ffmpeg
def test_the_outline_shows_where_the_sound_is(client, songs):
    tone(songs / MANLIO / "render" / "manlio.wav")
    url = f"{API}/songs/{MANLIO}/peaks?path=render/manlio.wav"
    body = client.get(url).json()
    assert (body["rate"], body["seconds"]) == (200, 2.0)
    pairs = np.frombuffer(base64.b64decode(body["peaks"]), dtype=np.int8).reshape(-1, 2)
    assert len(pairs) == 400
    assert abs(pairs[:195]).max() <= 1
    # Half of full scale, and the sound starts within one pair of where it does.
    assert pairs[205:, 1].max() == pytest.approx(63, abs=3)
    assert abs(int(np.argmax(pairs[:, 1] > 20)) - 200) <= 1


def test_the_outline_of_what_is_not_there_or_not_sound(client, songs):
    url = f"{API}/songs/{MANLIO}/peaks"
    assert client.get(url, params={"path": "render/x.wav"}).status_code == 404
    assert client.get(url, params={"path": "song.yaml"}).json()["error"] == "not_audio"
    assert client.get(url, params={"path": "../x.wav"}).status_code in (404, 422)


def test_an_outline_that_takes_long_is_asked_for_again(client, songs, monkeypatch):
    from rambass.hosted.routers import jobs as router
    go = threading.Event()
    (songs / MANLIO / "render" / "manlio.wav").write_bytes(b"RIFF")
    peaks = client.app.state.peaks
    peaks.measure = lambda _path: go.wait(10) and {"rate": 200, "seconds": 0, "peaks": ""}
    monkeypatch.setattr(router, "PATIENCE_S", 0.05)
    url = f"{API}/songs/{MANLIO}/peaks?path=render/manlio.wav"
    first = client.get(url)
    assert (first.status_code, first.json()["status"]) == (202, "preparing")
    go.set()
    wait_for(lambda: client.get(url).status_code == 200)


def test_a_damaged_recording(client, songs):
    (songs / MANLIO / "render" / "manlio.wav").write_bytes(b"RIFF-no")

    def broken(_path):
        raise AudioError("no")

    client.app.state.peaks.measure = broken
    got = client.get(f"{API}/songs/{MANLIO}/peaks?path=render/manlio.wav")
    assert (got.status_code, got.json()["error"]) == (422, "peaks_failed")


# ── the click keeps itself current ───────────────────────────────────────
def with_a_click(client, jobs, store):
    finished(client, jobs, begin(client, "count_in").json()["id"])
    return store.version(MANLIO, "render/click.wav")


def seconds(store, path):
    with wave.open(str(store.path(MANLIO, path))) as made:
        return made.getnframes() / made.getframerate()


def test_a_new_tempo_remakes_the_click_by_itself(client, jobs, store):
    """Paolo, 2026-12-29: the click stayed at 116.03 after the song went to 116, and drifts from
    the first bar on. Only the click: the sticks are the Reaper project's to keep."""
    old = with_a_click(client, jobs, store)
    before = seconds(store, "render/click.wav")
    rename(store, bpm=120.0)
    assert jobs.wait_idle()
    assert store.version(MANLIO, "render/click.wav") != old
    assert seconds(store, "render/click.wav") < before


def test_a_click_somebody_uploaded_is_never_replaced(client, jobs, store):
    with_a_click(client, jobs, store)
    mine = store.path(MANLIO, "render/click.wav").read_bytes()[:-4000]
    store.write(MANLIO, "render/click.wav", mine, author="B",
                base_version=store.version(MANLIO, "render/click.wav"))
    rename(store, bpm=120.0)
    assert jobs.wait_idle()
    assert store.path(MANLIO, "render/click.wav").read_bytes() == mine


def test_a_click_that_fell_behind_is_remade_when_the_site_starts(client, jobs, store,
                                                                 monkeypatch):
    old = with_a_click(client, jobs, store)
    monkeypatch.setattr(jobs_module, "WATCHERS", [])
    rename(store, bpm=120.0)
    assert jobs.wait_idle() and store.version(MANLIO, "render/click.wav") == old
    jobs.start()
    assert jobs.wait_idle()
    assert store.version(MANLIO, "render/click.wav") != old


def test_no_click_is_made_where_there_was_none(client, jobs, store):
    rename(store, bpm=120.0)
    assert jobs.wait_idle()
    assert store.version(MANLIO, "render/click.wav") is None


def test_a_song_with_no_length_gets_a_click_as_far_as_its_beat_map_goes(client, jobs, store):
    rename(store, bars=0)
    store.write(MANLIO, "practice/align.yaml",
                b"bars: 20\nanchors:\n  - {bar: 1, at: 0.4}\n  - {bar: 2, at: 4.4}\n",
                author="B", base_version=store.version(MANLIO, "practice/align.yaml"))
    done = finished(client, jobs, begin(client, "count_in").json()["id"])
    assert done["message"] == "The count-in and the rehearsal click are ready."
    # Twenty bars of four at 60 BPM.
    assert seconds(store, "render/click.wav") == pytest.approx(81, abs=0.5)  # and the ring-out
