"""`rambass pull`, `push` and `remote login` against a real server on this machine."""

from __future__ import annotations

import io
import json
import threading
import time

import pytest
import uvicorn
from hosted_helpers import MANLIO, SUPERMAN

from rambass import cli, remote
from rambass.manifest import Song, save_song

LYRICS = f"{MANLIO}/lyrics.srt"


@pytest.fixture
def site(client, cli_token, monkeypatch, tmp_path):
    """The app of `client`, listening; signed in with a token kept in a tmp dir."""
    server = uvicorn.Server(uvicorn.Config(client.app, port=0, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    monkeypatch.setenv(remote.CONFIG_ENV, str(tmp_path / "remote.json"))
    monkeypatch.setattr(remote, "RETRY_WAIT", 0)
    remote.save_login(url, cli_token)
    yield url
    server.should_exit = True
    thread.join(5)


@pytest.fixture
def here(tmp_path, monkeypatch):
    """An empty checkout."""
    root = tmp_path / "checkout"
    for name in ("songs", "setlists"):
        (root / name).mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    monkeypatch.chdir(root)
    return root


def run(capsys, *args) -> tuple[int, str]:
    code = cli.main(list(args))
    out = capsys.readouterr()
    return code, out.out + out.err


def test_login_checks_the_token_and_never_prints_it(site, cli_token, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO(cli_token + "\n"))
    code, out = run(capsys, "remote", "login", "--url", site, "--token-stdin")
    assert code == 0 and "as A" in out and cli_token not in out
    monkeypatch.setattr("sys.stdin", io.StringIO("wrong\n"))
    code, out = run(capsys, "remote", "login", "--url", site, "--token-stdin")
    assert code == 2 and "does not work" in out
    assert json.loads(remote.config_path().read_text())["token"] == cli_token


def test_a_token_only_goes_over_https():
    for bad in ("http://live.rambass.com", "ftp://x", "live.rambass.com", ""):
        with pytest.raises(remote.RemoteError):
            remote.check_url(bad)
    assert remote.check_url("https://live.rambass.com/") == "https://live.rambass.com"


def test_pull_into_an_empty_checkout(site, here, capsys):
    code, out = run(capsys, "pull", "--dry-run")
    assert code == 0 and f"would get  {MANLIO}/song.yaml" in out
    assert not list((here / "songs").iterdir()) and not (here / ".rambass").exists()
    assert run(capsys, "pull")[0] == 0
    assert (here / "songs" / MANLIO / "song.yaml").is_file()
    assert (here / "setlists" / "gig.yaml").is_file()
    assert not (here / "songs" / SUPERMAN / "render" / "superman.wav").exists()
    assert "0 file(s) done" in run(capsys, "pull")[1]
    assert run(capsys, "pull", "--media", SUPERMAN)[0] == 0
    assert (here / "songs" / SUPERMAN / "render" / "superman.wav").is_file()


def test_push_what_changed_here(site, here, client, capsys):
    run(capsys, "pull")
    (here / "songs" / LYRICS).write_bytes(b"1\r\nciao\r\n")
    assert run(capsys, "push", "--dry-run")[0] == 0
    store = client.app.state.store
    assert store.version(MANLIO, "lyrics.srt") is None
    code, out = run(capsys, "push")
    assert code == 0 and f"sent  {LYRICS}" in out
    assert store.path(MANLIO, "lyrics.srt").read_bytes() == b"1\nciao\n"
    row = store.history(MANLIO, "lyrics.srt")[0]
    assert (row.author, row.source) == ("A", "cli")
    assert "0 file(s) done" in run(capsys, "push")[1]


def test_line_ends_alone_are_not_a_change(site, here, client, capsys):
    run(capsys, "pull")
    path = here / "songs" / MANLIO / "song.yaml"
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert "0 file(s) to send" in run(capsys, "push", "--dry-run")[1]


def test_changed_on_both_sides_is_a_conflict_and_nothing_moves(site, here, client, capsys):
    store = client.app.state.store
    first = store.write(MANLIO, "lyrics.srt", b"base", author="Bo", base_version=None).sha256
    run(capsys, "pull")
    mine = here / "songs" / LYRICS
    mine.write_bytes(b"mine")
    theirs = store.write(MANLIO, "lyrics.srt", b"theirs", author="Bo", base_version=first)
    for command in ("pull", "push"):
        code, out = run(capsys, command)
        assert code == 1 and f"{LYRICS}: changed here and on the site" in out
    assert mine.read_bytes() == b"mine"
    assert store.version(MANLIO, "lyrics.srt") == theirs.sha256
    assert run(capsys, "pull", "--theirs", LYRICS)[0] == 0
    assert mine.read_bytes() == b"theirs"
    kept = list((here / ".rambass" / "replaced").rglob("lyrics.srt"))
    assert [p.read_bytes() for p in kept] == [b"mine"]


def test_sending_mine_over_theirs(site, here, client, capsys):
    client.app.state.store.write(MANLIO, "lyrics.srt", b"theirs", author="Bo", base_version=None)
    (here / "songs" / MANLIO).mkdir(parents=True)
    run(capsys, "pull")
    (here / "songs" / LYRICS).write_bytes(b"mine")
    (here / ".rambass" / "sync.json").unlink()  # a new checkout knows nothing
    code, out = run(capsys, "push")
    assert code == 1 and "different here and on the site" in out
    assert run(capsys, "push", "--mine", LYRICS)[0] == 0
    store = client.app.state.store
    assert store.path(MANLIO, "lyrics.srt").read_bytes() == b"mine"
    assert len(store.history(MANLIO, "lyrics.srt")) == 2


def test_pull_never_sends_and_push_never_gets(site, here, client, capsys):
    run(capsys, "pull")
    (here / "songs" / LYRICS).write_bytes(b"mine")
    store = client.app.state.store
    store.write(SUPERMAN, "lyrics.srt", b"theirs", author="Bo", base_version=None)
    assert "1 waiting for `rambass push`" in run(capsys, "pull")[1]
    assert store.version(MANLIO, "lyrics.srt") is None
    store.write(SUPERMAN, "lyrics.lrc", b"new", author="Bo", base_version=None)
    assert "1 waiting for `rambass pull`" in run(capsys, "push")[1]
    assert not (here / "songs" / SUPERMAN / "lyrics.lrc").exists()


def test_nothing_is_ever_deleted(site, here, client, capsys):
    store = client.app.state.store
    row = store.write(MANLIO, "lyrics.srt", b"x", author="Bo", base_version=None)
    store.write(MANLIO, "lyrics.lrc", b"y", author="Bo", base_version=None)
    run(capsys, "pull")
    store.remove(MANLIO, "lyrics.srt", author="Bo", base_version=row.sha256)
    (here / "songs" / MANLIO / "lyrics.lrc").unlink()
    for command in ("pull", "push"):
        code, out = run(capsys, command)
        assert code == 0
        assert "removed on the site, still here" in out and "deleted here, still on the" in out
    assert (here / "songs" / LYRICS).is_file()
    assert store.version(MANLIO, "lyrics.lrc") and store.version(MANLIO, "lyrics.srt") is None


def test_the_first_push_makes_the_songs(site, here, client, capsys):
    folder = here / "songs" / "covers" / "06-new"
    save_song(Song(slug="new", title="New", album="covers"), folder)
    (folder / "lyrics.md").write_text("x", encoding="utf-8")
    (folder / "midi" / ".gitkeep").touch()
    assert run(capsys, "push")[0] == 0
    store = client.app.state.store
    assert store.files("covers/06-new") == ["lyrics.md", "song.yaml"]


def test_big_files_go_in_parts(site, here, client, capsys, monkeypatch):
    monkeypatch.setattr(remote, "DIRECT_LIMIT", 4)
    client.app.state.uploads.chunk_size = 5
    run(capsys, "pull")
    wav = here / "songs" / MANLIO / "render" / "base.wav"
    wav.parent.mkdir(exist_ok=True)
    wav.write_bytes(b"0123456789abc")
    assert "add --media" in run(capsys, "push")[1]
    store = client.app.state.store
    assert store.version(MANLIO, "render/base.wav") is None
    assert run(capsys, "push", "--media")[0] == 0
    assert store.path(MANLIO, "render/base.wav").read_bytes() == b"0123456789abc"


def test_a_change_on_the_site_during_the_push_wins(site, here, client, capsys, monkeypatch):
    run(capsys, "pull")
    (here / "songs" / LYRICS).write_bytes(b"mine")
    store, real = client.app.state.store, remote.push

    def late(*args):
        store.write(MANLIO, "lyrics.srt", b"theirs", author="Bo", base_version=None)
        return real(*args)

    monkeypatch.setattr(remote, "push", late)
    code, out = run(capsys, "push")
    assert code == 1 and "changed on the site just now" in out
    assert store.path(MANLIO, "lyrics.srt").read_bytes() == b"theirs"


def test_a_save_here_during_the_pull_is_kept(site, here, client, capsys, monkeypatch):
    run(capsys, "pull")
    client.app.state.store.write(MANLIO, "lyrics.srt", b"theirs", author="Bo", base_version=None)
    mine, real = here / "songs" / LYRICS, remote.Client.download

    def slow(self, *args):
        real(self, *args)
        mine.write_bytes(b"typed just now")

    monkeypatch.setattr(remote.Client, "download", slow)
    code, out = run(capsys, "pull")
    assert code == 1 and "changed here just now" in out
    assert mine.read_bytes() == b"typed just now"


def test_names_from_the_site_cannot_lead_out(site, monkeypatch):
    evil = [{"ref": MANLIO, "path": "../../../x", "sha256": "0", "size": 1},
            {"ref": "../..", "path": "song.yaml", "sha256": "0", "size": 1},
            {"ref": "_project", "path": "src/rambass/cli.py", "sha256": "0", "size": 1}]
    monkeypatch.setattr(remote.Client, "call", lambda *a, **k: {"files": evil})
    assert remote.Client(site, "t").files() == {}


def test_a_redirect_does_not_carry_the_token_away(monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    asked = []

    class Moved(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Moved)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with pytest.raises(remote.RemoteError, match="302"):
        remote.Client(f"http://127.0.0.1:{server.server_port}", "secret").me()
    server.shutdown()
    server.server_close()
    assert asked == ["/api/v1/cli/me"]


def test_without_a_login_it_says_what_to_do(here, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv(remote.CONFIG_ENV, str(tmp_path / "none.json"))
    code, out = run(capsys, "pull")
    assert code == 2 and "rambass remote login" in out


def test_the_cli_needs_nothing_from_the_server_extra():
    import subprocess
    import sys

    probe = ("import sys, rambass.cli, rambass.remote; "
             "print([m for m in ('fastapi','httpx','sqlmodel','rambass.hosted') "
             "if m in sys.modules])")
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


@pytest.mark.parametrize("command", ["push", "pull"])
def test_an_edit_during_the_comparison_is_not_lost(site, here, client, capsys, monkeypatch,
                                                   command):
    """Comparing reads every file, which takes minutes; somebody goes on working meanwhile."""
    store = client.app.state.store
    store.write(MANLIO, "lyrics.srt", b"base", author="Bo", base_version=None)
    run(capsys, "pull")
    (here / ".rambass" / "sync.json").unlink()  # a fresh clone: the files match, nobody knows yet
    mine, real = here / "songs" / LYRICS, remote.compare

    def slow(*args, **kwargs):
        plan = real(*args, **kwargs)
        mine.write_bytes(b"typed meanwhile")
        return plan

    with monkeypatch.context() as patch:
        patch.setattr(remote, "compare", slow)
        run(capsys, command)
    assert f"would send  {LYRICS}" in run(capsys, "push", "--dry-run")[1]


def test_an_edit_right_after_a_pull_is_not_lost(site, here, client, capsys, monkeypatch):
    client.app.state.store.write(MANLIO, "lyrics.srt", b"base", author="Bo", base_version=None)
    mine, real, late = here / "songs" / LYRICS, remote.file_sha, []

    def slow(path):
        sha = real(path)
        if path == mine and path.read_bytes() == b"base" and not late:
            late.append(1)
            mine.write_bytes(b"typed meanwhile")
        return sha

    with monkeypatch.context() as patch:
        patch.setattr(remote, "file_sha", slow)
        run(capsys, "pull")
    assert late and f"would send  {LYRICS}" in run(capsys, "push", "--dry-run")[1]
