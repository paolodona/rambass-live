"""The show page and the zip for Reaper: right order, honest about what is missing, and working
wherever somebody unpacks it."""

from __future__ import annotations

import io
import tracemalloc
import wave
import zipfile
from pathlib import Path

import pytest
from hosted_helpers import CUT, MANLIO, SUPERMAN, TONNO

from rambass.hosted import zipstream
from rambass.hosted.zipstream import Entry, ZipStream
from rambass.manifest import PatchChange, load_song, save_song
from rambass.reaper import required_artifacts

API = "/api/v1"


def sound(path, seconds, rate=8000):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(int(seconds * rate) * 2))


def change(songs, ref, **values):
    song = load_song(songs / ref)
    for name, value in values.items():
        setattr(song, name, value)
    save_song(song, song.dir)


@pytest.fixture
def full(songs):
    """Superman has everything; Manlio nothing; Tonno is sung and has its card."""
    change(songs, SUPERMAN, title="Superman <b>& Co</b>",
           patch_changes=[PatchChange(1, "U01-1", "Clean"), PatchChange(9, "U02-3", "Big <lead>")])
    folder = songs / SUPERMAN
    sound(folder / "render" / "superman.wav", 100)
    sound(folder / "render" / "sticks.wav", 2 * 4 * 60 / 140)
    sound(folder / "render" / "click.wav", 90)
    (folder / "midi").mkdir(exist_ok=True)
    (folder / "midi" / "gx100.mid").write_bytes(b"MThd\0\0\0\6\0\1\0\1\1\xe0MTrk\0\0\0\4\0\xff/\0")
    (folder / "video").mkdir(exist_ok=True)
    (folder / "video" / "superman.mp4").write_bytes(
        b"\0\0\0\x10ftypisom\0\0\0\0" + b"\0\0\0\x08moov")
    (songs / TONNO / "video").mkdir(exist_ok=True)
    (songs / TONNO / "video" / "tonno-card.png").write_bytes(
        b"\x89PNG\r\n\x1a\n\0\0\0\0IEND\xaeB`\x82")
    lists = songs.parent / "setlists"
    (lists / "gig.yaml").write_text(
        f"name: The gig\nvenue: Club\nsongs:\n  - {SUPERMAN}\n  - {MANLIO}\n  - {TONNO}\n"
        f"  - {CUT}\n  - nowhere/99-gone\n", encoding="utf-8")
    (lists / "old.yaml").write_text(f"name: Last year\nhistorical: true\nsongs: [{MANLIO}]\n",
                                    encoding="utf-8")
    (lists / "acoustic.yaml").write_text(f"name: Acoustic\nsongs: [{TONNO}]\n", encoding="utf-8")
    return songs


def test_the_page_says_what_stops_the_gig_in_running_order(client, full):
    page = client.get(f"{API}/show").json()
    assert [s["title"] for s in page["songs"]] == ["Superman <b>& Co</b>", "Manlio", "Tonno"]
    assert [s["position"] for s in page["songs"]] == [1, 2, 3]
    superman, manlio, tonno = page["songs"]
    assert superman["stops"] == [] and superman["measured"]
    assert superman["seconds"] == pytest.approx(100 + 8 * 60 / 140, abs=0.1)
    assert [line["piece"] for line in manlio["stops"]] == ["backing", "count_in", "video", "pedal"]
    assert all(line["next_action"] for line in manlio["stops"])
    assert (manlio["measured"], manlio["seconds"]) == (False, 320)  # 80 bars of 4 at 60 BPM
    assert (tonno["measured"], tonno["seconds"]) == (False, None)  # nobody counted them
    assert "not measured yet" in client.get(f"{API}/show/export").content.decode("latin-1")
    # Waiting for somebody's yes does not stop a gig.
    assert {line["piece"] for line in superman["waits"]} >= {"backing", "count_in", "rehearsed"}
    assert tonno["stops"] == []
    assert page["seconds"] == pytest.approx(sum(s["seconds"] or 0 for s in page["songs"]), abs=0.3)
    assert (page["unknown"], page["cut"]) == (["nowhere/99-gone"], ["Solero"])


def test_choosing_between_setlists(client, full):
    page = client.get(f"{API}/show").json()
    assert [(s["id"], s["played"]) for s in page["setlists"]] == [
        ("gig", False), ("acoustic", False), ("old", True)]
    other = client.get(f"{API}/show", params={"setlist": "acoustic"}).json()
    assert (other["chosen"], other["title"], len(other["songs"])) == ("acoustic", "Acoustic", 1)
    for bad in ("nope", "../gig", "C:/x"):
        assert client.get(f"{API}/show", params={"setlist": bad}).status_code == 404
        assert client.get(f"{API}/show/export", params={"setlist": bad}).status_code == 404


def test_no_setlist_at_all(client, songs):
    (songs.parent / "setlists" / "gig.yaml").unlink()
    assert client.get(f"{API}/show").json()["songs"] == []
    assert client.get(f"{API}/show/export").status_code == 404


def test_who_may(anonymous, songs):
    assert anonymous.get(f"{API}/show").status_code == 401
    assert anonymous.get(f"{API}/show/export").status_code == 401


def unpack(client, **params) -> tuple[zipfile.ZipFile, dict[str, bytes]]:
    got = client.get(f"{API}/show/export", params=params)
    assert got.status_code == 200, got.text
    assert int(got.headers["content-length"]) == len(got.content)
    assert got.headers["x-accel-buffering"] == "no"
    assert "gig-show.zip" in got.headers["content-disposition"]
    packed = zipfile.ZipFile(io.BytesIO(got.content))
    assert packed.testzip() is None
    return packed, {n.removeprefix("Ramba show/"): packed.read(n) for n in packed.namelist()}


def test_the_zip_holds_everything_and_the_script_finds_it(client, full):
    packed, files = unpack(client)
    assert all(name.startswith("Ramba show/") for name in packed.namelist())
    media = {name for name in files if name.startswith("media/")}
    assert media == {f"media/01-superman/{n}" for n in (
        "backing.wav", "count-in.wav", "click.wav", "pedal.mid", "screen.mp4")} | {
        "media/03-tonno/screen.png"}
    assert files["media/01-superman/backing.wav"] == (
        full / SUPERMAN / "render" / "superman.wav").read_bytes()
    records = [line.split("\t") for line in files["show.rbs"].decode().splitlines()
               if not line.startswith("#")]
    used = {r[2] for r in records if r[0] in ("ITEM", "MIDI")}
    assert used == media  # each one there, each one used, none with a path of the server
    assert str(full) not in files["show.rbs"].decode()
    start = {r[1]: float(r[3]) for r in records if r[0] in ("ITEM", "MIDI")
             and "superman" in r[2]}
    count_in = 8 * 60 / 140
    assert (start["STICKS"], start["VIDEO"]) == (0, 0)
    assert start["BACKING"] == pytest.approx(count_in, abs=1e-3) == start["GX-100 MIDI"]
    regions = [r for r in records if r[0] == "REGION"]
    assert [r[3] for r in regions] == ["01 Superman <b>& Co</b>", "02 Manlio", "03 Tonno"]
    assert float(regions[1][1]) == pytest.approx(count_in + 100 + 4, abs=0.01)
    assert b"rambass_build_song.lua" in files["rambass_build_song.lua"]
    assert not any(name.lower().endswith(".rpp") for name in files)


def test_the_papers(client, full):
    _packed, files = unpack(client)
    read_me = files["READ ME FIRST.txt"].decode()
    assert "\r\n" in read_me and "\n" not in read_me.replace("\r\n", "")
    missing = read_me.split("WHAT IS MISSING")[1].split("NOBODY HAS")[0]
    assert missing.count("02 Manlio") == 4 and "Superman" not in missing
    assert "nowhere/99-gone" in missing and "Solero" in read_me
    order = files["Running order.html"].decode()
    assert "Superman &lt;b&gt;&amp; Co&lt;/b&gt;" in order and "<b>& Co" not in order
    pedal = files["Pedal sheet.html"].decode()
    # Musical bar 9, two bars of count-in: Reaper shows 11.
    assert '<td class="n">11</td><td><b>U02-3</b></td><td>Big &lt;lead&gt;</td>' in pedal


def test_without_the_click(client, full):
    _packed, files = unpack(client, click="false")
    assert "media/01-superman/click.wav" not in files
    assert "click.wav" not in files["show.rbs"].decode()
    assert "Track CLICK" not in files["READ ME FIRST.txt"].decode()


def test_a_file_replaced_while_it_is_sent_changes_nothing(client, full):
    from sqlmodel import Session

    from rambass.hosted.page import People
    from rambass.hosted.routers.show import SCRIPTS
    from rambass.hosted.show import export
    store = client.app.state.store
    with Session(store.engine) as db:
        stream, _name = export(store, People.read(db), None, SCRIPTS)
    before = (full / SUPERMAN / "midi" / "gx100.mid").read_bytes()
    parts = iter(stream)
    data = next(parts)
    path = full / SUPERMAN / "midi" / "gx100.mid"
    try:
        path.unlink()
    except PermissionError:  # Windows holds on to it, which is just as good
        pass
    data += b"".join(parts)
    assert zipfile.ZipFile(io.BytesIO(data)).read(
        "Ramba show/media/01-superman/pedal.mid") == before


# ── the zip itself ───────────────────────────────────────────────────────
class Zeros:
    """An endless file, so size costs nothing."""

    closed = False

    def seek(self, _at):
        pass

    def read(self, n):
        return bytes(n)

    def close(self):
        self.closed = True


def test_a_big_zip_needs_little_memory():
    stream = ZipStream([Entry("a.wav", Zeros(), 200 * 1024 * 1024)])
    tracemalloc.start()
    try:
        total = sum(len(block) for block in stream)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert total == stream.length
    assert peak < 3 * 1024 * 1024


@pytest.mark.parametrize("limit", [40, 5_000])
def test_over_four_gigabytes(monkeypatch, limit):
    """With the limit pulled down: what comes after it needs zip64, what is before does not."""
    monkeypatch.setattr(zipstream, "LIMIT", limit)
    # Sizes themselves stay under 4 GB: only places in the zip can be over it.
    entries = [Entry.of(f"nāme {n}.wav", bytes([n]) * 30) for n in range(5)]
    stream = ZipStream(entries)
    data = b"".join(stream)
    assert len(data) == stream.length and stream.big == (limit == 40)
    if limit == 40:
        # A reader looks for the real "does not fit" mark, not for ours.
        data = data.replace(b"\x28\x00\x00\x00n\xc4\x81", b"\xff\xff\xff\xffn\xc4\x81")
        data = data[:-6] + b"\xff\xff\xff\xff" + data[-2:]
    packed = zipfile.ZipFile(io.BytesIO(data))
    assert packed.testzip() is None
    assert [packed.read(f"nāme {n}.wav") for n in range(5)] == [bytes([n]) * 30 for n in range(5)]


def test_a_download_somebody_stops_lets_go_of_the_files():
    files = [Zeros(), Zeros()]
    parts = iter(ZipStream([Entry(str(n), f, 10**6) for n, f in enumerate(files)]))
    next(parts)
    parts.close()
    assert all(f.closed for f in files)


# ── what a song has to bring ─────────────────────────────────────────────
def test_no_pedal_change_and_no_count_in_are_not_missing(songs):
    song = load_song(songs / MANLIO)
    assert required_artifacts(song) == ("backing", "sticks", "gx100", "screen")
    song.gx100_not_needed = True
    song.count_in_bars = 0
    assert required_artifacts(song) == ("backing", "screen")
    song.patch_changes = [PatchChange(1, "U01-1")]
    assert "gx100" in required_artifacts(song)


# ── the script in Reaper ─────────────────────────────────────────────────
LUA = Path(__file__).resolve().parents[2] / "reaper" / "scripts" / "rambass_build_song.lua"
FAKE_REAPER = """
inserted, tracks, regions, dialogs, said = {}, {}, 0, 0, {}
reaper = setmetatable({
  get_action_context = function() return 0, script end,
  file_exists = function(p)
    local f = io.open(p, "rb"); if f then f:close() end; return f ~= nil end,
  EnumerateFiles = function() return nil end,
  GetUserFileNameForRead = function() dialogs = dialogs + 1; return false end,
  ShowConsoleMsg = function(t) said[#said + 1] = t end,
  CountTracks = function() return #tracks end,
  CountTempoTimeSigMarkers = function() return 0 end,
  CountProjectMarkers = function() return 0 end,
  InsertTrackAtIndex = function() tracks[#tracks + 1] = {} end,
  GetTrack = function(_, i) return tracks[i + 1] end,
  GetSetMediaTrackInfo_String = function(t, k, v, set)
    if set then t[k] = v end; return true, t[k] or "" end,
  InsertMedia = function(p) inserted[#inserted + 1] = p end,
  AddProjectMarker2 = function(_, isrgn) if isrgn then regions = regions + 1 end end,
  ColorToNative = function() return 1 end,
}, { __index = function() return function() end end })
"""



def test_the_script_builds_the_unpacked_show_without_asking(client, full, tmp_path):
    """In a Lua of its own with a stand-in for Reaper. Run it with
    `uv run --with lupa pytest tests/hosted/test_show.py`."""
    lupa = pytest.importorskip("lupa.lua54", reason="needs lupa")
    packed, _files = unpack(client)
    packed.extractall(tmp_path / "somebody else's Mac")
    folder = tmp_path / "somebody else's Mac" / "Ramba show"
    lua = lupa.LuaRuntime()
    lua.globals().script = str(folder / LUA.name)
    lua.execute(FAKE_REAPER)
    lua.execute((folder / LUA.name).read_text(encoding="utf-8"))
    found = lua.globals()
    inserted = [Path(p) for p in found.inserted.values()]
    assert len(inserted) == 6 and all(p.is_file() and folder in p.parents for p in inserted)
    assert (found.regions, found.dialogs) == (3, 0)
    assert not any("missing file" in line for line in found.said.values())
