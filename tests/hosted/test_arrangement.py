"""Sections, bar 1 in a recording and the pedal changes: `hosted/routers/arrangement.py`."""

from __future__ import annotations

import pytest
from hosted_helpers import MANLIO, SUPERMAN, TONNO

from rambass.manifest import PatchChange, Section, load_song, save_song

SONG = f"/api/v1/songs/{MANLIO}"


@pytest.fixture
def folder(data_dir, songs):
    return songs / MANLIO


def edit(folder, fn):
    song = load_song(folder)
    fn(song)
    save_song(song, folder)


def version(client) -> str:
    return client.get(SONG).json()["version"]


def put(client, what, **body):
    return client.put(f"{SONG}/{what}", json={"base_version": version(client), **body})


def piece(page, key):
    return next(p for p in page["pieces"] if p["key"] == key)


# sections ---------------------------------------------------------------------------------
def test_sections_are_placed_in_order_and_may_start_mid_bar(client, folder):
    page = put(client, "sections", sections=[
        {"name": " verse-1 ", "bar": 6, "beat": 3}, {"name": "intro", "bar": 1}]).json()
    assert [(s["name"], s["bar"], s["beat"]) for s in page["sections"]] == [
        ("intro", 1, 1.0), ("verse-1", 6, 3.0)]
    assert page["version"] == version(client)
    assert [s.name for s in load_song(folder).sections] == ["intro", "verse-1"]


def test_moving_and_renaming_a_section_keeps_how_its_drums_are_played(client, folder):
    edit(folder, lambda s: s.sections.__setitem__(1, Section(
        "verse-1", 6, note="quiet", backbeat="sidestick", hats="run",
        voicing={"hihat_open": "ride_bell"})))
    put(client, "sections", sections=[
        {"name": "intro", "bar": 1, "was": {"bar": 1, "beat": 1}},
        {"name": "verse", "bar": 7, "beat": 2, "was": {"bar": 6, "beat": 1}},
        {"name": "outro", "bar": 70}])
    _intro, verse, outro = load_song(folder).sections
    assert (verse.name, verse.position) == ("verse", (7, 2.0))
    assert (verse.backbeat, verse.hats, verse.note) == ("sidestick", "run", "quiet")
    assert verse.voicing == {"hihat_open": "ride_bell"}
    assert (outro.backbeat, outro.hats, outro.voicing) == ("", "", {})


@pytest.mark.parametrize(("sections", "says"), [
    ([{"name": "a", "bar": 5}, {"name": "b", "bar": 5}], "both start at bar 7"),
    ([{"name": "late", "bar": 79}], "after the last bar"),
    ([{"name": "off", "bar": 2, "beat": 5}], "4 beats"),
    ([{"name": "  ", "bar": 2}], "name"),
    ([{"name": "x", "bar": 0}], "bar"),
    ([{"name": "x", "bar": 3, "was": {"bar": 50, "beat": 1}}], "Load the page again"),
    ([{"name": "x", "bar": 3, "was": {"bar": 1, "beat": 1}},
      {"name": "y", "bar": 4, "was": {"bar": 1, "beat": 1}}], "Load the page again"),
])
def test_sections_that_make_no_sense_change_nothing(client, sections, says):
    before = version(client)
    response = put(client, "sections", sections=sections)
    assert response.status_code == 422
    assert says in response.json()["message"]
    assert version(client) == before


def test_sections_saved_over_somebody_else_are_refused(client, member):
    old = version(client)
    put(member, "sections", sections=[{"name": "intro", "bar": 2}])
    late = client.put(f"{SONG}/sections", json={"base_version": old, "sections": []})
    assert (late.status_code, late.json()["author"]) == (409, "B")


def test_nobody_signed_out_or_elsewhere_writes(anonymous, client):
    body = {"base_version": "x", "sections": []}
    assert anonymous.put(f"{SONG}/sections", json=body).status_code == 401
    assert client.put(f"{SONG}/sections", json=body,
                      headers={"origin": "https://evil.example.com"}).status_code == 403


# where bar 1 is in the recording ----------------------------------------------------------
def test_what_was_measured_about_the_recording_is_reused(client, folder):
    (folder / "practice").mkdir(exist_ok=True)
    (folder / "practice" / "align.yaml").write_text(
        'source: "m.wav"\nanchors:\n  - {bar: 2, at: 4.8}\n  - {bar: 1, at: 0.692}\n'
        "  - {bar: oops}\n", encoding="utf-8")
    found = client.get(f"{SONG}/arrangement").json()
    assert found["recording"] == {"source": "m.wav", "anchors": [
        {"bar": 1, "beat": 1.0, "at": 0.692}, {"bar": 2, "beat": 1.0, "at": 4.8}]}
    assert found["tempo_changes"] == []


@pytest.mark.parametrize("text", [None, "anchors: [", "[]", "anchors: {a: b}",
                                  "anchors:\n  - {bar: 1, at: .nan}\n"])
def test_a_recording_nobody_measured_or_a_broken_file_is_not_an_error(client, folder, text):
    if text is not None:
        (folder / "practice").mkdir(exist_ok=True)
        (folder / "practice" / "align.yaml").write_text(text, encoding="utf-8")
    response = client.get(f"{SONG}/arrangement")
    assert (response.status_code, response.json()["recording"]) == (200, None)


def test_tempo_changes_inside_a_song_are_told(client, folder):
    from rambass.timeline import TempoChange
    edit(folder, lambda s: s.tempo_changes.append(TempoChange(10, bpm=70)))
    assert client.get(f"{SONG}/arrangement").json()["tempo_changes"] == [{"bar": 10, "bpm": 70}]


# the pedal --------------------------------------------------------------------------------
def test_pedal_changes_are_saved_in_order(client, folder):
    page = put(client, "pedal", changes=[
        {"bar": 6, "memory": " u1-2 ", "name": " Lead "}, {"bar": 1, "memory": "p25-4"}])
    assert page.status_code == 200
    assert load_song(folder).patch_changes == [
        PatchChange(1, "P25-4"), PatchChange(6, "U01-2", "Lead")]
    assert piece(page.json(), "pedal")["state"] == "in_progress"
    pedal = client.get(f"{SONG}/pedal").json()
    assert (pedal["version"], pedal["not_needed"]) == (version(client), False)
    assert pedal["changes"][1] == {"bar": 6, "memory": "U01-2", "name": "Lead", "problem": None}


@pytest.mark.parametrize(("changes", "says"), [
    ([{"bar": 1, "memory": "U51-1"}], "U01-1"),
    ([{"bar": 1, "memory": ""}], "U01-1"),
    ([{"bar": 1, "memory": "U²-1"}], "U01-1"),
    ([{"bar": 1, "memory": "lead"}], "U01-1"),
    ([{"bar": 3, "memory": "U01-1"}, {"bar": 3, "memory": "U01-2"}], "bar 5"),
    ([{"bar": 79, "memory": "U01-1"}], "after the last bar"),
    ([{"bar": 0, "memory": "U01-1"}], "bar"),
])
def test_pedal_changes_that_cannot_be(client, changes, says):
    before = version(client)
    response = put(client, "pedal", changes=changes)
    assert response.status_code == 422 and says in response.json()["message"]
    assert version(client) == before


def test_a_song_that_needs_no_pedal_change(client, folder):
    page = put(client, "pedal", changes=[], not_needed=True).json()
    assert piece(page, "pedal")["state"] == "needs_listen"
    assert client.get(f"{SONG}/pedal").json()["not_needed"] is True
    both = put(client, "pedal", changes=[{"bar": 1, "memory": "U01-1"}], not_needed=True)
    assert both.status_code == 422
    put(client, "pedal", changes=[{"bar": 1, "memory": "U01-1"}])
    assert load_song(folder).gx100_not_needed is False


def test_the_sounds_on_offer_are_the_ones_the_band_wrote_down(client, data_dir, songs):
    config = data_dir / "project" / "config"
    config.mkdir(exist_ok=True)
    (config / "gx100.yaml").write_text(
        "sequential_default: false\nassignments:\n"
        '  - {bank: 0, pc: 1, memory: U01-2, note: "Lead"}\n', encoding="utf-8")
    edit(songs / SUPERMAN, lambda s: s.patch_changes.extend(
        [PatchChange(1, "U03-1", "Wah"), PatchChange(5, "U01-2", "Solo")]))
    edit(songs / MANLIO, lambda s: s.patch_changes.append(PatchChange(1, "U09-1", "x")))
    pedal = client.get(f"{SONG}/pedal").json()
    assert pedal["sounds"] == [{"memory": "U01-2", "name": "Lead"},
                               {"memory": "U03-1", "name": "Wah"},
                               {"memory": "U09-1", "name": "x"}]
    assert "program map" in pedal["changes"][0]["problem"]  # never guessed at


def test_a_broken_pedal_list_does_not_break_the_card(client, data_dir):
    config = data_dir / "project" / "config"
    config.mkdir(exist_ok=True)
    (config / "gx100.yaml").write_text("assignments: [", encoding="utf-8")
    pedal = client.get(f"{SONG}/pedal")
    assert pedal.status_code == 200 and pedal.json()["map_problem"]


def test_a_song_without_these_pieces_has_no_editor(client):
    page = client.get(f"/api/v1/songs/{TONNO}").json()
    for what, body in (("sections", {"sections": []}), ("pedal", {"changes": []})):
        response = client.put(f"/api/v1/songs/{TONNO}/{what}",
                              json={"base_version": page["version"], **body})
        assert response.status_code == 404


# bar 1 ------------------------------------------------------------------------------------
BASE = f"/api/v1/songs/{SUPERMAN}"
MAP = "practice/align.yaml"


def test_bar_one_marked_by_ear_is_saved_with_the_song(client, data_dir, songs):
    edit(songs / SUPERMAN, lambda s: setattr(s, "source_audio", "master.wav"))
    saved = client.put(f"{BASE}/bar-one", json={"at": 1.9612})
    assert saved.status_code == 200
    assert saved.json()["recording"] == {
        "source": "master.wav", "anchors": [{"bar": 1, "beat": 1.0, "at": 1.961}]}
    assert load_song(songs / SUPERMAN).align_anchor() == pytest.approx(1.961)
    client.put(f"{BASE}/bar-one", json={"at": 2.5})
    assert client.get(f"{BASE}/arrangement").json()["recording"]["anchors"][0]["at"] == 2.5


def test_bar_one_marked_by_ear_overrules_the_measured_one(client, folder, monkeypatch):
    """Paolo, 2026-12-29: "I fucking marked it, how am I supposed to save it then??" The page hid
    Save as soon as beats were measured. The ear wins: bar 1 moves, the other beats stay until
    they are measured again from it, which is asked for over the changed map."""
    target = folder / "practice" / "align.yaml"
    target.parent.mkdir(exist_ok=True)
    target.write_text("source: x.wav\nanchors:\n  - {bar: 1, at: 1.0}\n  - {bar: 2, at: 5.0}\n",
                      encoding="utf-8")
    drums = folder / "stems" / "drums.wav"
    drums.parent.mkdir(exist_ok=True)
    drums.write_bytes(b"RIFF")
    asked = []
    monkeypatch.setattr(client.app.state.jobs, "enqueue",
                        lambda ref, kind, params, author: asked.append((kind, params)))
    saved = client.put(f"{SONG}/bar-one", json={"at": 0.34})
    assert saved.status_code == 200, saved.text
    assert [a["at"] for a in saved.json()["recording"]["anchors"]] == [0.34, 5.0]
    assert ("align_fit", {"replace": True}) in asked


def test_bar_one_is_guessed_only_for_a_finished_base_nobody_has_marked(client, songs, monkeypatch):
    monkeypatch.setattr("rambass.hosted.routers.arrangement._guess", lambda _song: 1.5)
    assert client.get(f"{BASE}/bar-one").json() == {"guess": 1.5}
    assert client.get(f"{SONG}/bar-one").json() == {"guess": None}  # the drum work measures it
    client.put(f"{BASE}/bar-one", json={"at": 2})
    assert client.get(f"{BASE}/bar-one").json() == {"guess": None}
    assert client.put(f"{BASE}/bar-one", json={"at": -1}).status_code == 422
