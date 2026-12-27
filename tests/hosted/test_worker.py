"""`rambass worker` against a real server on this machine, with a stand-in for the heavy command.

What is held down here: the PC's lost connections, a restart in the middle, a song that changes
meanwhile, somebody pressing Stop, a silent drum plug-in, and that nothing the site sends can
become a command or a path outside the work folder."""

from __future__ import annotations

import json
import sys
import threading
import time
import wave

import numpy as np
import pytest
import uvicorn
import yaml
from hosted_helpers import MANLIO, SUPERMAN, TONNO

from rambass import cli, remote, worker
from rambass.audio import AudioError, ffprobe_path
from rambass.hosted import jobs as jobs_module
from rambass.manifest import MANIFEST_NAME, load_song
from rambass.worker import WORKER_KINDS, Failed, Worker, check_params

API = "/api/v1"
CLI = f"{API}/cli/worker"
ALL = dict.fromkeys(WORKER_KINDS, "")
ID = "a" * 32
OTHER = "b" * 32


@pytest.fixture
def site(client):
    server = uvicorn.Server(uvicorn.Config(client.app, port=0, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(5)


@pytest.fixture
def store(client):
    return client.app.state.store


@pytest.fixture(autouse=True)
def _quick(monkeypatch):
    monkeypatch.setattr(remote, "RETRY_WAIT", 0)
    monkeypatch.setattr(worker, "WAITS", (0.01,))
    monkeypatch.setattr(worker, "BEAT_EVERY_S", 0.05)
    try:
        ffprobe_path()
    except AudioError:  # the stand-in commands here do not need it either
        monkeypatch.setattr(worker, "only_sound", lambda path: None)


def sound(path, level=0.5, seconds=0.2):
    path.parent.mkdir(parents=True, exist_ok=True)
    samples = (np.sin(np.arange(int(8000 * seconds)) / 5) * level * 32767).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(samples.tobytes())


@pytest.fixture
def recording(songs):
    path = songs / MANLIO / "source" / "manlio.wav"
    sound(path)
    return path


@pytest.fixture
def pc(site, cli_token, tmp_path):
    """Make a worker whose heavy command is `script`, run in the work folder like the real one."""
    def _make(script: str, kinds=None) -> Worker:
        file = tmp_path / "heavy.py"
        file.write_text("import sys, time, pathlib\n"
                        "song = next(pathlib.Path('songs').glob('*/*'))\n"
                        + script, encoding="utf-8")
        said = []
        made = Worker(remote.Client(site, cli_token), folder(tmp_path), None, said.append,
                      dict(kinds or ALL), command=lambda argv: [sys.executable, str(file), *argv])
        made.said = said
        return made
    return _make


def folder(tmp_path):
    path = tmp_path / "work"
    path.mkdir(exist_ok=True)
    return path


STEMS = """
for name in ('drums', 'bass', 'other', 'vocals'):
    (song / 'stems').mkdir(exist_ok=True)
    (song / 'stems' / f'{name}.wav').write_bytes(name.encode() * 10)
"""


def ask(client, kind="stems", params=None, ref=MANLIO):
    got = client.post(f"{API}/songs/{ref}/jobs", json={"kind": kind, "params": params or {}})
    assert got.status_code == 201, got.text
    return got.json()["id"]


def job(client, job_id):
    return client.get(f"{API}/jobs/{job_id}").json()


# ── the whole way ────────────────────────────────────────────────────────
def test_the_result_lands_in_the_song_under_the_name_of_who_asked(client, member, pc, recording,
                                                                 store, tmp_path):
    job_id = ask(member)
    assert job(client, job_id)["state"] == "waiting"
    pc(STEMS + "print(sys.argv[1:])").loop(once=True)
    done = job(client, job_id)
    assert (done["state"], done["message"], done["progress"]) == ("done", "Done.", 1)
    assert store.path(MANLIO, "stems/bass.wav").read_bytes() == b"bass" * 10
    row = store.history(MANLIO, "stems/bass.wav")[0]
    assert (row.author, row.source) == ("B", "job")
    # The command got the song by its name, inside a folder with nothing else in it.
    assert "['stems', 'tutti-in-fila/09-manlio']" in (
        tmp_path / "work" / "last-job.txt").read_text()
    seen = client.get(f"{API}/worker").json()
    assert seen["online"] and seen["last_seen"]


def test_how_it_was_made_goes_along(client, pc, recording, store):
    ask(client)
    pc(STEMS + "(song / 'provenance.yaml').write_text("
       "'stems/drums.wav: {step: stems, self: abc}\\nmidi/other.mid: {step: x}\\n')"
       ).loop(once=True)
    stamps = yaml.safe_load(store.path(MANLIO, "provenance.yaml").read_text(encoding="utf-8"))
    assert stamps == {"stems/drums.wav": {"step": "stems", "self": "abc"}}


def test_a_connection_that_keeps_dropping(client, pc, recording, store, monkeypatch):
    with wave.open(str(recording), "wb") as out:
        out.setparams((1, 2, 8000, 0, "NONE", ""))
        out.writeframes(np.random.default_rng(1).integers(0, 255, 400_000, np.uint8).tobytes())
    data = recording.read_bytes()
    job_id = ask(client)
    monkeypatch.setattr(remote, "CHUNK", 64_000)
    monkeypatch.setattr(client.app.state.uploads, "chunk_size", 7)
    mine = pc(STEMS)
    real, calls, ranges = mine.client._open, [], []

    class Cut:
        """Half of an answer, and then nothing."""
        def __init__(self, inner):
            self.inner, self.left = inner, 150_000
            self.status, self.headers = inner.status, inner.headers

        def read(self, size=-1):
            if self.left <= 0:
                raise ConnectionResetError("gone")
            block = self.inner.read(size)
            self.left -= len(block)
            return block

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.inner.close()

    def flaky(method, path, **options):
        calls.append(path)
        if path != "/worker/claim" and len(calls) % 3 == 0:
            raise remote.RemoteError("cannot reach the site")
        response = real(method, path, **options)
        if path == "/file" and "source" in options["query"]["path"]:
            ranges.append((options.get("extra") or {}).get("Range"))
            return Cut(response)
        return response

    monkeypatch.setattr(mine.client, "_open", flaky)
    mine.loop(once=True)
    assert job(client, job_id)["state"] == "done", mine.said
    assert store.path(MANLIO, "stems/vocals.wav").read_bytes() == b"vocals" * 10
    # It went on where it was cut off, and what the command got was whole.
    assert ranges[0] is None and len([r for r in ranges if r]) >= 2
    assert (mine.root / "songs" / MANLIO / "source" / "manlio.wav").read_bytes() == data


def test_a_restart_after_the_heavy_part_only_sends(client, pc, recording, store, monkeypatch):
    job_id = ask(client)
    first = pc(STEMS)

    def power_cut(*_args):
        raise SystemExit

    monkeypatch.setattr(first, "_send", power_cut)
    with pytest.raises(SystemExit):
        first.loop(once=True)
    assert job(client, job_id)["state"] == "running"
    second = pc("raise SystemExit('must not run again')")
    assert second.id == first.id
    second.loop(once=True)
    assert job(client, job_id)["state"] == "done", second.said
    assert store.path(MANLIO, "stems/drums.wav").is_file()


def test_a_song_that_changed_meanwhile_is_not_overwritten(client, pc, recording, store,
                                                          monkeypatch):
    job_id = ask(client)
    mine = pc(STEMS)
    real = mine._send

    def slow(*args):
        store.write(MANLIO, "source/manlio.wav", b"another take", author="Vik",
                    base_version=store.version(MANLIO, "source/manlio.wav"))
        real(*args)

    monkeypatch.setattr(mine, "_send", slow)
    mine.loop(once=True)
    done = job(client, job_id)
    assert done["state"] == "failed" and "changed while" in done["message"]
    assert store.version(MANLIO, "stems/drums.wav") is None


@pytest.mark.parametrize("when", ["before", "after"])
def test_somebody_elses_newer_result_stays(client, pc, recording, store, monkeypatch, when):
    job_id = ask(client)
    mine = pc(STEMS)

    def theirs():
        store.write(MANLIO, "stems/vocals.wav", b"better", author="Vik", base_version=None)

    if when == "before":  # noticed while uploading
        real_send = mine._send
        monkeypatch.setattr(mine, "_send", lambda *a: (theirs(), real_send(*a)))
    else:  # noticed at the very end
        real_mine = mine._mine
        monkeypatch.setattr(mine, "_mine", lambda m, path, body: (
            theirs() if path.endswith("finish") else None, real_mine(m, path, body))[1])
    mine.loop(once=True)
    done = job(client, job_id)
    assert done["state"] == "failed" and "newer version" in done["message"], done
    assert store.path(MANLIO, "stems/vocals.wav").read_bytes() == b"better"
    assert store.version(MANLIO, "stems/drums.wav") is None  # all of it or none of it


def test_progress_and_stop(client, pc, recording, store):
    job_id = ask(client)
    mine = pc("print('50%', flush=True)\ntime.sleep(60)\n" + STEMS)
    thread = threading.Thread(target=mine.loop, args=(True,), daemon=True)
    begun = time.monotonic()
    thread.start()
    while job(client, job_id)["progress"] < 0.1:
        assert time.monotonic() - begun < 20
        time.sleep(0.05)
    # Half of the first of four passes.
    assert job(client, job_id)["progress"] == pytest.approx(0.5 / 4 * 0.95, abs=0.01)
    assert job(client, job_id)["message"] == "Splitting the recording into instruments."
    client.delete(f"{API}/jobs/{job_id}")
    thread.join(20)
    assert not thread.is_alive() and time.monotonic() - begun < 40
    assert job(client, job_id)["state"] == "cancelled"
    assert store.version(MANLIO, "stems/drums.wav") is None


def test_what_went_wrong_in_words_and_never_a_path(client, pc, recording):
    first = ask(client)
    pc("print('rambass: the recording is too short'); sys.exit(2)").loop(once=True)
    assert job(client, first)["message"] == "The recording is too short."
    second = ask(client)
    pc(r"print('no such file C:\\Users\\someone\\x'); sys.exit(2)").loop(once=True)
    assert job(client, second)["message"] == worker.BROKE
    third = ask(client)
    pc("print('fine, but nothing made')").loop(once=True)
    assert job(client, third)["state"] == "failed"


def test_a_silent_drum_kit_is_a_failure_and_is_not_offered_again(client, pc, songs, store):
    midi = songs / MANLIO / "midi" / "drums-restored.mid"
    midi.parent.mkdir(exist_ok=True)
    midi.write_bytes(b"MThd")
    write = ("import wave\n(song / 'qa').mkdir()\n"
             "w = wave.open(str(song / 'qa/candidate.wav'), 'wb')\n"
             "w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)\n"
             "w.writeframes(bytes(16000)); w.close()\n")
    job_id = ask(client, "drums_render")
    mine = pc(write)
    mine.loop(once=True)
    done = job(client, job_id)
    assert done["state"] == "failed" and "plays nothing" in done["message"], mine.said
    assert store.version(MANLIO, "qa/candidate.wav") is None
    refused = client.post(f"{API}/songs/{MANLIO}/jobs", json={"kind": "drums_render"})
    assert refused.status_code == 400 and "plays nothing" in refused.json()["message"]
    offer = client.get(f"{API}/songs/{MANLIO}/jobs").json()["kinds"]["drums_render"]
    assert not offer["can"] and "plays nothing" in offer["why"]


def test_a_draft_without_words_does_not_replace_one_with_words(client, pc, recording, store):
    store.write(MANLIO, "lyrics.draft.srt", b"1\n00:00:01,000 --> 00:00:02,000\nla\n",
                author="A", base_version=None)
    job_id = ask(client, "lyrics_draft")
    pc("(song / 'lyrics.draft.srt').write_text('')").loop(once=True)
    assert job(client, job_id)["message"] == "No words were heard in the recording."
    assert b"la" in store.path(MANLIO, "lyrics.draft.srt").read_bytes()


# ── the site's side ──────────────────────────────────────────────────────
def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def claim(client, token, who=ID, kinds=None):
    got = client.post(f"{CLI}/claim", headers=bearer(token),
                      json={"worker": who, "kinds": ALL if kinds is None else kinds})
    assert got.status_code == 200, got.text
    return got.json()["job"]


def test_only_a_token_opens_the_workers_door(client, cli_token):
    body = {"worker": ID, "kinds": {}}
    assert client.post(f"{CLI}/claim", json=body).status_code == 401  # a session is not enough
    assert client.post(f"{CLI}/claim", json=body, headers=bearer("x")).status_code == 401
    assert claim(client, cli_token) is None


def test_a_worker_gets_what_it_can_do_one_at_a_time(client, cli_token, recording):
    job_id = ask(client)
    assert claim(client, cli_token, kinds={**ALL, "stems": "Not installed."}) is None
    found = claim(client, cli_token)
    assert (found["id"], found["kind"], found["params"]) == (job_id, "stems",
                                                             {"only_drums": False})
    assert [f["path"] for f in found["files"]] == [MANIFEST_NAME, "source/manlio.wav"]
    assert claim(client, cli_token, OTHER) is None


def test_a_worker_that_went_away(client, cli_token, recording, monkeypatch):
    job_id = ask(client)
    claim(client, cli_token)
    monkeypatch.setattr(jobs_module, "LEASE_S", -1)
    waiting = job(client, job_id)
    assert waiting["state"] == "waiting" and "stopped answering" in waiting["message"]
    monkeypatch.setattr(jobs_module, "LEASE_S", 150)
    # It comes back before anybody else asked, and goes on.
    beat = {"worker": ID, "progress": 0.4}
    here = f"{CLI}/jobs/{job_id}/heartbeat"
    assert client.post(here, json=beat, headers=bearer(cli_token)).json()["state"] == "running"
    monkeypatch.setattr(jobs_module, "LEASE_S", -1)
    assert claim(client, cli_token, OTHER)["id"] == job_id
    late = client.post(here, json=beat, headers=bearer(cli_token))
    assert (late.status_code, late.json()["error"]) == (409, "gone")


def test_one_that_brings_the_computer_down_is_given_up(client, cli_token, recording):
    job_id = ask(client)
    for _try in range(3):
        assert claim(client, cli_token)["id"] == job_id
    assert claim(client, cli_token) is None
    assert job(client, job_id)["state"] == "failed"


def test_a_worker_can_only_send_what_its_job_makes(client, cli_token, recording):
    job_id = ask(client)
    claim(client, cli_token)
    url = f"{CLI}/jobs/{job_id}/uploads"
    for path in ("song.yaml", "../x.wav", "render/manlio.wav"):
        got = client.post(url, json={"worker": ID, "path": path, "size": 3},
                          headers=bearer(cli_token))
        assert got.status_code == 422, path
    done = client.post(f"{CLI}/jobs/{job_id}/finish", headers=bearer(cli_token),
                       json={"worker": ID, "outputs": []})
    assert done.json()["error"] == "bad_outputs"


def test_what_a_song_is_missing_is_said_before_it_starts(client, songs):
    def why(kind, ref=MANLIO, params=None):
        got = client.post(f"{API}/songs/{ref}/jobs", json={"kind": kind, "params": params or {}})
        assert got.status_code == 400, got.text
        return got.json()["message"]

    assert why("stems") == "Upload a recording of the song first."
    assert "Split the recording" in why("drums_transcribe")
    assert "finished already" in why("drums_render", SUPERMAN)
    assert "lyrics first" in why("video")
    # What `rambass new` leaves behind is not lyrics, and would make a film of nothing.
    (songs / MANLIO / "lyrics.srt").write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nPrima riga del testo\n", encoding="utf-8")
    assert "example lines" in why("video")
    assert "title card" in why("video", TONNO)


def test_a_setting_is_one_of_a_list(client, recording):
    assert check_params("stems", {}) == {"only_drums": False}
    for bad in ({"only_drums": 1}, {"model": "medium; rm"}, {"x": 1}):
        with pytest.raises(ValueError):
            check_params("stems", bad)
    got = client.post(f"{API}/songs/{MANLIO}/jobs",
                      json={"kind": "lyrics_draft", "params": {"model": "--output=../x"}})
    assert got.status_code == 400


# ── the PC does not trust either ─────────────────────────────────────────
@pytest.mark.parametrize("change", [
    {"kind": "shell"}, {"ref": "../../x"}, {"ref": "_project"}, {"params": {"cmd": "x"}},
    {"files": [{"path": "song.yaml"}, {"path": "../../evil.py"}]},
    {"files": [{"path": "song.yaml"}, {"path": "C:/evil.wav"}]}, {"files": []}])
def test_a_job_that_is_not_one(change):
    good = {"id": "x", "kind": "stems", "ref": MANLIO, "params": {},
            "files": [{"path": "song.yaml"}, {"path": "source/a.wav"}]}
    worker._checked(good)
    with pytest.raises(Failed):
        worker._checked({**good, **change})


@pytest.mark.parametrize("field", ["source_audio", "lyrics_file", "drum_map"])
@pytest.mark.parametrize("name", ["../../x.wav", "C:/x.wav", "/etc/x", "\\\\server\\x"])
def test_a_song_that_points_outside(songs, field, name):
    song = load_song(songs / MANLIO)
    worker._safe(song)
    setattr(song, field, name)
    with pytest.raises(Failed):
        worker._safe(song)


def test_the_worker_stays_out_of_the_repo_and_out_of_another_workers_way(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "abilities", lambda *_a: ALL)
    login = lambda: ("http://127.0.0.1:1", "t")  # noqa: E731
    (tmp_path / "repo" / "songs").mkdir(parents=True)
    with pytest.raises(worker.ProjectError, match="folder of its own"):
        worker.run_worker(login, folder=tmp_path / "repo" / "work", say=lambda _t: None)
    with worker._only_one(tmp_path / "w"), pytest.raises(worker.ProjectError, match="already"):
        worker.run_worker(login, folder=tmp_path / "w", say=lambda _t: None)


def test_a_drum_kit_that_plays_nothing_is_found_at_the_start(tmp_path, monkeypatch):
    seen = []

    def render(command, cwd, **_options):
        seen.append(command[-3:])
        song = cwd / "songs" / "a" / "01-check"
        assert (song / "midi" / "drums-quantized.mid").is_file()
        sound(song / "qa" / "candidate.wav", level=seen_level[0])
        return type("Done", (), {"returncode": 0})

    seen_level = [0.0]
    monkeypatch.setattr(worker, "_has", lambda *_m: True)
    monkeypatch.setattr("rambass.ezrender.locate_plugin", lambda: tmp_path)
    monkeypatch.setattr(worker.subprocess, "run", render)
    monkeypatch.setattr(worker, "is_silent", lambda p: peak(p) < worker.SILENCE)
    assert worker.play_a_bar(tmp_path / "w") == worker.SILENT
    seen_level[0] = 0.3
    assert worker.play_a_bar(tmp_path / "w") == ""
    assert seen[0] == ["review", "render", "a/01-check"]


def peak(path):
    with wave.open(str(path)) as handle:
        return np.abs(np.frombuffer(handle.readframes(10**6), "<i2")).max() / 32768


def test_every_command_the_worker_can_start_exists(songs):
    """A flag renamed in the CLI would only show on the PC, hours later."""
    song = load_song(songs / MANLIO)
    (song.dir / "lyrics.txt").write_text("words\n", encoding="utf-8")
    parser = cli.build_parser()
    for name, kind in WORKER_KINDS.items():
        for value in ([None] if not kind.params else [
                {key: v} for key, values in kind.params.items() for v in values]):
            args = parser.parse_args(kind.argv(song, check_params(name, value), MANLIO))
            assert callable(args.func), name


def test_the_memory_of_a_worker_survives_nonsense(tmp_path):
    (tmp_path / "worker.json").write_text("{", encoding="utf-8")
    made = Worker(None, tmp_path, None, print, {})
    assert json.loads((tmp_path / "worker.json").read_text())["id"] == made.id


# ── the listener on the server ───────────────────────────────────────────
def test_a_worker_can_offer_one_kind_and_says_nothing_about_the_rest(tmp_path):
    def never(*_):
        raise AssertionError("the plug-in is not asked to play for work this one does not do")
    assert list(worker.abilities(tmp_path, probe=never, only=["lyrics_draft"])) == ["lyrics_draft"]
    with pytest.raises(remote.ProjectError, match="no work called coffee"):
        worker.abilities(tmp_path, only=["coffee"])


def test_the_token_can_come_from_the_containers_settings(monkeypatch, tmp_path):
    monkeypatch.setenv(remote.CONFIG_ENV, str(tmp_path / "none.json"))
    monkeypatch.setenv(remote.TOKEN_ENV, "abc\n")
    monkeypatch.setenv(remote.URL_ENV, "https://live.test")
    assert remote.load_login() == ("https://live.test", "abc")


def test_the_word_times_come_back_with_the_draft_and_an_old_worker_may_leave_them_out(
        client, member, pc, recording, store):
    script = "(song / 'lyrics.draft.srt').write_text(" \
             "'1\\n00:00:01,000 --> 00:00:02,000\\nciao\\n')\n"
    first = ask(member, "lyrics_draft")
    pc(script).loop(once=True)
    assert job(client, first)["state"] == "done"
    assert store.version(MANLIO, "lyrics-heard.yaml") is None
    heard = "(song / 'lyrics-heard.yaml').write_text(" \
            "'recording: x\\nwords:\\n- [1.0, 2.0, ciao]\\n')\n"
    second = ask(member, "lyrics_draft")
    pc(script + heard).loop(once=True)
    assert job(client, second)["state"] == "done"
    assert store.version(MANLIO, "lyrics-heard.yaml") is not None
