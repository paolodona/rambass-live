"""The screens' data: the set, a song, its files, previews, approvals, comments, facts."""

from __future__ import annotations

import hashlib
import subprocess
import threading

import pytest
from hosted_helpers import CUT, MANLIO, SUPERMAN, TONNO, add_song

from rambass.audio import AudioError
from rambass.hosted.media import parse_byte_range

SONG = f"/api/v1/songs/{MANLIO}"
BASE = f"/api/v1/songs/{SUPERMAN}"


def piece(page: dict, key: str) -> dict:
    return next(p for p in page["pieces"] if p["key"] == key)


# the set ----------------------------------------------------------------------------------
def test_the_set_is_in_the_order_of_the_gig(client):
    page = client.get("/api/v1/set").json()
    assert page["title"] == "The gig"
    assert [(r["ref"], r["position"]) for r in page["order"]] == [
        (SUPERMAN, 1), (MANLIO, 2), (TONNO, None)]
    assert [r["ref"] for r in page["excluded"]] == [CUT]
    assert page["totals"]["total"] == sum(r["total"] for r in page["order"]) == 7 + 8 + 2
    assert page["order"][1]["minutes"] == 5.3  # 78 bars at 60 and a two-bar count-in
    assert set(page["order"][0]["pieces"][0]) == {"key", "state", "check_again", "claimed_by"}


def test_the_todo_list_offers_the_quick_ones_first_and_nothing_impossible(client):
    page = client.get("/api/v1/set").json()
    todo = page["todo"]
    assert todo and set(todo[0]) == {"ref", "piece", "title", "piece_title", "next_action", "skill"}
    assert todo[0]["skill"] == "listen"
    assert "rehearsed" not in {t["piece"] for t in todo if t["ref"] == MANLIO}
    assert CUT not in {t["ref"] for t in todo}


def test_the_set_without_a_setlist_still_shows_the_songs(client, data_dir):
    (data_dir / "project" / "setlists" / "gig.yaml").unlink()
    assert len(client.get("/api/v1/set").json()["order"]) == 3


# one song ---------------------------------------------------------------------------------
def test_a_song_page(client):
    page = client.get(SONG).json()
    assert page["facts"] == {"bpm": 60.0, "key": "Em", "tuning": 0, "recording_tuning": None,
                             "recording_key": "",
                             "bars": 78, "count_in_bars": 2,
                             "time_signature": "4/4", "notes": "", "drum_placement": ""}
    assert [s["name"] for s in page["sections"]] == ["intro", "verse-1"]
    assert (page["prev"], page["next"]) == (SUPERMAN, TONNO)
    assert page["version"] == client.app.state.store.version(MANLIO, "song.yaml")
    assert piece(page, "facts")["state"] == "needs_listen"
    assert client.get("/api/v1/songs/tutti-in-fila/99-nope").json()["error"] == "not_found"


def test_changing_the_facts(client):
    page = client.get(SONG).json()
    body = {"base_version": page["version"], "bpm": 61.5, "time_signature": "12/8", "key": " Am "}
    changed = client.patch(f"{SONG}/facts", json=body).json()
    assert (changed["facts"]["bpm"], changed["facts"]["time_signature"]) == (61.5, "12/8")
    assert (changed["facts"]["key"], changed["facts"]["bars"]) == ("Am", 78)
    stale = client.patch(f"{SONG}/facts", json=body)
    assert stale.status_code == 409
    assert (stale.json()["current"], stale.json()["author"]) == (changed["version"], "A")


@pytest.mark.parametrize("bad", [{"bpm": 5}, {"bpm": "x"}, {"bars": -1}, {"bars": 3},
                                 {"time_signature": "4/5"}, {"time_signature": "0/4"}])
def test_facts_that_make_no_sense(client, bad):
    version = client.get(SONG).json()["version"]
    response = client.patch(f"{SONG}/facts", json={"base_version": version, **bad})
    assert response.status_code == 422 and response.json()["message"]
    assert client.get(SONG).json()["version"] == version


# approvals, claims, comments --------------------------------------------------------------
def test_a_yes_holds_until_the_thing_changes(client, member):
    facts = piece(client.get(SONG).json(), "facts")
    yes = member.put(f"{SONG}/pieces/facts/approval", json={"fingerprint": facts["fingerprint"]})
    now = piece(yes.json(), "facts")
    assert (now["state"], now["approved_by"]) == ("approved", "B") and now["approved_at"]
    page = client.get(SONG).json()
    client.patch(f"{SONG}/facts", json={"base_version": page["version"], "bpm": 62})
    again = piece(client.get(SONG).json(), "facts")
    assert (again["state"], again["check_again"]) == ("needs_listen", True)
    late = member.put(f"{SONG}/pieces/facts/approval", json={"fingerprint": facts["fingerprint"]})
    assert (late.status_code, late.json()["error"]) == (409, "conflict")


def test_taking_a_yes_back(client):
    facts = piece(client.get(SONG).json(), "facts")
    client.put(f"{SONG}/pieces/facts/approval", json={"fingerprint": facts["fingerprint"]})
    after = piece(client.delete(f"{SONG}/pieces/facts/approval").json(), "facts")
    assert (after["state"], after["check_again"]) == ("needs_listen", False)


def test_nothing_unfinished_is_approved_but_a_rehearsal_is_a_click(client):
    page = client.get(SONG).json()
    drums, played = piece(page, "drums"), piece(page, "rehearsed")
    no = client.put(f"{SONG}/pieces/drums/approval", json={"fingerprint": drums["fingerprint"]})
    assert no.json()["error"] == "not_ready"
    yes = client.put(f"{SONG}/pieces/rehearsed/approval",
                     json={"fingerprint": played["fingerprint"]})
    assert piece(yes.json(), "rehearsed")["state"] == "approved"


def test_a_piece_a_song_does_not_have(client):
    tonno = f"/api/v1/songs/{TONNO}/pieces/drums/claim"
    assert client.put(tonno).status_code == 404
    assert client.put(f"/api/v1/songs/{CUT}/pieces/facts/claim").status_code == 404


def test_a_claim_moves_to_whoever_says_so_last(client, member):
    client.put(f"{SONG}/pieces/drums/claim")
    page = member.put(f"{SONG}/pieces/drums/claim").json()
    assert piece(page, "drums")["claimed_by"] == "B"
    assert piece(client.delete(f"{SONG}/pieces/drums/claim").json(), "drums")["claimed_by"] is None


def test_comments_are_deleted_by_who_wrote_them(client, member):
    made = member.post(f"{SONG}/pieces/drums/comments", json={"text": " <b>Too loud</b> "}).json()
    assert made["text"] == "<b>Too loud</b>" and made["mine"]
    seen = piece(client.get(SONG).json(), "drums")["comments"]
    assert [(c["author"], c["mine"]) for c in seen] == [("B", False)]
    assert client.delete(f"/api/v1/comments/{made['id']}").status_code == 403
    assert member.delete(f"/api/v1/comments/{made['id']}").status_code == 204
    empty = client.post(f"{SONG}/pieces/drums/comments", json={"text": "  "})
    assert empty.status_code == 422


# files ------------------------------------------------------------------------------------
def test_a_file_with_ranges_and_caching(client):
    url, data = f"{BASE}/file?path=render/superman.wav", b"RIFF-not-really-audio"
    whole = client.get(url)
    assert whole.content == data and whole.headers["content-type"] == "audio/wav"
    assert whole.headers["cache-control"] == "private, no-cache"
    part = client.get(url, headers={"Range": "bytes=5-7"})
    assert (part.status_code, part.content) == (206, b"not")
    assert part.headers["content-range"] == f"bytes 5-7/{len(data)}"
    assert client.get(url, headers={"Range": "bytes=999-"}).status_code == 416
    named = client.get(f"{url}&v={hashlib.sha256(data).hexdigest()}")
    assert "immutable" in named.headers["cache-control"]
    assert client.get(url, headers={"If-None-Match": whole.headers["etag"]}).status_code == 304
    changed = client.get(url, headers={"Range": "bytes=5-7", "If-Range": '"old"'})
    assert (changed.status_code, changed.content) == (200, data)


def test_an_old_version_is_served_by_name_or_not_at_all(client):
    store = client.app.state.store
    first = store.write(MANLIO, "lyrics.srt", b"one", author="A", base_version=None).sha256
    store.write(MANLIO, "lyrics.srt", b"two", author="A", base_version=first)
    assert client.get(f"{SONG}/file?path=lyrics.srt&v={first}").content == b"one"
    # A version of another file is not reachable through this one.
    other = store.version(MANLIO, "song.yaml")
    assert client.get(f"{SONG}/file?path=lyrics.srt&v={other}").json()["error"] == "gone"
    assert client.get(f"{SONG}/file?path=lyrics.srt&v=../../live.db").status_code == 404


def test_an_uploaded_page_cannot_run_as_the_site(client):
    client.app.state.store.write(MANLIO, "qa/x.html", b"<script>", author="A", base_version=None)
    response = client.get(f"{SONG}/file?path=qa/x.html")
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"].startswith("attachment")
    assert "sandbox" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["../09-manlio/song.yaml", "../../../../live.db", "/etc/passwd"])
def test_a_path_that_leads_out(client, path):
    assert client.get(f"{SONG}/file", params={"path": path}).status_code == 422


@pytest.mark.parametrize("header, answer", [
    ("bytes=0-3", (0, 4)), ("bytes=4-", (4, 10)), ("bytes=-3", (7, 10)), ("bytes=0-99", (0, 10)),
    ("bytes=10-", ()), ("bytes=-0", ()), ("bytes=5-2", None), ("bytes=0-1,4-5", None),
    ("lines=0-1", None), ("bytes=a-b", None), ("bytes=-", None), ("", None), ("bytes=--5", None)])
def test_byte_ranges(header, answer):
    assert parse_byte_range(header, 10) == answer


# previews ---------------------------------------------------------------------------------
def test_a_preview_is_made_once_in_the_background(make_client, data_dir):
    from hosted_helpers import login

    gate, calls = threading.Event(), []

    def slow(source, target):
        calls.append(source.name)
        assert gate.wait(10)
        target.write_bytes(b"small")

    client = login(make_client(encode=slow))
    url = f"{BASE}/preview?path=render/superman.wav"
    for _ in range(3):  # asked again and again, never waiting for ffmpeg
        response = client.get(url)
        assert (response.status_code, response.json()) == (202, {"status": "preparing"})
    gate.set()
    assert client.app.state.previews.wait_idle()
    done = client.get(url, headers={"Range": "bytes=0-1"})
    assert (done.status_code, done.content, calls) == (206, b"sm", ["superman.wav"])
    assert done.headers["content-type"] == "audio/mp4"
    assert not list((data_dir / "previews").glob("*.tmp"))


def test_a_preview_of_a_damaged_file_says_so(make_client):
    from hosted_helpers import login

    def broken(source, target):
        raise AudioError("no")

    client = login(make_client(encode=broken))
    url = f"{BASE}/preview?path=render/superman.wav"
    client.get(url)
    assert client.app.state.previews.wait_idle()
    assert client.get(url).json()["error"] == "preview_failed"


def test_a_file_replaced_under_the_encoder_gets_no_preview(make_client, data_dir):
    from hosted_helpers import login

    client = None

    def swap(source, target):
        source.write_bytes(b"another file by now")
        target.write_bytes(b"small")

    client = login(make_client(encode=swap))
    client.get(f"{BASE}/preview?path=render/superman.wav")
    assert client.app.state.previews.wait_idle()
    assert not list((data_dir / "previews").glob("*.m4a"))


def test_what_is_small_already_is_sent_as_it_is(client):
    store = client.app.state.store
    store.write(MANLIO, "source/demo.mp3", b"mp3", author="A", base_version=None)
    assert client.get(f"{SONG}/preview?path=source/demo.mp3").content == b"mp3"
    assert client.get(f"{SONG}/preview?path=song.yaml").json()["error"] == "not_audio"
    assert client.get(f"{SONG}/preview?path=render/none.wav").status_code == 404


def test_a_new_base_is_prepared_before_anybody_asks(client):
    store, previews = client.app.state.store, client.app.state.previews
    row = store.write(MANLIO, "render/base.wav", b"new", author="A", base_version=None)
    assert previews.wait_idle() and previews.ready(row.sha256)


def test_old_previews_make_room(client, data_dir):
    previews = client.app.state.previews
    previews.keep_bytes = 15
    for n in range(4):
        row = client.app.state.store.write(MANLIO, f"render/{n}.wav", b"%d" % n, author="A",
                                           base_version=None)
        assert previews.wait_idle()
    assert previews.ready(row.sha256) and len(list((data_dir / "previews").glob("*.m4a"))) == 1


def test_real_ffmpeg_makes_an_m4a(tmp_path):
    import numpy as np

    from rambass.audio import ffprobe_path, write_wav
    from rambass.hosted.previews import encode_m4a

    try:
        probe = ffprobe_path()
    except AudioError:
        pytest.skip("no ffmpeg here")
    write_wav(tmp_path / "in.wav", np.zeros(44100, dtype="float32"), 44100)
    encode_m4a(tmp_path / "in.wav", tmp_path / "out.tmp")
    codec = subprocess.run([probe, "-v", "error", "-show_entries", "stream=codec_name", "-of",
                            "csv=p=0", str(tmp_path / "out.tmp")], capture_output=True, text=True)
    assert codec.stdout.strip() == "aac"


# history ----------------------------------------------------------------------------------
def test_history_and_putting_a_version_back(client):
    version = client.get(SONG).json()["version"]
    client.patch(f"{SONG}/facts", json={"base_version": version, "bpm": 90})
    rows = client.get(f"{SONG}/history?path=song.yaml").json()["versions"]
    assert [r["sha256"] == version for r in rows] == [False, True]
    back = client.post(f"{SONG}/restore", json={"version_id": rows[1]["id"]})
    assert back.status_code == 200
    assert client.get(SONG).json()["facts"]["bpm"] == 60.0
    other = client.post(f"{BASE}/restore", json={"version_id": rows[1]["id"]})
    assert other.status_code == 404


# the shell --------------------------------------------------------------------------------
def test_health_and_errors_have_one_shape(anonymous):
    health = anonymous.get("/api/v1/health").json()
    assert health["git_ref"] == "dev" and isinstance(health["ok"], bool)
    missing = anonymous.get("/api/v1/nope")
    assert missing.status_code == 404 and set(missing.json()) == {"error", "message"}


def test_web_serves_the_site_and_not_its_tests(make_client, tmp_path):
    web = tmp_path / "web"
    (web / "tests").mkdir(parents=True)
    (web / "app.js").write_text("x", encoding="utf-8")
    (web / "README.md").write_text("x", encoding="utf-8")
    (web / "tests" / "a.js").write_text("x", encoding="utf-8")
    client = make_client(web_dir=web)
    assert client.get("/web/app.js").status_code == 200
    assert client.get("/web/tests/a.js").status_code == 404
    assert client.get("/web/README.md").status_code == 404


def test_config_comes_from_the_image_and_songs_are_left_alone(make_client, data_dir, tmp_path):
    image = tmp_path / "image"
    image.mkdir()
    (image / "band.yaml").write_text("new", encoding="utf-8")
    old = data_dir / "project" / "config"
    old.mkdir()
    (old / "gone.yaml").write_text("old", encoding="utf-8")
    before = (data_dir / "project" / "songs" / MANLIO / "song.yaml").read_bytes()
    make_client(repo_config_dir=image)
    assert [p.name for p in old.iterdir()] == ["band.yaml"]
    assert (data_dir / "project" / "songs" / MANLIO / "song.yaml").read_bytes() == before


def test_the_whole_site_starts_and_stops_with_drive_in_it(make_client):
    from hosted_helpers import login

    with login(make_client(drive=True)) as client:
        assert client.get("/api/v1/health").status_code == 200
        page = client.get(BASE).json()
        assert piece(page, "backing")["drive"] == {"state": "off"}
        assert client.get("/api/v1/drive").status_code == 200


def _uploads(client, ref) -> dict:
    return {p["key"]: p["upload"] for p in client.get(f"/api/v1/songs/{ref}").json()["pieces"]}


def test_a_card_that_asks_for_a_file_says_where_it_goes(client, songs):
    """`upload.path` has to be the very name the piece rules look for, or a finished file would
    arrive and the card would go on asking for it."""
    page = _uploads(client, SUPERMAN)
    assert page["backing"]["path"] == "render/superman.wav"  # the one that is there now
    assert page["backing"]["base_version"] and page["backing"]["accept"] == [".wav"]
    assert page["count_in"]["path"] == "render/sticks.wav"
    assert page["count_in"]["base_version"] is None
    assert page["video"]["path"] == "video/superman.mp4"
    assert page["pedal"]["path"] == "midi/gx100.mid"
    assert page["facts"] is None and page["rehearsed"] is None
    assert page["lyrics"] is None  # there is audio to time them to already
    assert _uploads(client, TONNO)["video"]["path"] == "video/tonno-card.png"


def test_the_drums_of_the_record_are_not_replaced_by_a_loose_midi_file(client, data_dir):
    """Hand edits to a transcribed part live in song.yaml; a drawn MIDI is gone at the next run."""
    assert _uploads(client, MANLIO)["drums"] is None
    add_song(data_dir, "covers/01-cover", drums_origin="programmed")
    assert _uploads(client, "covers/01-cover")["drums"]["path"] == "midi/drums-restored.mid"


def test_a_named_mix_and_a_missing_recording_get_the_name_the_song_expects(client, data_dir):
    add_song(data_dir, "covers/01-cover", backing_track="Cover_BASE 2.wav",
             drums_origin="programmed")
    page = _uploads(client, "covers/01-cover")
    assert page["backing"]["path"] == "render/Cover_BASE 2.wav"
    assert page["lyrics"]["path"] == "source/cover" and ".mp3" in page["lyrics"]["accept"]
    add_song(data_dir, "covers/02-odd", backing_track="../../out.wav", drums_origin="programmed")
    assert _uploads(client, "covers/02-odd")["backing"] is None


@pytest.mark.parametrize("key", ["drums", "backing", "count_in", "video", "pedal", "lyrics"])
def test_what_is_sent_to_that_place_is_what_the_card_then_shows(client, data_dir, key):
    ref = "covers/01-cover"
    add_song(data_dir, ref, bars=8, drums_origin="programmed")
    to = _uploads(client, ref)[key]
    path = to["path"] + ("" if "." in to["path"].rpartition("/")[2] else to["accept"][0])
    body = b"some bytes"
    made = client.post(f"/api/v1/songs/{ref}/uploads", json={
        "path": path, "size": len(body), "base_version": to["base_version"]}).json()
    client.put(f"/api/v1/uploads/{made['id']}/chunks/0", content=body,
               headers={"content-type": "application/octet-stream"})
    done = client.post(f"/api/v1/uploads/{made['id']}/finish",
                       json={"sha256": hashlib.sha256(body).hexdigest()})
    assert done.status_code == 200, done.text
    piece = next(p for p in client.get(f"/api/v1/songs/{ref}").json()["pieces"]
                 if p["key"] == key)
    if key == "lyrics":
        assert piece["blocked_by"] == []
    else:
        assert piece["state"] != "missing" and path in [o["path"] for o in piece["outputs"]]
