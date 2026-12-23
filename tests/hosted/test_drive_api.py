"""``/api/v1/drive``: connecting, keys, the panel, the self test. Never the real Google."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import runpy
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from hosted_helpers import MANLIO, MEMBER, PUBLIC_URL, SUPERMAN, login
from sqlmodel import Session

from rambass.hosted import drive as drive_module
from rambass.hosted.auth.google import COOKIE_NAME
from rambass.hosted.drive.client import SCOPE_FILE
from rambass.hosted.drive.engine import DriveSync
from rambass.hosted.drive.fake import READER_EMAIL, FakeDrive
from rambass.hosted.drive.secrets import SERVICE_ACCOUNT, TOKEN

API = "/api/v1/drive"
PEM = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption()).decode()
KEY = {"type": "service_account", "client_email": READER_EMAIL, "private_key": PEM,
       "private_key_id": "k1", "client_id": "1"}


@pytest.fixture
def fake() -> FakeDrive:
    return FakeDrive()


@pytest.fixture
def client(make_client, fake) -> TestClient:
    """The site with Drive, its thread not running: tests take the rounds themselves."""
    client = login(make_client(drive=drive_module))
    state = client.app.state
    state.drive = DriveSync(state.settings, state.engine, state.store, http=fake.http(),
                            sleep=lambda _s: None)
    return client


@pytest.fixture
def sync(client) -> DriveSync:
    return client.app.state.drive


def go_to_google(client) -> dict[str, str]:
    response = client.post(f"{API}/connect")
    assert response.status_code == 200, response.text
    url = urlparse(response.json()["url"])
    assert url.netloc == "accounts.google.com"
    return {k: v[0] for k, v in parse_qs(url.query).items()}


def come_back(client, **params) -> str:
    response = client.get(f"{API}/oauth/callback", params=params)
    assert response.status_code == 302
    where = response.headers["location"]
    assert where.startswith("/?drive=") and where.endswith("#/")
    return where[len("/?drive="):-len("#/")]


def connect(client) -> str:
    return come_back(client, code="good-code", state=go_to_google(client)["state"])


@pytest.fixture
def connected(client, sync, fake) -> TestClient:
    assert connect(client) == "connected"
    sync.run_once()
    assert client.put(f"{API}/service-account", json={"key": json.dumps(KEY)}).status_code == 200
    assert client.post(f"{API}/share").status_code == 204
    sync.run_once()
    return client


# connecting ---------------------------------------------------------------------------------


def test_it_asks_for_one_permission_that_lasts(client, fake):
    query = go_to_google(client)
    assert query["scope"] == SCOPE_FILE
    assert query["access_type"] == "offline" and "consent" in query["prompt"]
    assert query["redirect_uri"] == f"{PUBLIC_URL}{API}/oauth/callback"
    assert "include_granted_scopes" not in query
    assert come_back(client, code="good-code", state=query["state"]) == "connected"
    verifier = fake.forms[0]["code_verifier"]
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    assert query["code_challenge"] == digest.rstrip(b"=").decode()


def test_a_state_works_once(client):
    state = go_to_google(client)["state"]
    assert come_back(client, code="good-code", state=state) == "connected"
    assert come_back(client, code="good-code", state=state) == "expired"
    assert come_back(client, code="good-code", state="made-up") == "expired"


def test_a_state_belongs_to_the_session_that_asked(client, sync):
    state = go_to_google(client)["state"]
    client.cookies.delete(COOKIE_NAME, domain="live.test")
    login(client)  # the same admin, another session
    assert come_back(client, code="good-code", state=state) == "expired"
    assert sync.secrets.read(TOKEN) is None


def test_a_state_runs_out(client, sync):
    state = go_to_google(client)["state"]
    now = sync.clock()
    sync.clock = lambda: now + 601
    assert come_back(client, code="good-code", state=state) == "expired"


@pytest.mark.parametrize(("change", "result"), [
    ({"granted": "https://www.googleapis.com/auth/userinfo.email"}, "no_scope"),
    ({"granted": SCOPE_FILE + ".extra"}, "no_scope"),
    ({"give_refresh": False}, "no_refresh"),
])
def test_what_google_gave_is_checked(client, sync, fake, change, result):
    for name, value in change.items():
        setattr(fake, name, value)
    assert connect(client) == result
    assert sync.secrets.read(TOKEN) is None


def test_saying_no_on_googles_page(client):
    assert come_back(client, error="access_denied") == "access_denied"
    state = go_to_google(client)["state"]
    assert come_back(client, code="bad-code", state=state) == "google"


def test_only_the_admin_connects(client):
    other = login(TestClient(client.app, base_url=PUBLIC_URL, follow_redirects=False), MEMBER)
    for method, path, body in [
        ("POST", "/connect", None), ("POST", "/disconnect", None), ("POST", "/share", None),
        ("PUT", "/service-account", {"key": "{}"}), ("DELETE", "/service-account", None),
        ("POST", "/selftest", {"phase": "start"}),
    ]:
        assert other.request(method, API + path, json=body).status_code == 403, path
    state = go_to_google(client)["state"]
    assert come_back(other, code="good-code", state=state) == "admin_only"


def test_signed_out_people_see_nothing(client):
    nobody = TestClient(client.app, base_url=PUBLIC_URL)
    assert nobody.get(API).status_code == 401
    assert nobody.get(f"{API}/inbox").status_code == 401
    assert nobody.post(f"{API}/check").status_code == 401


def test_writes_must_come_from_the_site(client):
    response = client.post(f"{API}/connect", headers={"origin": "https://evil.example.com"})
    assert response.status_code == 403


def test_another_google_account_would_not_see_the_folder(connected, fake, sync):
    fake.account = "other@example.com"
    fake.items[sync.root_id].by_app = False  # drive.file: other account, other files
    assert connect(connected) == "wrong_account"
    assert sync.secrets.read(TOKEN)["refresh_token"] == fake.REFRESH


def test_connecting_again_after_the_folder_was_deleted_for_good(connected, fake, sync):
    fake.person_deletes_for_good(fake.find("Rambass Live"))
    assert connect(connected) == "connected"
    sync.run_once()
    assert fake.find("Rambass Live", "Songs", "Diversamente Giovani", "10 Superman", "Audio",
                     "superman.wav")


def test_disconnect_forgets_the_token_and_touches_nothing(connected, fake, sync):
    before = len(fake.items)
    assert connected.post(f"{API}/disconnect").status_code == 204
    sync.run_once()
    assert sync.secrets.read(TOKEN) is None and len(fake.items) == before
    assert connected.get(API).json()["account"] is None


# the key ------------------------------------------------------------------------------------


def test_the_key_is_checked_and_never_comes_back(client, sync):
    response = client.put(f"{API}/service-account", json={"key": json.dumps(KEY)})
    assert response.json() == {"reader_email": READER_EMAIL}
    assert "PRIVATE" not in client.get(API).text
    if os.name != "nt":
        assert (sync.secrets.folder / SERVICE_ACCOUNT).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("key", [
    "KEY-MARK not json", "[]", json.dumps({**KEY, "type": "authorized_user"}),
    json.dumps({**KEY, "private_key": "KEY-MARK"}),
    json.dumps({**KEY, "client_email": "someone@example.com"}),
])
def test_a_wrong_key_is_refused_without_repeating_it(client, sync, key):
    response = client.put(f"{API}/service-account", json={"key": key})
    assert response.status_code == 422 and response.json()["error"] == "bad_key"
    assert "KEY-MARK" not in response.text and "PRIVATE" not in response.text
    assert sync.secrets.read(SERVICE_ACCOUNT) is None


def test_a_key_placed_in_the_folder_by_hand_is_noticed(connected, sync):
    connected.delete(f"{API}/service-account")
    assert connected.get(API).json()["reader_email"] is None
    (sync.secrets.folder / SERVICE_ACCOUNT).write_text(json.dumps(KEY), encoding="utf-8")
    assert connected.get(API).json()["reader_email"] == READER_EMAIL


# the panel ----------------------------------------------------------------------------------


def test_the_panel_before_and_after(client, sync, fake):
    status = client.get(API).json()
    assert status["state"] == "off" and "not connected" in status["headline"]
    assert fake.log == []
    connect(client)
    sync.run_once()
    assert client.get(API).json()["state"] == "setup"


def test_the_panel_when_all_is_well(connected, fake):
    status = connected.get(API).json()
    assert status["state"] == "ok" and status["counts"]["synced"] == 1
    assert status["account"] == "admin@example.com" and all(s["done"] for s in status["steps"])
    assert status["folder_url"].endswith(fake.find("Rambass Live").id)
    other = login(TestClient(connected.app, base_url=PUBLIC_URL), MEMBER).get(API).json()
    assert other["account"] is None and other["reader_email"] is None


def test_a_site_without_google_keys(make_client):
    client = login(make_client(drive=drive_module, google_client_id="", google_client_secret=""))
    assert client.get(API).json()["state"] == "off"
    assert client.post(f"{API}/connect").json()["error"] == "not_set_up"


def test_settling_a_file(connected, fake, sync):
    fake.person_deletes(fake.find("Rambass Live", "Songs", "Diversamente Giovani", "10 Superman",
                                  "Audio", "superman.wav"))
    assert connected.post(f"{API}/check").status_code == 202
    sync.run_once()
    entry = connected.get(API).json()["attention"][0]
    where = f"{API}/files/{entry['id']}/resolve"
    assert connected.post(where, json={"action": "keep_drive"}).status_code == 409
    assert connected.post(where, json={"action": "put_back"}).status_code == 202
    sync.run_once()
    assert connected.get(API).json()["state"] == "ok"
    assert connected.post(where, json={"action": "put_back"}).status_code == 409


def test_the_inbox_over_the_api(connected, fake, sync):
    item = fake.person_adds("riff.wav", fake.find("Rambass Live", "Inbox").id)
    connected.post(f"{API}/check")
    sync.run_once()
    file = connected.get(f"{API}/inbox").json()["files"][0]
    assert (file["id"], file["author"], file["state"]) == (item.id, "friend", "new")
    where = f"{API}/inbox/{item.id}/assign"
    assert connected.post(where, json={"ref": "no/such", "folder": "source"}).status_code == 404
    assert connected.post(where, json={"ref": MANLIO, "folder": "../x"}).status_code == 422
    assert connected.post(where, json={"ref": MANLIO, "folder": "lyrics"}).status_code == 422
    assert connected.post(where, json={"ref": MANLIO, "folder": "source"}).status_code == 202
    sync.run_once()
    assert connected.app.state.store.version(MANLIO, "source/riff.wav")
    rows = connected.get(f"/api/v1/songs/{MANLIO}/history?path=source/riff.wav").json()["versions"]
    assert [row["author"] for row in rows] == ["A"]  # a name; an address is nobody's business
    again = connected.post(where, json={"ref": MANLIO, "folder": "source"})
    assert again.status_code == 409 and again.json()["error"] == "exists"


def test_a_song_page_knows_whether_its_files_arrived(connected, engine):
    with Session(engine) as db:
        def state(*paths, ref=SUPERMAN):
            return drive_module.piece_state(db, ref, paths)

        assert state("render/superman.wav") == {"state": "synced"}
        assert state("render/superman.wav", "midi/new.mid") == {"state": "waiting"}
        assert state("song.yaml") is None
    page = connected.get(f"/api/v1/songs/{SUPERMAN}").json()
    assert "synced" in {(p["drive"] or {}).get("state") for p in page["pieces"]}


def test_a_card_links_to_what_it_puts_in_drive(connected, engine):
    """The files that are the card's own result, and the folder it works in; never its inputs."""
    page = connected.get(f"/api/v1/songs/{SUPERMAN}").json()
    links = {p["key"]: p["drive_links"] for p in page["pieces"]}
    file, folder = links["backing"]
    assert file["name"] == "superman.wav" and file["kind"] == "file"
    assert file["url"].startswith("https://drive.google.com/file/d/")
    assert (folder["name"], folder["kind"]) == ("Audio", "folder")
    assert folder["url"].startswith("https://drive.google.com/drive/folders/")
    # Nothing written yet: the folder where it will go is still worth opening.
    assert [(x["name"], x["kind"]) for x in links["lyrics"]] == [("Lyrics", "folder")]
    # song.yaml stays on the site, and the recording is what facts read, not what they make.
    assert links["facts"] == [] and links["rehearsed"] == []


def test_no_links_without_drive(client):
    page = client.get(f"/api/v1/songs/{SUPERMAN}").json()
    assert all(p["drive_links"] == [] for p in page["pieces"])


def test_the_site_starts_and_stops_with_drive_in_it(make_client, fake):
    client = login(make_client(drive=drive_module))
    client.app.state.drive_http = fake.http()
    with client:
        assert client.get(API).json()["state"] == "off"
        thread = client.app.state.drive._thread
        assert thread.is_alive()
    assert not thread.is_alive()


# the self test ------------------------------------------------------------------------------


def test_the_self_test(connected, fake, sync):
    report = connected.post(f"{API}/selftest", json={"phase": "start"}).json()
    assert report["ok"], report
    assert [s["key"] for s in report["steps"]] == [
        "create", "read", "update", "news", "delete", "back"]
    assert len(report["todo"]) == 4

    report = connected.post(f"{API}/selftest", json={"phase": "check"}).json()
    assert not report["ok"] and report["todo"]  # nobody did anything yet

    folder = ("Rambass Live", "Site check")
    fake.person_edits(fake.find(*folder, "edit-me.txt"), b"changed")
    fake.person_deletes(fake.find(*folder, "replace-me.txt"))
    theirs = fake.person_adds("replace-me.txt", fake.find(*folder).id, b"mine")
    report = connected.post(f"{API}/selftest", json={"phase": "check"}).json()
    assert report["ok"], report
    assert [s["key"] for s in report["steps"]] == ["edited", "replaced", "content", "apart"]

    sync.check_now()
    sync.run_once()  # the sync leaves the test folder alone
    assert connected.get(API).json()["skipped"] == []

    report = connected.post(f"{API}/selftest", json={"phase": "clean"}).json()
    assert report["ok"] and "never deletes" in report["todo"][0]
    assert not theirs.trashed and fake.listing(fake.find(*folder)) == ["replace-me.txt"]


def test_the_self_test_says_what_is_wrong(connected, fake, client):
    fake.viewers.clear()
    report = connected.post(f"{API}/selftest", json={"phase": "start"}).json()
    assert [(s["key"], s["ok"]) for s in report["steps"]] == [("create", True), ("read", False)]


def test_the_self_test_before_connecting(client):
    report = client.post(f"{API}/selftest", json={"phase": "start"}).json()
    assert not report["ok"] and report["steps"][0]["key"] == "connect"


def test_the_probe_script_runs_the_same_test(connected, fake, data_dir, monkeypatch, capsys):
    from rambass.hosted.drive import engine as engine_module

    script = Path(__file__).resolve().parents[2] / "scripts" / "drive_probe.py"
    fake_http = fake.http()
    monkeypatch.setattr(engine_module.httpx, "Client", lambda **_k: fake_http)
    monkeypatch.setenv("LIVE_GOOGLE_CLIENT_ID", "id")
    monkeypatch.setenv("LIVE_GOOGLE_CLIENT_SECRET", "secret")
    main = runpy.run_path(str(script))["main"]
    assert main(["start", "--data-dir", str(data_dir)]) == 0
    assert "ok    The reader can see and read it" in capsys.readouterr().out
