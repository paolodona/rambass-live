"""The drum grid's routes: what it shows, and what each change becomes in `song.yaml` and in the
notes ledger. The rules are the console's; `rambass.review` is asked what it would have done."""

from __future__ import annotations

import shutil
import subprocess
import wave
from dataclasses import replace

import numpy as np
import pytest
import yaml
from hosted_helpers import MANLIO, SUPERMAN, TONNO
from test_drums_build import SCRATCH, make

from rambass import provenance
from rambass.align import AlignMap, Anchor, save_align
from rambass.audio import ffmpeg_path
from rambass.drummap import load_drum_map
from rambass.hosted.drum_edits import read_ledger
from rambass.hosted.routers import drums as routes
from rambass.manifest import Addition, Section, load_song, save_song
from rambass.midiio import read_drum_midi
from rambass.review import (
    Note,
    add_note,
    load_done,
    load_review,
    merge_notes,
    promote_notes,
    set_section_done,
    write_ledger,
)

URL = f"/api/v1/songs/{MANLIO}/drums"
FREE = f"/api/v1/songs/{SCRATCH}/drums"


@pytest.fixture
def song(client, data_dir):
    return make(data_dir, sections=[Section("intro", 1), Section("verse", 5, 3.0),
                                    Section("chorus", 9, 3.0)],
                drum_additions=[Addition(9, 3.0, "crash", 110)], drum_removals=[])


@pytest.fixture
def scratch(client, data_dir):
    return make(data_dir, SCRATCH, raw=False, drums_origin="programmed", drum_additions=[],
                drum_removals=[], sections=[Section("a", 1), Section("b", 5), Section("a", 9)])


def show(client, url=URL, **params):
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def hits(page):
    return {(h[0], h[1], h[2]): h[3] for s in page["sections"] for h in s["hits"]}


def save(client, *edits, url=URL, sections=(), base=None, status=200):
    keys = ("kind", "bar", "beat", "instrument")
    body = {"base_version": base or show(client, url)["version"], "sections": list(sections),
            "edits": [e if isinstance(e, dict) else dict(zip(keys, e, strict=True))
                      for e in edits]}
    response = client.put(f"{url}/edits", json=body)
    assert response.status_code == status, response.text
    return response.json()


def ledger(song):
    path = song.path("qa", "review.yaml")
    return [(n.kind, n.bar, n.beat, n.instrument, n.swap_to, n.status)
            for n in load_review(path)[1]] if path.is_file() else []


def lines(song):
    song = load_song(song.dir)
    return ([(a.bar, a.beat, a.instrument) for a in song.drum_additions],
            [(r.bar, r.beat, r.instrument) for r in song.drum_removals])


# ── what the grid shows ──────────────────────────────────────────────────
def test_the_part_comes_by_section_with_its_bars(client, song):
    page = show(client)
    assert (page["start"], page["subdivision"], page["count_in_bars"]) == ("recording", 3, 2)
    assert [(s["name"], s["bar"], s["beat"]) for s in page["sections"]] == [
        ("intro", 1, 1.0), ("verse", 5, 3.0), ("chorus", 9, 3.0)]
    verse = page["sections"][1]
    assert [b["bar"] for b in verse["bars"]] == [5, 6, 7, 8, 9]
    assert all((5, 3.0) <= (h[0], h[1]) < (9, 3.0) for h in verse["hits"])
    everything = hits(page)
    assert everything[9, 3.0, "crash"] == 110
    assert next(h for h in page["sections"][2]["hits"] if h[2] == "crash")[4] == 1
    assert (2, 1.667, "hihat_closed") in everything  # the shuffle's third triplet
    assert page["rebuild"] is True


def test_what_plays_before_the_first_section_is_there_too(client, data_dir):
    make(data_dir, sections=[Section("verse", 3), Section("chorus", 9)])
    first = show(client)["sections"][0]
    assert (first["name"], first["bar"], first["end_bar"], first["marked"]) == (
        "Start", 1, 3, False)


def test_songs_whose_drums_are_finished_have_no_grid(client, songs):
    for ref in (SUPERMAN, TONNO):
        assert client.get(f"/api/v1/songs/{ref}/drums").status_code == 404


def test_a_song_without_a_part_says_what_it_needs(client, data_dir):
    song = make(data_dir, raw=False)
    page = show(client)
    assert page["needs"]["kind"] is None and page["start"] is None
    assert page["sections"][0]["hits"] == []
    song.path("source").mkdir(exist_ok=True)
    song.path("source", "take.mp3").write_bytes(b"x")
    assert show(client)["needs"]["kind"] == "stems"
    song.path("stems").mkdir(exist_ok=True)
    song.path("stems", "drums.wav").write_bytes(b"x")
    assert show(client)["needs"]["kind"] == "drums_transcribe"


def test_nobody_signed_out_sees_or_changes_anything(client, anonymous, song):
    client.cookies.clear()
    assert client.get(URL).status_code == 401
    assert client.put(f"{URL}/edits", json={"base_version": "x"}).status_code == 401


# ── changes ──────────────────────────────────────────────────────────────
def test_a_missing_hit_is_an_addition_and_a_promoted_note(client, song):
    page = save(client, {"kind": "missing-hit", "bar": 3, "beat": 2.333, "instrument": "kick",
                         "velocity": 77})
    assert hits(page)[3, 2.333, "kick"] == 77
    assert (3, 2.333, "kick") in lines(song)[0]
    assert ledger(song) == [("missing-hit", 3, 2.333, "kick", "", "promoted")]
    assert "2.333" in song.path("qa", "review.md").read_text(encoding="utf-8")


def test_an_extra_hit_is_a_removal(client, song):
    page = save(client, ("extra-hit", 3, 1, "kick"))
    assert (3, 1.0, "kick") not in hits(page)
    assert lines(song) == ([(9, 3.0, "crash")], [(3, 1.0, "kick")])


def test_a_swap_is_one_decision_and_two_edits(client, song):
    page = save(client, {"kind": "swap-hit", "bar": 3, "beat": 1, "instrument": "hihat_closed",
                         "swap_to": "crash", "velocity": 101})
    assert (3, 1.0, "hihat_closed") not in hits(page) and hits(page)[3, 1.0, "crash"] == 101
    assert lines(song) == ([(9, 3.0, "crash"), (3, 1.0, "crash")], [(3, 1.0, "hihat_closed")])
    assert ledger(song) == [("swap-hit", 3, 1.0, "hihat_closed", "crash", "promoted")]


def test_a_declared_hit_is_retracted_and_a_declared_swap_moves_the_line(client, song):
    page = save(client, {"kind": "swap-hit", "bar": 9, "beat": 3, "instrument": "crash",
                         "swap_to": "crash_2"})
    assert lines(song) == ([(9, 3.0, "crash_2")], [])
    assert hits(page)[9, 3.0, "crash_2"] == 110
    page = save(client, ("extra-hit", 9, 3, "crash_2"))
    assert (9, 3.0, "crash_2") not in hits(page)
    assert lines(song)[0] == []


def test_a_crash_on_another_crash_is_not_mistaken_for_its_neighbour(client, song):
    """The part of the band that hit bar 9 beat 4.667: declared crash, wrong drum, one hit out."""
    save(client, {"kind": "missing-hit", "bar": 9, "beat": 4.667, "instrument": "crash",
                  "velocity": 100})
    page = save(client, {"kind": "swap-hit", "bar": 9, "beat": 4.667, "instrument": "crash",
                         "swap_to": "hihat_open"})
    at = {name for bar, beat, name in hits(page) if (bar, beat) == (9, 4.667)}
    assert "crash" not in at and "hihat_open" in at
    assert ledger(song) == [("missing-hit", 9, 4.667, "hihat_open", "", "promoted")]


@pytest.mark.parametrize(("there", "back"), [
    (("missing-hit", 3, 2.333, "kick"), ("extra-hit", 3, 2.333, "kick")),
    (("extra-hit", 3, 1, "kick"), ("missing-hit", 3, 1, "kick")),
    (("extra-hit", 9, 3, "crash"), ("missing-hit", 9, 3, "crash")),
    ({"kind": "swap-hit", "bar": 3, "beat": 1, "instrument": "hihat_closed", "swap_to": "ride"},
     {"kind": "swap-hit", "bar": 3, "beat": 1, "instrument": "ride", "swap_to": "hihat_closed"}),
])
def test_taking_a_change_back_leaves_nothing_behind(client, song, there, back):
    before, page = lines(song), hits(show(client))
    save(client, there)
    after = save(client, back)
    assert set(hits(after)) == set(page)
    assert (lines(song), ledger(song)) == (before, [])


def test_a_change_leaves_every_other_hit_as_it_was(client, song):
    """A declared hit without a loudness plays at the median of its drum. On Manlio, changing one
    tom moved four others by one step."""
    page = show(client)
    snares = sorted((v, k) for k, v in hits(page).items() if k[2] == "snare")
    loudest = snares[-1][1]
    empty = next((b, 1.333, "snare") for b in range(5, 9) if (b, 1.333, "snare") not in hits(page))
    made = load_song(song.dir)
    made.drum_additions = [*made.drum_additions, Addition(empty[0], 4 / 3, "snare")]
    save_song(made)
    before = hits(show(client))
    after = hits(save(client, ("extra-hit", *loudest)))
    assert loudest in before and loudest not in after
    assert {k: v for k, v in before.items() if k != loudest} == after
    page = show(client)
    key = next(n["key"] for n in page["notes"] if n["status"] == "promoted")
    back = client.post(f"{URL}/notes/act", json={"key": key, "action": "demote",
                                                 "base_version": page["version"]})
    assert back.status_code == 200, back.text
    assert hits(show(client)) == before


def test_how_loud_a_found_hit_is_can_be_set_again_and_again(client, song):
    for loud in (90, 30):
        page = save(client, {"kind": "velocity", "bar": 3, "beat": 1, "instrument": "kick",
                             "velocity": loud})
        assert hits(page)[3, 1.0, "kick"] == loud
    assert lines(song) == ([(9, 3.0, "crash"), (3, 1.0, "kick")], [(3, 1.0, "kick")])
    assert ledger(song) == []
    page = save(client, ("extra-hit", 3, 1, "kick"))
    assert (3, 1.0, "kick") not in hits(page)
    assert lines(song) == ([(9, 3.0, "crash")], [(3, 1.0, "kick")])


def test_a_hit_both_found_and_declared_goes_and_changes_like_any_other(client, song):
    save(client, {"kind": "missing-hit", "bar": 3, "beat": 1, "instrument": "kick",
                  "velocity": 90})
    page = save(client, {"kind": "velocity", "bar": 3, "beat": 1, "instrument": "kick",
                         "velocity": 60})
    assert hits(page)[3, 1.0, "kick"] == 60
    page = save(client, ("extra-hit", 3, 1, "kick"))
    assert (3, 1.0, "kick") not in hits(page)


def test_the_same_story_as_the_console(client, song, tmp_path):
    """Filed and promoted by the console's own functions, the song and the ledger are the same."""
    other = replace(load_song(song.dir), directory=tmp_path)
    (tmp_path / "qa").mkdir()
    told = [Note(3, 2.333, kind="missing-hit", instrument="tom_mid", velocity=80),
            Note(3, 2.333, kind="swap-hit", instrument="tom_mid", swap_to="tom_high"),
            Note(4, 1.0, kind="extra-hit", instrument="kick"),
            Note(9, 3.0, kind="swap-hit", instrument="crash", swap_to="china")]
    for note in told:
        notes = add_note(other, replace(note))
        promote_notes(other, notes)
        notes = merge_notes(notes)[0]
        write_ledger(other, notes)
        save(client, {"kind": note.kind, "bar": note.bar, "beat": note.beat,
                      "instrument": note.instrument, "swap_to": note.swap_to or None,
                      "velocity": note.velocity})
    ours = load_song(song.dir)
    assert [(a.bar, a.beat, a.instrument, a.velocity) for a in ours.drum_additions] == [
        (a.bar, a.beat, a.instrument, a.velocity) for a in other.drum_additions]
    assert [(r.bar, r.beat, r.instrument) for r in ours.drum_removals] == [
        (r.bar, r.beat, r.instrument) for r in other.drum_removals]
    assert sorted(ledger(song)) == sorted(
        (n.kind, n.bar, n.beat, n.instrument, n.swap_to, "promoted") for n in notes)


def test_sections_can_be_told_how_to_play(client, song):
    sections = [{"bar": 5, "beat": 3, "hats": "run", "voicing": {"hihat_closed": "ride"}}]
    seen = client.post(f"{URL}/preview", json={"sections": sections}).json()
    assert (7, 2.667, "ride") in hits(seen)
    assert load_song(song.dir).sections[1].hats == ""  # a look, not a change
    page = save(client, sections=sections)
    assert hits(page) == hits(seen)
    assert load_song(song.dir).sections[1].voicing == {"hihat_closed": "ride"}
    bad = [{"bar": 5, "beat": 3, "hats": "what"}]
    assert client.post(f"{URL}/preview", json={"sections": bad}).status_code == 422
    save(client, sections=bad, status=422)


def test_nothing_is_saved_over_somebody_elses_work(client, song):
    old = show(client)["version"]
    save(client, ("extra-hit", 3, 1, "kick"))
    answer = save(client, ("extra-hit", 4, 1, "kick"), base=old, status=409)
    assert answer["error"] == "conflict" and answer["author"] == "A"
    assert lines(song)[1] == [(3, 1.0, "kick")] and len(ledger(song)) == 1


@pytest.mark.parametrize("edit", [
    ("missing-hit", 99, 1, "kick"), ("missing-hit", 3, 5.5, "kick"),
    ("missing-hit", 3, 1, "gong"), ("swap-hit", 3, 1, "kick"),
])
def test_impossible_changes_are_refused_whole(client, song, edit):
    before = lines(song)
    save(client, ("extra-hit", 3, 1, "kick"), edit, status=422)
    assert (lines(song), ledger(song)) == (before, [])


def test_a_ledger_nobody_can_read_is_not_written_over(client, song):
    song.path("qa").mkdir(exist_ok=True)
    path = song.path("qa", "review.yaml")
    path.write_text("notes: [{bar: x", encoding="utf-8")
    assert client.get(URL).status_code == 422
    assert client.put(f"{URL}/done", json={"bar": 1, "done": True}).status_code == 422
    assert path.read_text(encoding="utf-8") == "notes: [{bar: x"


# ── a part written here ──────────────────────────────────────────────────
def test_a_whole_part_written_from_nothing(client, scratch):
    page = show(client, FREE)
    assert (page["start"], page["keeps_notes"], hits(page)) == ("scratch", False, {})
    edits = [{"kind": "missing-hit", "bar": bar, "beat": beat, "instrument": name,
              "velocity": 100}
             for bar in range(1, 17) for beat, name in ((1, "kick"), (2, "snare"), (3, "kick"))]
    page = save(client, *edits, url=FREE)
    assert len(hits(page)) == 48
    assert ledger(scratch) == []
    assert "from the grid" not in scratch.path("song.yaml").read_text(encoding="utf-8")
    page = save(client, ("extra-hit", 1, 1, "kick"), url=FREE)
    assert len(hits(page)) == 47 and lines(scratch)[1] == []


def test_a_song_that_waits_for_a_recording_can_be_written_here_instead(client, data_dir):
    song = make(data_dir, raw=False, drum_additions=[], drum_removals=[], sections=[])
    assert show(client)["needs"] and show(client, scratch=True)["needs"] is None
    page = save(client, ("missing-hit", 1, 1, "kick"))
    assert hits(page) == {(1, 1.0, "kick"): 100}
    assert load_song(song.dir).drums_origin == "programmed"


# ── notes and ticks ──────────────────────────────────────────────────────
def test_a_note_is_filed_decided_and_taken_back(client, song):
    body = {"kind": "swap-hit", "bar": 3, "beat": 1, "instrument": "hihat_closed",
            "swap_to": "splash"}
    notes = client.post(f"{URL}/notes", json=body).json()["notes"]
    assert [n["status"] for n in notes] == ["open"]
    act = f"{URL}/notes/act"
    key = notes[0]["key"]
    stale = client.post(act, json={"key": key, "action": "promote", "base_version": "old"})
    assert stale.status_code == 409
    page = client.post(act, json={"key": key, "action": "promote",
                                  "base_version": show(client)["version"]}).json()
    assert (3, 1.0, "splash") in hits(page)
    refused = client.post(act, json={"key": key, "action": "remove"})
    assert refused.status_code in (409, 422) and ledger(song)
    page = client.post(act, json={"key": key, "action": "demote",
                                  "base_version": page["version"]}).json()
    assert (3, 1.0, "hihat_closed") in hits(page) and page["notes"][0]["status"] == "open"
    assert client.post(act, json={"key": key, "action": "dismiss"}).json()["notes"][0][
        "status"] == "dismissed"
    assert client.post(act, json={"key": key, "action": "remove"}).json()["notes"] == []
    assert client.post(act, json={"key": key, "action": "remove"}).status_code == 404


def test_a_remark_needs_words_and_changes_nothing(client, song):
    body = {"kind": "timing", "bar": 3, "beat": 1}
    if "timing" not in routes.NOTE_KINDS:
        body["kind"] = "other"
    assert client.post(f"{URL}/notes", json=body).status_code == 422
    before = song.path("song.yaml").read_bytes()
    assert client.post(f"{URL}/notes", json={**body, "comment": "late?"}).status_code == 201
    assert song.path("song.yaml").read_bytes() == before


def test_sections_are_ticked_off_and_notes_stay(client, member, song):
    client.post(f"{URL}/notes", json={"kind": "other", "bar": 3, "comment": "hm"})
    client.put(f"{URL}/done", json={"bar": 1, "beat": 1, "done": True})
    answer = member.put(f"{URL}/done", json={"bar": 5, "beat": 3, "done": True}).json()
    assert answer["done"] == [[1, 1.0], [5, 3.0]] and len(answer["notes"]) == 1
    assert [s["done"] for s in show(client)["sections"]] == [True, True, False]
    client.put(f"{URL}/done", json={"bar": 1, "beat": 1, "done": False})
    assert [s["done"] for s in show(client)["sections"]] == [False, True, False]
    assert client.put(f"{URL}/done", json={"bar": 2, "done": True}).status_code == 404
    assert yaml.safe_load(song.path("qa", "review.yaml").read_text(encoding="utf-8"))["done"]


def test_a_second_remark_at_the_same_place_is_not_lost(client, song):
    for words in ("late?", "yes, late", "late?"):
        notes = client.post(f"{URL}/notes", json={"kind": "other", "bar": 3,
                                                  "comment": words}).json()["notes"]
    assert [n["comment"] for n in notes] == ["late?\nyes, late"]


def test_the_ledger_reads_and_ticks_like_the_consoles(client, song):
    save(client, ("extra-hit", 3, 1, "kick"))
    client.post(f"{URL}/notes", json={"kind": "other", "bar": 6, "comment": "è, ♪: \"x\""})
    client.put(f"{URL}/done", json={"bar": 5, "beat": 3, "done": True})
    path = song.path("qa", "review.yaml")
    ours = read_ledger(client.app.state.store, MANLIO)
    assert (ours.version, ours.notes) == load_review(path) and ours.done == load_done(path)
    before = path.read_bytes().replace(b"\r\n", b"\n")
    set_section_done(load_song(song.dir), 5, 3.0, True)
    assert path.read_bytes().replace(b"\r\n", b"\n") == before


# ── listening ────────────────────────────────────────────────────────────
def tone(path, seconds=40.0, rate=8000):
    """Each second at its own loudness, so a cut in the wrong place is a wrong number."""
    path.parent.mkdir(parents=True, exist_ok=True)
    level = np.repeat(np.arange(int(seconds)) * 500, rate).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(level.tobytes())


def line_up(song, at=1.5):
    song.path("practice").mkdir(exist_ok=True)
    save_align(song.path("practice", "align.yaml"),
               AlignMap(source="take.mp3", anchors=[Anchor(bar=1, beat=1.0, at=at)]))


def warped(song):
    """A band lined up with the click, stamped as `align --warp` and the site's job stamp it: an
    unstamped one is behind (review.warp_state) and does not play."""
    tone(song.path("practice", "no_drums-aligned.wav"))
    provenance.stamp(song, song.path("practice", "no_drums-aligned.wav"), step="align warp",
                     inputs=[song.path("practice", "align.yaml"),
                             song.path("stems", "no_drums.wav")])


def test_each_take_has_its_own_band_or_none(client, song):
    tone(song.path("stems", "drums.wav"))
    tone(song.path("stems", "no_drums.wav"))
    audio = show(client)["audio"]
    assert not any(side["available"] for side in audio.values())
    assert audio["ref"]["why"]
    line_up(song)
    audio = show(client)["audio"]  # measured, not stretched: still nothing stands in
    assert not any(side["available"] for side in audio.values())
    assert "lined up" in audio["cand-band"]["why"]
    assert client.get(f"{URL}/clip", params={"side": "ref", "bar": 1}).status_code == 404
    tone(song.path("practice", "no_drums-aligned.wav"))
    assert not show(client)["audio"]["cand-band"]["available"]  # nothing says what it is
    warped(song)
    audio = show(client)["audio"]
    assert {k for k, side in audio.items() if side["available"]} == {"cand-band"}
    warped_both(song)
    audio = show(client)["audio"]
    assert {k for k, side in audio.items() if side["available"]} == {"ref", "ref-band",
                                                                     "cand-band"}


def test_a_recording_that_was_not_split_is_not_played(client, song):
    """It runs on its own clock, so it is not "the original" of anything on the grid."""
    tone(song.path("source", "take.wav"))
    line_up(song)
    audio = show(client)["audio"]
    assert not audio["ref"]["available"] and not audio["ref-band"]["available"]
    assert audio["ref"]["why"]


def test_the_base_of_the_song_is_not_its_drums(client, song):
    tone(song.path("render", "manlio.wav"))
    assert not show(client)["audio"]["cand"]["available"]


def test_a_clip_is_cut_on_the_grid(client, song, monkeypatch):
    tone(song.path("stems", "drums.wav"))
    tone(song.path("stems", "no_drums.wav"))
    line_up(song)
    warped_both(song)
    cuts = []

    def cut(source, target, start, duration):
        cuts.append((source.name, round(start, 3), round(duration, 3)))
        target.write_bytes(b"fLaC")

    monkeypatch.setattr(routes, "cut_flac", cut)
    verse = show(client)["sections"][1]
    for side in ("ref", "cand-band", "ref"):
        answer = client.get(f"{URL}/clip", params={"side": side, "bar": 5, "beat": 3,
                                                   "v": verse["clips"][side]})
        assert answer.status_code == 200 and "immutable" in answer.headers["cache-control"]
        assert answer.headers["content-type"] == "audio/flac"
    start, long = round(verse["start"], 3), round(verse["duration"], 3)
    assert cuts == [("drums-aligned.wav", start, long), ("no_drums-aligned.wav", start, long)]
    gone = client.get(f"{URL}/clip", params={"side": "ref", "bar": 5, "beat": 3, "v": "0" * 16})
    assert gone.status_code == 404


def warped_both(song):
    """The band and the original drums, both stretched with the map, as the site's job does."""
    warped(song)
    tone(song.path("practice", "drums-aligned.wav"), seconds=41)
    provenance.stamp(song, song.path("practice", "drums-aligned.wav"), step="align warp",
                     inputs=[song.path("practice", "align.yaml"), song.path("stems", "drums.wav")])


def test_with_the_drums_stretched_too_every_side_is_on_the_grid(client, song, monkeypatch):
    """Tutti In Fila, 2026-12-23: within verse-1 the original drums on their own clock drifted up
    to 380 ms from the same beat of the new part, so switching sides did not land on the same
    moment. With both warps current, all four sides start and last the same, and the original is
    the stretched drum stem with the stretched band under it."""
    tone(song.path("stems", "drums.wav"))
    tone(song.path("stems", "no_drums.wav"))
    tone(song.path("qa", "candidate.wav"), seconds=42)
    line_up(song)
    warped_both(song)
    cuts = []

    def cut(source, target, start, duration):
        cuts.append((source.name, round(start, 3), round(duration, 3)))
        target.write_bytes(b"fLaC")

    monkeypatch.setattr(routes, "cut_flac", cut)
    page = show(client)
    assert all(page["audio"][side]["available"] for side in ("ref", "ref-band", "cand",
                                                              "cand-band"))
    verse = page["sections"][1]
    assert verse["original"] == {"start": verse["start"], "duration": verse["duration"],
                                 "clock": "grid"}
    for side in ("ref", "ref-band", "cand", "cand-band"):
        answer = client.get(f"{URL}/clip", params={"side": side, "bar": 5, "beat": 3,
                                                   "v": verse["clips"][side]})
        assert answer.status_code == 200, side
    start, long = round(verse["start"], 3), round(verse["duration"], 3)
    # The band under either side is one file cut at one place: one clip, cut once.
    assert cuts == [("drums-aligned.wav", start, long), ("no_drums-aligned.wav", start, long),
                    ("candidate.wav", start, long)]
    assert verse["clips"]["ref-band"] == verse["clips"]["cand-band"]


def test_while_the_stretched_drums_are_behind_the_original_is_not_played(client, song):
    """Paolo, 2026-12-29: "no fallback anywhere". It used to play on its own clock instead."""
    tone(song.path("stems", "drums.wav"))
    tone(song.path("stems", "no_drums.wav"))
    line_up(song)
    warped_both(song)
    tone(song.path("stems", "drums.wav"), seconds=43)  # split again: that warp is behind
    page = show(client)
    assert not page["audio"]["ref"]["available"] and not page["audio"]["ref-band"]["available"]
    assert page["audio"]["ref"]["why"] and page["sections"][1]["original"] is None


def test_a_real_cut_is_exact_even_before_the_recording_starts(tmp_path):
    try:
        ffmpeg = ffmpeg_path()
    except Exception:  # noqa: BLE001
        pytest.skip("no ffmpeg")
    if not shutil.which(str(ffmpeg)):
        pytest.skip("no ffmpeg")
    source, target = tmp_path / "in.wav", tmp_path / "out.flac"
    tone(source)
    for start, second, wanted in ((10.5, 1.0, 5500), (-2.0, 1.0, 0), (-2.0, 5.5, 1500)):
        routes.cut_flac(source, target, start, 8.0)
        raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(target), "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
        samples = np.frombuffer(raw, "<i2")
        assert abs(len(samples) - 8 * 44100) <= 1
        assert abs(int(samples[int(second * 44100)]) - wanted) < 40


def test_the_studio_kit_only_counts_while_it_plays_this_part(client, song):
    tone(song.path("qa", "candidate.wav"))
    assert show(client)["studio_kit"] is False
    jobs = client.app.state.jobs
    jobs.enqueue(MANLIO, "drums_rebuild", {}, "Ada")
    assert jobs.wait_idle()
    tone(song.path("qa", "candidate.wav"))
    assert show(client)["studio_kit"] is True
    save(client, ("extra-hit", 3, 1, "kick"))
    assert show(client)["studio_kit"] is False
    jobs.stop()


def test_add_song_is_not_touched_by_reading(client, song):
    before = {p: p.stat().st_mtime_ns for p in song.dir.rglob("*") if p.is_file()}
    show(client)
    assert before == {p: p.stat().st_mtime_ns for p in song.dir.rglob("*") if p.is_file()}


def test_saving_the_sections_makes_the_midi_again_by_itself(client, data_dir):
    """Paolo: "what is wrong with updating the midi automatically?" -- it waited for a button."""
    make(data_dir, sections=[Section("intro", 1),
                             Section("verse", 5, voicing={"hihat_closed": "ride"})])
    jobs = client.app.state.jobs
    jobs.enqueue(MANLIO, "drums_rebuild", {}, "Ada")
    assert jobs.wait_idle(30)
    page = client.get(f"/api/v1/songs/{MANLIO}").json()
    saved = client.put(f"/api/v1/songs/{MANLIO}/sections", json={
        "base_version": page["version"], "sections": [
            {"name": "intro", "bar": 1, "beat": 1, "was": {"bar": 1, "beat": 1}},
            {"name": "verse", "bar": 3, "beat": 1, "was": {"bar": 5, "beat": 1}}]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["remaking"] == ["drums"]
    assert jobs.wait_idle(30)
    assert show(client)["rebuild"] is False


def evened(client, data_dir):
    """A part whose sections were evened out, and a bar the vote changed."""
    song = make(data_dir, sections=[Section("intro", 1), Section("verse", 5)],
                drum_additions=[], drum_removals=[])
    jobs = client.app.state.jobs
    jobs.enqueue(MANLIO, "drums_rebuild", {"even_out": True}, "Ada")
    assert jobs.wait_idle(30)
    voted = set(hits(show(client)))
    take = read_drum_midi(song.path("midi", "drums-quantized.mid"),
                          load_drum_map(song.drum_map, None))
    changed = next(bar for bar in range(5, 16) if
                   {(round(take.timeline.seconds_to_bar_beat(h.time)[1], 2), h.instrument)
                    for h in take.hits if take.timeline.seconds_to_bar_beat(h.time)[0] == bar}
                   != {(round(k[1], 2), k[2]) for k in voted if k[0] == bar})
    return song, changed


def keep(client, bar, on=True, **more):
    response = client.put(f"{URL}/keep", json={"base_version": show(client)["version"],
                                               "bar": bar, "keep": on, **more})
    assert response.status_code == 200, response.text
    return response.json()


def kept(page):
    return {b["bar"] for s in page["sections"] for b in s["bars"] if b["keep"]}


def test_keep_holds_the_bar_as_it_is_on_screen(client, data_dir):
    """Paolo, 2026-12-30: "I fixed it completely, then I saved, and it reverted". Keep put the
    bar back to how it was played, under corrections made to the evened-out one."""
    song, bar = evened(client, data_dir)
    fixed = hits(save(client, ("missing-hit", bar, 1, "crash")))
    jobs = client.app.state.jobs
    jobs.enqueue(MANLIO, "drums_rebuild", {}, "Ada")
    assert jobs.wait_idle(30)
    page = keep(client, bar)
    assert hits(page) == fixed and page["rebuild"] is False  # the very same part
    assert kept(page) == {bar}
    assert load_song(song.dir).drum_keep == []  # no other bar's vote moves
    off = keep(client, bar, False)
    assert hits(off) == fixed and kept(off) == set()
    assert load_song(song.dir).drum_held == {}


def test_a_held_bar_stays_when_the_sections_are_voted_on_again(client, data_dir):
    song, bar = evened(client, data_dir)
    before = {k: v for k, v in hits(keep(client, bar)).items() if k[0] == bar}
    changed = load_song(song.dir)
    changed.sections = [Section("intro", 1), Section("verse", 5), Section("outro", 13)]
    save_song(changed)
    assert {k: v for k, v in hits(show(client)).items() if k[0] == bar} == before


def test_a_bar_held_before_evening_out_is_not_evened(client, data_dir):
    song = make(data_dir, sections=[Section("intro", 1), Section("verse", 5)],
                drum_additions=[], drum_removals=[])
    before = {k: v for k, v in hits(keep(client, 8)).items() if k[0] == 8}
    assert load_song(song.dir).drum_keep == [8]
    jobs = client.app.state.jobs
    jobs.enqueue(MANLIO, "drums_rebuild", {"even_out": True}, "Ada")
    assert jobs.wait_idle(30)
    assert {k: v for k, v in hits(show(client)).items() if k[0] == 8} == before


def test_a_held_bar_is_corrected_like_any_other(client, data_dir):
    song, bar = evened(client, data_dir)
    page = keep(client, bar)
    one, loud = next((k, v) for k, v in hits(page).items() if k[0] == bar)
    assert one not in hits(save(client, ("extra-hit", *one)))
    assert hits(save(client, {"kind": "missing-hit", "bar": one[0], "beat": one[1],
                              "instrument": one[2], "velocity": loud})) == hits(page)
    louder = hits(save(client, {"kind": "velocity", "bar": one[0], "beat": one[1],
                                "instrument": one[2], "velocity": 33}))
    assert louder[one] == 33


@pytest.mark.parametrize("velocity", [0, 45])
def test_a_hit_taken_out_before_the_bar_was_held_can_be_put_back(client, data_dir, velocity):
    song, bar = evened(client, data_dir)
    one = next(k for k in hits(show(client)) if k[0] == bar)
    save(client, ("extra-hit", *one))
    keep(client, bar)
    page = save(client, {"kind": "missing-hit", "bar": one[0], "beat": one[1],
                         "instrument": one[2], "velocity": velocity})
    assert one in hits(page)
    if velocity:
        assert hits(page)[one] == velocity


def test_a_bar_can_still_be_had_as_it_was_played_and_the_midi_follows(client, data_dir):
    """What Keep used to do, and the way to get back a fill that evening out took."""
    song, bar = evened(client, data_dir)
    start = show(client)
    page = keep(client, bar, as_played=True)
    assert page["rebuild"] is True and kept(page) == {bar}
    assert {k for k in hits(page) if k[0] == bar} != {k for k in hits(start) if k[0] == bar}
    assert load_song(song.dir).drum_keep == [bar]
    stale = client.put(f"{URL}/keep", json={"base_version": start["version"], "bar": 16,
                                            "keep": True})
    assert stale.status_code == 409
    assert keep(client, bar, False)["rebuild"] is False


def test_bringing_back_an_earlier_song_takes_the_drums_along(client, song):
    """Undo from the history. The notes about hits that are gone go too, what somebody else
    ticked meanwhile stays, and the MIDI is made again from what the song says now."""
    before, start = hits(show(client)), show(client)["version"]
    heard = client.post(f"{URL}/notes", json={"kind": "extra-hit", "bar": 2, "beat": 1,
                                              "instrument": "hihat_closed", "comment": "hm"})
    key = heard.json()["notes"][0]["key"]
    client.post(f"{URL}/notes/act", json={"key": key, "action": "promote", "base_version": start})
    save(client, ("missing-hit", 3, 1, "crash"), {
        "kind": "swap-hit", "bar": 9, "beat": 3, "instrument": "crash", "swap_to": "splash"})
    client.put(f"{URL}/done", json={"bar": 1, "beat": 1, "done": True})
    jobs = client.app.state.jobs
    jobs.enqueue(MANLIO, "drums_rebuild", {}, "Ada")
    assert jobs.wait_idle(30)
    old = client.get(f"/api/v1/songs/{MANLIO}/history?path=song.yaml").json()["versions"][-1]
    back = client.post(f"/api/v1/songs/{MANLIO}/restore", json={"version_id": old["id"]})
    assert back.status_code == 200 and back.json()["remaking"] == ["drums"]
    assert jobs.wait_idle(30)
    page = show(client)
    assert hits(page) == before and not page["rebuild"] and not page["by_hand"]
    assert [(n["kind"], n["status"]) for n in page["notes"]] == [("extra-hit", "open")]
    assert page["sections"][0]["done"]


def test_bar_1_marked_by_ear_does_not_play_the_recording_along(client, scratch):
    """Lined up by bar 1 alone the band drifts against the grid, so it is not played."""
    tone(scratch.path("source", "take.wav"))
    made = load_song(scratch.dir)
    made.source_audio = "take.wav"
    save_song(made)
    page = show(client, FREE, bar1=2.5)
    assert not page["audio"]["ref"]["available"]
    assert page["sections"][1]["original"] is None


def test_a_slower_clip_is_its_own_file(client, song, monkeypatch):
    tone(song.path("stems", "drums.wav"))
    tone(song.path("stems", "no_drums.wav"))
    line_up(song)
    warped_both(song)
    cuts = []

    def cut(source, target, start, duration, speed=100):
        cuts.append(speed)
        target.write_bytes(b"fLaC")

    monkeypatch.setattr(routes, "cut_flac", cut)
    verse = show(client)["sections"][1]
    for speed in (100, 50, 75, 50):
        answer = client.get(f"{URL}/clip", params={"side": "ref", "bar": 5, "beat": 3,
                                                   "v": verse["clips"]["ref"], "speed": speed})
        assert answer.status_code == 200
    assert cuts == [100, 50, 75]
    assert client.get(f"{URL}/clip", params={"side": "ref", "bar": 5, "beat": 3,
                                             "speed": 60}).status_code == 422


def test_a_slower_cut_is_longer_at_the_same_pitch(tmp_path):
    try:
        ffmpeg = ffmpeg_path()
    except Exception:  # noqa: BLE001
        pytest.skip("no ffmpeg")
    if not shutil.which(str(ffmpeg)):
        pytest.skip("no ffmpeg")
    source, target = tmp_path / "in.wav", tmp_path / "out.flac"
    rate = 44100
    wave_in = np.sin(2 * np.pi * 440 * np.arange(rate * 4) / rate) * 8000
    with wave.open(str(source), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        out.writeframes(wave_in.astype("<i2").tobytes())
    routes.cut_flac(source, target, 0.0, 2.0, speed=50)
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(target), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    samples = np.frombuffer(raw, "<i2").astype(float)
    assert abs(len(samples) - 4 * rate) <= rate // 100
    middle = samples[rate:rate * 3]
    loudest = np.argmax(np.abs(np.fft.rfft(middle))) * rate / len(middle)
    assert abs(loudest - 440) < 3


def test_the_part_can_be_had_with_one_track_for_each_drum(client, song):
    assert client.get(f"{URL}/by-drum.mid").status_code == 404
    client.app.state.jobs.enqueue(MANLIO, "drums_rebuild", {}, "Ada")
    assert client.app.state.jobs.wait_idle()
    answer = client.get(f"{URL}/by-drum.mid")
    assert answer.status_code == 200 and answer.content.startswith(b"MThd")
    assert "attachment" in answer.headers["content-disposition"]
    assert "by-drum.mid" in answer.headers["content-disposition"]
    client.app.state.jobs.stop()


# the pitch switch --------------------------------------------------------------------------
def at_gig_pitch(song):
    """The gig a step down, the album half a step down: the recording goes down a semitone."""
    made = load_song(song.dir)
    made.tuning, made.recording_tuning = -2, -1
    save_song(made)


def test_only_what_was_taken_from_the_recording_moves_to_the_gig_pitch(client, song,
                                                                         monkeypatch):
    """The drums are never shifted: not the stem, not the studio kit's take. The browser says
    only "gig"; which side moves, and how far, is the server's."""
    # Three different files, or the same bytes are one clip.
    for seconds, name in ((43, "stems/drums.wav"), (44, "stems/no_drums.wav"),
                          (42, "qa/candidate.wav")):
        tone(song.path(*name.split("/")), seconds=seconds)
    at_gig_pitch(song)
    line_up(song)
    warped_both(song)
    cuts = []

    def cut(source, target, start, duration, speed=100, shift=0):
        cuts.append((source.name, speed, shift))
        target.write_bytes(b"fLaC")

    monkeypatch.setattr(routes, "cut_flac", cut)
    verse = show(client)["sections"][1]

    def get(side, **more):
        answer = client.get(f"{URL}/clip", params={"side": side, "bar": 5, "beat": 3,
                                                   "v": verse["clips"][side], **more})
        assert answer.status_code == 200, answer.text
        return answer

    for side in ("ref", "ref-band", "cand", "cand-band"):
        get(side, shift=-1)
    # The band under either side is one file, so one clip.
    assert cuts == [("drums-aligned.wav", 100, 0), ("no_drums-aligned.wav", 100, -1),
                    ("candidate.wav", 100, 0)]
    # A drum side asked at the gig pitch is the very file it always was.
    cuts.clear()
    assert get("ref").headers["etag"] == get("ref", shift=-1).headers["etag"]
    assert cuts == []
    # The band at the original pitch is a file of its own, and so is each speed.
    assert get("ref-band").headers["etag"] != get("ref-band", shift=-1).headers["etag"]
    get("ref-band", shift=-1, speed=50)
    get("ref-band", shift=-1, speed=50)
    assert cuts == [("no_drums-aligned.wav", 100, 0), ("no_drums-aligned.wav", 50, -1)]
    assert client.get(f"{URL}/clip", params={"side": "ref-band", "bar": 5, "beat": 3,
                                             "shift": 13}).status_code == 422


def test_a_shifted_slow_cut_keeps_its_length_and_moves_its_pitch(tmp_path):
    """Pitch and speed together: half speed is twice as long, an octave down is half the
    frequency, and neither changes the other."""
    try:
        ffmpeg = ffmpeg_path()
    except Exception:  # noqa: BLE001
        pytest.skip("no ffmpeg")
    if not shutil.which(str(ffmpeg)):
        pytest.skip("no ffmpeg")
    filters = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True,
                             text=True).stdout
    if " rubberband " not in filters:
        pytest.skip("this ffmpeg has no rubberband")
    source, target = tmp_path / "in.wav", tmp_path / "out.flac"
    rate = 44100
    wave_in = np.sin(2 * np.pi * 440 * np.arange(rate * 4) / rate) * 8000
    with wave.open(str(source), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        out.writeframes(wave_in.astype("<i2").tobytes())
    for speed, shift, seconds, pitch in ((50, -12, 4, 220), (100, -1, 2, 440 * 2 ** (-1 / 12))):
        routes.cut_flac(source, target, 0.0, 2.0, speed=speed, shift=shift)
        raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(target), "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
        samples = np.frombuffer(raw, "<i2").astype(float)
        assert abs(len(samples) - seconds * rate) <= rate // 100
        middle = samples[rate // 2:len(samples) - rate // 2]
        loudest = np.argmax(np.abs(np.fft.rfft(middle))) * rate / len(middle)
        assert abs(loudest - pitch) < 3, (speed, shift, loudest)


def test_a_shifted_cut_starts_where_the_plain_one_does(tmp_path):
    """The band at the gig pitch still has to sit under the grid. Measured on the real bands of
    Manlio and Tutti In Fila: rubberband's own delay is taken back; the shifted clip is the same
    length and its onsets land 0.5-6 ms late, never measurably early (about 2 ms typical)."""
    try:
        ffmpeg = ffmpeg_path()
    except Exception:  # noqa: BLE001
        pytest.skip("no ffmpeg")
    if not shutil.which(str(ffmpeg)) or " rubberband " not in subprocess.run(
            [ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True).stdout:
        pytest.skip("no ffmpeg with rubberband")
    rate = 44100
    signal = np.zeros(rate * 6)
    for at in np.arange(0.25, 5.5, 0.5):  # a plucked note every half second
        n = np.arange(int(rate * 0.3))
        signal[int(at * rate):int(at * rate) + len(n)] += (
            np.sin(2 * np.pi * 330 * n / rate) * np.exp(-n / rate * 12) * 12000)
    source = tmp_path / "in.wav"
    with wave.open(str(source), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        out.writeframes(signal.astype("<i2").tobytes())

    def onsets(shift):
        target = tmp_path / f"{shift}.flac"
        routes.cut_flac(source, target, 1.0, 4.0, shift=shift)
        raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(target), "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
        samples = np.abs(np.frombuffer(raw, "<i2").astype(float))
        assert abs(len(samples) - 4 * rate) <= 1
        loud = np.flatnonzero(samples > samples.max() * 0.3)
        return loud[np.insert(np.diff(loud) > rate // 10, 0, True)] / rate

    plain, moved = onsets(0), onsets(-1)
    assert len(plain) == len(moved) == 8
    assert np.max(np.abs(plain - moved)) < 0.006


def test_a_choked_crash_saved_on_the_grid_is_choked_in_the_file_reaper_gets(client, song):
    """The grid said "Crash, choked" and the studio kit played a ringing crash."""
    save(client, {"kind": "missing-hit", "bar": 3, "beat": 1, "instrument": "crash_choke"})
    jobs = client.app.state.jobs
    jobs.enqueue(MANLIO, "drums_rebuild", {}, "Ada")
    assert jobs.wait_idle(30)

    path = song.path("midi", "drums-restored.mid")
    assert [h.instrument for h in read_drum_midi(path).hits
            if h.instrument.startswith("crash")].count("crash_choke") == 1
    project = song.path("reaper", "manlio.RPP").read_text(encoding="utf-8")
    assert "a9 31 7f" in project and "a9 31 00" in project
    page = show(client)
    assert page["rebuild"] is False and (3, 1.0, "crash_choke") in hits(page)


def test_the_whole_song_is_one_clip_from_the_first_section_to_the_last(client, song, monkeypatch):
    tone(song.path("stems", "drums.wav"))
    tone(song.path("stems", "no_drums.wav"))
    line_up(song)
    warped_both(song)
    cuts = []

    def cut(source, target, start, duration):
        cuts.append((source.name, round(start, 3), round(duration, 3)))
        target.write_bytes(b"fLaC")

    monkeypatch.setattr(routes, "cut_flac", cut)
    page = show(client)
    first, last = page["sections"][0], page["sections"][-1]
    for side in ("ref", "ref-band"):
        answer = client.get(f"{URL}/clip", params={"side": side, "bar": 1, "whole": 1,
                                                   "v": page["whole"]["clips"][side]})
        assert answer.status_code == 200, answer.text
    start = round(first["start"], 3)
    long = round(last["start"] + last["duration"] - first["start"], 3)
    assert cuts == [("drums-aligned.wav", start, long), ("no_drums-aligned.wav", start, long)]
