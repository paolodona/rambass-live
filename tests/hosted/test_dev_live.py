"""scripts/dev_live.py: the site on this machine, with a copy of the songs and a way in that
does not need Google. The way in must never exist on the real site, and the copy must never
write back."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hosted_helpers import MANLIO, add_song

from rambass.hosted.app import create_app
from rambass.hosted.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "dev_live.py"


@pytest.fixture(scope="module")
def dev():
    spec = importlib.util.spec_from_file_location("dev_live", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path) -> Path:
    song = add_song(tmp_path / "repo", MANLIO, bpm=60.0, bars=78)
    (song / "midi" / "drums-raw.mid").write_bytes(b"MThd")
    (song / "render" / "sticks.wav").write_bytes(b"small")
    (song / "stems" / "vocals.wav").write_bytes(b"x" * 3000)
    (song / "qa" / "clips").mkdir(parents=True)
    (song / "qa" / "clips" / "a.wav").write_bytes(b"small")
    root = tmp_path / "repo" / "project"
    (root / "songs" / "_template").mkdir()
    (root / "songs" / "_template" / "song.yaml").write_text("title: x", encoding="utf-8")
    (root / "setlists").mkdir()
    (root / "setlists" / "gig.yaml").write_text(f"name: Gig\nsongs: [{MANLIO}]\n",
                                                encoding="utf-8")
    return root


@pytest.fixture
def site(dev, repo, tmp_path, monkeypatch):
    monkeypatch.delenv("LIVE_ENV", raising=False)
    dev.copy_songs(repo, tmp_path / "data", max_bytes=1000)
    app = dev.build(tmp_path / "data", 8765)
    return TestClient(app, base_url="http://127.0.0.1:8765", follow_redirects=False)


def test_the_copy_has_the_text_and_the_small_media_and_the_original_is_not_touched(
        dev, repo, tmp_path):
    before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in repo.rglob("*") if p.is_file()}
    dev.copy_songs(repo, tmp_path / "data", max_bytes=1000)
    copied = {p.relative_to(tmp_path / "data" / "project").as_posix()
              for p in (tmp_path / "data" / "project").rglob("*") if p.is_file()}
    assert copied == {f"songs/{MANLIO}/{name}" for name in
                      ("song.yaml", "midi/drums-raw.mid", "render/sticks.wav")} | {
                          "setlists/gig.yaml"}
    for path in (tmp_path / "data").rglob("*.yaml"):
        assert os.stat(path).st_nlink == 1  # a copy, not a second name for the original
        path.write_text("changed", encoding="utf-8")
    assert before == {p: (p.stat().st_mtime_ns, p.read_bytes())
                      for p in repo.rglob("*") if p.is_file()}


def test_the_data_folder_can_never_be_the_repo(dev, repo):
    for bad in (repo, repo / "songs", repo.parent):
        with pytest.raises(SystemExit):
            dev.copy_songs(repo, bad, max_bytes=1000)


@pytest.mark.parametrize("who, admin", [("admin", True), ("member", False)])
def test_one_press_signs_in_through_the_real_sign_in(site, who, admin):
    start = site.get("/api/v1/auth/google/start")
    page = site.get(start.headers["location"])
    assert page.status_code == 200 and "accounts.google.com" not in start.headers["location"]
    link = page.text.split(f'data-who="{who}" href="')[1].split('"')[0].replace("&amp;", "&")
    assert site.get(link).headers["location"] == "/"
    assert site.get("/api/v1/me").json()["is_admin"] is admin


def test_somebody_who_is_not_on_the_list_stays_out(site):
    assert site.get("/dev/as/stranger").headers["location"] == "/signin.html?error=not_allowed"
    assert site.get("/api/v1/me").status_code == 401


def test_the_short_way_in(site):
    assert site.get("/dev/as/member").headers["location"] == "/"
    assert site.get("/api/v1/me").json()["email"].endswith("@example.com")
    assert site.get("/dev/as/nobody").status_code == 404


def test_it_refuses_to_run_as_the_real_site(dev, tmp_path, monkeypatch):
    monkeypatch.setenv("LIVE_ENV", "production")
    with pytest.raises(SystemExit):
        dev.build(tmp_path / "data", 8765)


def test_only_this_machine_can_reach_it(site):
    outside = TestClient(site.app, base_url="http://192.0.2.7:8765", follow_redirects=False)
    assert outside.get("/dev/as/admin").status_code == 404


def test_the_real_site_has_no_such_way_in(data_dir, engine):
    """The way in lives in the script alone, and the script is not in the image."""
    app = create_app(Settings(_env_file=None, data_dir=data_dir), engine=engine, drive=False)
    assert TestClient(app).get("/dev/as/admin").status_code == 404
    for path in (ROOT / "src" / "rambass").rglob("*.py"):
        assert "dev_live" not in path.read_text(encoding="utf-8")
        assert "/dev/" not in path.read_text(encoding="utf-8").replace("/dev/null", "")
    assert "scripts" not in (ROOT / "Dockerfile").read_text(encoding="utf-8").replace(
        "by scripts/deploy-production.ps1", "").replace("reaper/scripts/", "")  # the Lua one
    assert "!scripts" not in (ROOT / ".dockerignore").read_text(encoding="utf-8")
