"""The drums go on the click by the beats of the recording, and again whenever those move.

`rambass drums transcribe` on Paolo's PC keeps what it heard (`midi/drums-detected.yaml`, seconds
of the recording) beside the MIDI. Placing it on the grid through `practice/align.yaml` is numpy
and needs no listening, so the site does it (`hosted/place_jobs.py`, the `drums_place` job) when
the map, what was heard or the tempo changes -- which is when the new part and the stretched
original would otherwise disagree about where the beats are.
"""

from __future__ import annotations

import numpy as np
import pytest
import yaml
from hosted_helpers import MANLIO
from test_drums_build import make

from rambass import provenance
from rambass.align import load_align
from rambass.drummap import load_drum_map
from rambass.hosted import place_jobs
from rambass.hosted.drum_jobs import take_behind
from rambass.midiio import Hit, read_drum_midi
from rambass.placement import grid_clock
from rambass.transcribe import HEARD_PATH, Heard, save_heard
from rambass.worker import WORKER_KINDS

MAP, RAW = "practice/align.yaml", "midi/drums-raw.mid"
BPM, AT = 117.0, 0.4
BEAT = 60.0 / BPM


@pytest.fixture
def song(client, data_dir):
    return make(data_dir, raw=False, drum_placement="map")


@pytest.fixture
def store(client):
    return client.app.state.store


@pytest.fixture
def jobs(client):
    return client.app.state.jobs


def map_bytes(*, lag=0.0, bars=16) -> bytes:
    """An anchor on every beat, the band *lag* seconds behind from beat 2 on."""
    anchors = [{"bar": 1, "at": AT}]
    for k in range(1, bars * 4):
        anchors.append({"bar": 1 + k // 4, "beat": 1 + k % 4,
                        "at": round(float(AT + k * BEAT + lag + 0.01 * np.sin(k / 5.0)), 4)})
    return yaml.safe_dump({"source": "take.wav", "detected_bpm": BPM,
                           "anchors": anchors}).encode()


def heard_bytes(tmp_path, *, bars=16) -> bytes:
    """Kick and snare on every beat of a recording that drifts like :func:`map_bytes`."""
    hits = [Hit("kick" if k % 2 == 0 else "snare",
                AT + k * BEAT + (0.0 if k == 0 else 0.01 * np.sin(k / 5.0)), 100)
            for k in range(bars * 4)]
    path = tmp_path / "heard.yaml"
    save_heard(path, Heard(hits=hits, merged=True, offset=AT))
    return path.read_bytes()


def put(store, path, data, author="Vik"):
    return store.write(MANLIO, path, data, author=author, base_version=store.version(MANLIO, path))


def rows(jobs):
    return [r for r in jobs.of_song(MANLIO) if r.kind == place_jobs.KIND]


def hits_of(store):
    song = store.song(*MANLIO.split("/"))
    return read_drum_midi(store.path(MANLIO, RAW), load_drum_map(song.drum_map, None)).hits


def test_what_was_heard_is_placed_by_the_map_without_anybody_asking(client, song, store, jobs,
                                                                     tmp_path):
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    put(store, MAP, map_bytes(), author="Ada")
    assert jobs.wait_idle(30)
    [row] = rows(jobs)
    assert (row.state, row.place, row.author) == ("done", "server", "Ada")
    times = sorted(h.time for h in hits_of(store))
    # Every beat of the recording on its beat of the grid, to within a MIDI tick.
    assert times == pytest.approx([k * BEAT for k in range(64)], abs=0.003)
    stamps = provenance.read_stamps(store.song(*MANLIO.split("/")))
    assert {MAP, HEARD_PATH} <= set(stamps[RAW]["inputs"])


@pytest.mark.parametrize("change", ["map", "tempo"])
def test_a_new_map_or_tempo_places_them_again(client, song, store, jobs, tmp_path, change):
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    first = store.version(MANLIO, RAW)
    if change == "map":
        put(store, MAP, map_bytes(lag=0.03))
    else:
        store.edit_song(MANLIO, lambda s: setattr(s, "bpm", 118.0), author="Ada",
                        base_version=store.version(MANLIO, "song.yaml"))
    assert jobs.wait_idle(30)
    assert store.version(MANLIO, RAW) != first
    now = store.song(*MANLIO.split("/"))
    assert not take_behind(now)  # the take follows the tempo now, it is not left behind
    clock = grid_clock(load_align(store.path(MANLIO, MAP)), now.timeline(), bars=now.bars)
    assert sorted(h.time for h in hits_of(store))[5] == pytest.approx(
        float(clock(AT + 5 * BEAT + 0.01 * np.sin(1.0))), abs=0.003)


def test_a_change_the_placement_does_not_rest_on_starts_nothing(client, song, store, jobs,
                                                                tmp_path):
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    store.edit_song(MANLIO, lambda s: setattr(s, "notes", "louder"), author="Ada",
                    base_version=store.version(MANLIO, "song.yaml"))
    put(store, "lyrics.txt", b"words")
    assert jobs.wait_idle(30)
    assert len(rows(jobs)) == 1


def test_a_take_changed_by_hand_is_not_placed_over(client, song, store, jobs, tmp_path):
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    edited = store.path(MANLIO, RAW).read_bytes() + b"\x00"
    put(store, RAW, edited)
    put(store, MAP, map_bytes(lag=0.03))
    assert jobs.wait_idle(30)
    assert store.path(MANLIO, RAW).read_bytes() == edited
    assert len(rows(jobs)) == 1


def test_a_take_nothing_says_how_it_was_made_is_not_placed_over(client, data_dir, store, jobs,
                                                                tmp_path):
    """Written before what was heard was kept, or by hand: it may be somebody's work."""
    make(data_dir, drum_placement="map")  # drums-raw.mid with no stamp
    before = store.path(MANLIO, RAW).read_bytes()
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    assert store.path(MANLIO, RAW).read_bytes() == before and not rows(jobs)


def test_with_nothing_heard_or_no_map_to_place_by_nothing_starts(client, song, store, jobs,
                                                                  tmp_path):
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    put(store, MAP, b"anchors:\n  - {bar: 1, at: 0.4}\n")
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    assert jobs.wait_idle(30)
    assert not rows(jobs) and not store.path(MANLIO, RAW).exists()


def test_what_is_missing_is_a_sentence(client, song, store, tmp_path):
    assert "Write out the drums" in place_jobs.needs(store.song(*MANLIO.split("/")))
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    why = place_jobs.needs(store.song(*MANLIO.split("/")))
    assert "Find the beats" in why and "/" not in why


def test_a_song_left_behind_before_a_restart_is_placed_at_the_start(client, song, store, jobs,
                                                                     tmp_path):
    """A map and what was heard that arrived while the site was away, written straight to the
    folder as the band test does: nothing writes to them to say so."""
    song.path("midi").mkdir(exist_ok=True)
    song.path(HEARD_PATH).write_bytes(heard_bytes(tmp_path))
    song.path("practice").mkdir(exist_ok=True)
    song.path(MAP).write_bytes(map_bytes())
    jobs.start()
    assert jobs.wait_idle(30)
    assert [r.state for r in rows(jobs)] == ["done"]
    assert len(hits_of(store)) == 64


def test_the_pc_sends_what_it_heard_with_the_take():
    outputs = WORKER_KINDS["drums_transcribe"].outputs(None, {})
    assert [(o.path, o.required) for o in outputs if o.path == HEARD_PATH] == [(HEARD_PATH, False)]


def test_the_kind_is_offered_with_the_others(client, song):
    kinds = client.get(f"/api/v1/songs/{MANLIO}/jobs").json()["kinds"]
    assert kinds[place_jobs.KIND]["where"] == "server"


def test_a_take_placed_again_still_says_which_stem_it_was_heard_in(client, song, store, jobs,
                                                                    tmp_path):
    """`align_jobs.written_out_from_this_stem` asks the take's stamp for the drum stem. Placed again
    on the site, the take rests on what was heard and the map, and the stem is in the stamp of
    what was heard -- so the page must look there too, or it offers to write the drums out again
    for nothing."""
    from rambass.hosted import align_jobs

    put(store, "stems/drums.wav", b"RIFF-a-drum-stem")
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    here = store.song(*MANLIO.split("/"))
    provenance.stamp(here, here.path(HEARD_PATH), step="drums detect",
                     inputs=[here.path("stems/drums.wav")])
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    now = store.song(*MANLIO.split("/"))
    assert "stems/drums.wav" not in provenance.read_stamps(now)[RAW]["inputs"]
    assert align_jobs.written_out_from_this_stem(now)


# ── by the map unless the song says otherwise (2026-12-24) ────────────────
def test_a_song_says_own_and_is_left_alone_until_it_no_longer_does(client, data_dir, store, jobs,
                                                                   tmp_path):
    """By the beats is every song's rule; `own` keeps a song whose review was done on the
    transcription's placement there. Taking it away places the take by the map straight away,
    with nothing listened to again."""
    make(data_dir, raw=False, drum_placement="own")
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    assert not rows(jobs) and not store.path(MANLIO, RAW).exists()
    said = place_jobs.needs(store.song(*MANLIO.split("/")))
    assert said == place_jobs.NOT_BY_MAP
    # Plain words for a bandmate: chosen in Song facts, so no song.yaml key.
    assert "placement" not in said and ":" not in said

    store.edit_song(MANLIO, lambda s: setattr(s, "drum_placement", ""), author="Ada",
                    base_version=store.version(MANLIO, "song.yaml"))
    assert jobs.wait_idle(30)
    assert [r.state for r in rows(jobs)] == ["done"]
    assert len(hits_of(store)) == 64


def test_a_song_is_placed_by_the_beats_without_asking(client, data_dir, store, jobs, tmp_path):
    make(data_dir, raw=False)
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    assert [r.state for r in rows(jobs)] == ["done"]
    assert len(hits_of(store)) == 64


# ── chosen on the site (completeness review) ─────────────────────────────
def test_placing_by_the_beats_is_chosen_in_song_facts(client, data_dir, store, jobs, tmp_path):
    """Paolo wants a part on the grid that cannot disagree with the stretched original, and the
    bandmates have no song.yaml to edit: Song facts says how the drums are placed, and saying
    "by the beats" places the take straight away, as declaring it by hand does."""
    from hosted_helpers import login

    make(data_dir, raw=False, drum_placement="own")
    put(store, HEARD_PATH, heard_bytes(tmp_path))
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    login(client)
    where = f"/api/v1/songs/{MANLIO}"
    page = client.get(where).json()
    assert page["facts"]["drum_placement"] == "own"

    response = client.patch(f"{where}/facts", json={"base_version": page["version"],
                                                    "drum_placement": ""})
    assert response.status_code == 200, response.text
    assert response.json()["facts"]["drum_placement"] == ""
    assert store.song(*MANLIO.split("/")).drum_placement == ""
    assert jobs.wait_idle(30)
    assert [r.state for r in rows(jobs)] == ["done"]
    assert len(hits_of(store)) == 64

    # And back: "own" is the transcription's own reading, and nothing else is accepted.
    version = client.get(where).json()["version"]
    assert client.patch(f"{where}/facts", json={"base_version": version,
                                                "drum_placement": "grid"}).status_code == 422
    back = client.patch(f"{where}/facts", json={"base_version": version, "drum_placement": "own"})
    assert back.status_code == 200, back.text
    assert store.song(*MANLIO.split("/")).drum_placement == "own"


def test_the_sentence_for_a_song_placed_its_own_way_says_where_to_choose(client, data_dir, store):
    make(data_dir, raw=False, drum_placement="own")
    said = place_jobs.needs(store.song(*MANLIO.split("/")))
    assert "Song facts" in said
