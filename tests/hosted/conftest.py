"""Shared fixtures of the hosted site's tests: a throwaway data folder with real songs in it, a
fake Google (a local key signs the ID tokens, an httpx MockTransport is the token endpoint) and
`login()`, which opens a session directly. Nothing here talks to the outside."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlmodel")

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from hosted_helpers import (  # noqa: E402
    ADMIN,
    CLIENT_ID,
    CUT,
    KEY,
    MANLIO,
    MEMBER,
    PUBLIC_URL,
    SUPERMAN,
    TONNO,
    FakeGoogle,
    add_song,
    login,
)
from sqlalchemy import event  # noqa: E402

from rambass.hosted.app import create_app  # noqa: E402
from rambass.hosted.auth.google import GoogleOidc  # noqa: E402
from rambass.hosted.db.session import make_engine, migrate  # noqa: E402
from rambass.hosted.player import Newest
from rambass.hosted.settings import Settings  # noqa: E402
from rambass.manifest import Section  # noqa: E402


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture(scope="session")
def _migrated(tmp_path_factory) -> Path:
    """The migrations run once per session; every test copies the file."""
    path = tmp_path_factory.mktemp("template") / "live.db"
    engine = make_engine(path)
    migrate(engine)
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
    engine.dispose()
    return path


@pytest.fixture
def data_dir(tmp_path) -> Path:
    path = tmp_path / "data"
    path.mkdir()
    return path


@pytest.fixture
def engine(data_dir, _migrated):
    shutil.copyfile(_migrated, data_dir / "live.db")
    engine = make_engine(data_dir / "live.db")

    @event.listens_for(engine, "connect")
    def _fast(connection, _record):
        connection.execute("PRAGMA synchronous=OFF")

    yield engine
    engine.dispose()


@pytest.fixture
def songs(data_dir) -> Path:
    """Four songs and a setlist: an extracted one, a finished base, an a cappella, a cut one."""
    add_song(data_dir, MANLIO, bpm=60.0, bars=78, key="Em",
             sections=[Section("intro", 1), Section("verse-1", 6)])
    base = add_song(data_dir, SUPERMAN, bpm=140.0, bars=20, drums_origin="backing-track")
    (base / "render" / "superman.wav").write_bytes(b"RIFF-not-really-audio")
    add_song(data_dir, TONNO, drums_origin="a-cappella")
    add_song(data_dir, CUT, excluded=True, exclude_reason="cut")
    setlists = data_dir / "project" / "setlists"
    setlists.mkdir(parents=True)
    (setlists / "gig.yaml").write_text(
        f"name: The gig\nsongs:\n  - {SUPERMAN}\n  - {MANLIO}\n  - nowhere/99-gone\n",
        encoding="utf-8")
    return data_dir / "project" / "songs"


@pytest.fixture
def make_client(data_dir, engine, google, songs) -> Callable[..., TestClient]:
    def _make(encode=None, drive=False, **overrides) -> TestClient:
        values = {"data_dir": data_dir, "google_client_id": CLIENT_ID,
                  "google_client_secret": "not-a-real-secret", "public_url": PUBLIC_URL,
                  "allowed_emails": f"{ADMIN}, {MEMBER.upper()}", "admin_email": ADMIN,
                  "repo_config_dir": data_dir / "no-config", **overrides}
        settings = Settings(_env_file=None, **values)
        oidc = GoogleOidc(settings, keys=lambda _token: KEY.public_key(),
                          http=httpx.Client(transport=httpx.MockTransport(google.handler)))
        app = create_app(settings, engine=engine, oidc=oidc, drive=drive,
                         encode=encode or (lambda _src, dst: dst.write_bytes(b"small copy")))
        # No test asks GitHub which player is the newest.
        app.state.player = Newest(httpx.Client(transport=httpx.MockTransport(
            lambda _request: httpx.Response(404))))
        return TestClient(app, base_url=PUBLIC_URL, follow_redirects=False)

    return _make


@pytest.fixture
def anonymous(make_client) -> TestClient:
    return make_client()


@pytest.fixture
def client(make_client) -> TestClient:
    return login(make_client())


@pytest.fixture
def member(client) -> TestClient:
    """The same site, seen by somebody who is not the admin."""
    return login(TestClient(client.app, base_url=PUBLIC_URL, follow_redirects=False), MEMBER)


@pytest.fixture
def cli_token(client) -> str:
    return client.post("/api/v1/tokens", json={"label": "PC"}).json()["token"]
