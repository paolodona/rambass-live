"""The studio-kit recording is made again by itself when the drum part changes, until the site
has the kit's own samples: the grid then plays every change on them, and it is made on asking."""

from __future__ import annotations

import os
from pathlib import Path

from hosted_helpers import MANLIO

from rambass.drummap import load_drum_map
from rambass.manifest import load_song
from rambass.midiio import DrumPerformance, Hit, write_drum_midi
from rambass.pieces import pieces_for, studio_recording
from rambass.worker import WORKER_KINDS

API = "/api/v1"
ALL = dict.fromkeys(WORKER_KINDS, "")
PC = "a" * 32


def part(tmp_path, client, *seconds):
    store = client.app.state.store
    song = store.song(*MANLIO.split("/"))
    performance = DrumPerformance([Hit("kick", s, 100) for s in seconds], song.timeline())
    path = tmp_path / "part.mid"
    write_drum_midi(path, performance, load_drum_map(song.drum_map, store.project))
    return path.read_bytes()


def put(client, path, data):
    store = client.app.state.store
    store.write(MANLIO, path, data, author="Ada", base_version=store.version(MANLIO, path))


def renders(client):
    got = client.get(f"{API}/songs/{MANLIO}/jobs").json()["jobs"]
    return [j for j in got if j["kind"] == "drums_render"]


def test_a_new_drum_part_queues_a_recording(client, tmp_path):
    put(client, "midi/drums-restored.mid", part(tmp_path, client, 1.0))
    assert [(j["state"], j["author"]) for j in renders(client)] == [("waiting", "Ada")]
    put(client, "midi/drums-restored.mid", part(tmp_path, client, 2.0))
    assert len(renders(client)) == 1


def test_an_earlier_step_that_is_not_the_part_queues_nothing(client, tmp_path):
    put(client, "midi/drums-raw.mid", part(tmp_path, client, 1.0))
    assert renders(client) == []


def test_it_waits_even_when_the_pc_says_it_cannot(client, tmp_path):
    jobs = client.app.state.jobs
    jobs.hello(PC, {**ALL, "drums_render": "The drum kit plays nothing."})
    put(client, "midi/drums-restored.mid", part(tmp_path, client, 1.0))
    assert [j["state"] for j in renders(client)] == ["waiting"]


def test_a_change_during_a_recording_queues_another(client, tmp_path):
    jobs = client.app.state.jobs
    put(client, "midi/drums-restored.mid", part(tmp_path, client, 1.0))
    claimed = jobs.claim(PC, ALL)
    put(client, "midi/drums-restored.mid", part(tmp_path, client, 2.0))
    jobs.fail(claimed["id"], PC, "The song was changed.")
    assert [j["state"] for j in renders(client)] == ["waiting"]
    assert jobs.claim(PC, ALL)["id"] == claimed["id"]


def test_with_the_kit_samples_on_the_site_it_is_made_only_on_asking(client, tmp_path):
    kit = Path(client.app.state.settings.data_dir) / "kit"
    kit.mkdir(parents=True, exist_ok=True)
    (kit / "kit.json").write_text("{}", encoding="utf-8")
    put(client, "midi/drums-restored.mid", part(tmp_path, client, 1.0))
    assert renders(client) == []
    asked = client.post(f"{API}/songs/{MANLIO}/jobs", json={"kind": "drums_render"})
    assert asked.is_success, asked.text
    assert [j["state"] for j in renders(client)] == ["waiting"]


def test_what_the_recording_is(client, songs, tmp_path):
    def song():
        return load_song(songs / MANLIO)

    assert studio_recording(song()) == ""
    put(client, "midi/drums-restored.mid", part(tmp_path, client, 1.0))
    assert studio_recording(song()) == "none"
    listen = songs / MANLIO / "qa" / "candidate.wav"
    listen.parent.mkdir(exist_ok=True)
    listen.write_bytes(b"RIFF")
    assert studio_recording(song()) == "current"
    os.utime(listen, (1_000_000, 1_000_000))
    assert studio_recording(song()) == "old"
    drums = next(p for p in pieces_for(song()) if p.key == "drums")
    assert not any("recording" in w or "studio kit" in w for w in drums.warnings)
    page = client.get(f"{API}/songs/{MANLIO}").json()
    assert next(p for p in page["pieces"] if p["key"] == "drums")["studio"] == "old"
