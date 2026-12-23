"""The band under the new drums, lined up with the click by the site (`hosted/align_jobs.py`).

Paolo, 2026-12-23, on Tutti In Fila's drums page: "the band track is out of sync with the MIDI
... it's very hard to put down the MIDI if the music is out of sync", and then: "how would my
bandmates that don't run it locally do this if a song is out of sync and the warp file is stale?
Shouldn't there be a way to do this on the server and control via the UI or done automatically?"

The warp is numpy and ffmpeg, both in the image, so the site makes it, and makes it again by
itself when what it rests on changes. Finding the beats needs librosa, so that is a job for the PC
like the other heavy ones.
"""

from __future__ import annotations

import io
import wave

import numpy as np
import pytest
import yaml
from hosted_helpers import MANLIO, SUPERMAN
from test_drums_build import make

from rambass import audio as audio_module
from rambass import provenance
from rambass.align import AlignMap, Anchor
from rambass.hosted import align_jobs
from rambass.review import ALIGNED_BED, warp_state
from rambass.worker import WORKER_KINDS, abilities, check_params

API = "/api/v1"
DRUMS = f"{API}/songs/{MANLIO}/drums"
MAP, BED = "practice/align.yaml", "stems/no_drums.wav"
RATE = 8000


def _decode(path, sample_rate=48000, channels=2):
    with wave.open(str(path)) as handle:
        data = np.frombuffer(handle.readframes(handle.getnframes()), "<i2")
        data = data.reshape(-1, handle.getnchannels()).astype(np.float32) / 32767.0
        return data, handle.getframerate()


@pytest.fixture(autouse=True)
def no_ffmpeg_needed(monkeypatch):
    """`warp_bed` decodes with ffmpeg; these files are WAVs this test wrote."""
    monkeypatch.setattr(audio_module, "load_audio", _decode)


@pytest.fixture
def song(client, data_dir):
    return make(data_dir)


@pytest.fixture
def store(client):
    return client.app.state.store


@pytest.fixture
def jobs(client):
    return client.app.state.jobs


def bed_bytes(seconds=40.0, value=0.25) -> bytes:
    """Louder every second, so a warp along another map is other bytes."""
    buffer = io.BytesIO()
    level = np.repeat(np.arange(int(seconds)) / seconds * value * 32767, RATE)
    with wave.open(buffer, "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(np.repeat(level, 2).astype("<i2").tobytes())
    return buffer.getvalue()


def map_bytes(at=0.4, drift=0.0, bpm=117.0) -> bytes:
    beat = 60.0 / bpm
    anchors = [Anchor(bar=1, beat=1.0, at=at)] + [
        Anchor(bar=bar, beat=1.0, at=at + (bar - 1) * (4 * beat + drift)) for bar in range(2, 17)]
    text = yaml.safe_dump({"source": "take.wav", "detected_bpm": bpm, "anchors": [
        {"bar": a.bar, "at": round(a.at, 3)} for a in anchors]})
    return text.encode()


def put(store, path, data, author="Vik"):
    return store.write(MANLIO, path, data, author=author, base_version=store.version(MANLIO, path))


def band(client):
    page = client.get(DRUMS).json()
    return page["band"], page["audio"]["cand-band"]


def kinds_of(jobs):
    return [(row.kind, row.state) for row in jobs.of_song(MANLIO)]


# ── made on the site, by itself ──────────────────────────────────────────
def test_a_new_map_lines_the_band_up_without_anybody_asking(client, song, store, jobs):
    put(store, BED, bed_bytes())
    put(store, MAP, map_bytes(), author="Ada")
    assert jobs.wait_idle(30)
    [row] = [r for r in jobs.of_song(MANLIO) if r.kind == "align_warp"]
    assert (row.state, row.place, row.author) == ("done", "server", "Ada")
    with wave.open(str(store.path(MANLIO, ALIGNED_BED))) as made:
        assert made.getnframes() / made.getframerate() == pytest.approx(16 * 4 * 60 / 117, abs=0.01)
    stamps = yaml.safe_load(store.path(MANLIO, "provenance.yaml").read_text(encoding="utf-8"))
    assert stamps[ALIGNED_BED]["step"] == "align warp"
    assert warp_state(store.song(*MANLIO.split("/"))).state == "current"
    state, side = band(client)
    assert state["state"] == "current" and side["available"]


@pytest.mark.parametrize("change", ["bed", "map", "tempo"])
def test_a_change_under_the_band_lines_it_up_again(client, song, store, jobs, change):
    """Tutti In Fila on 2026-12-22: the stems were split again after the warp was made, and the
    band under the new drums drifted until somebody ran a command on Paolo's PC."""
    put(store, BED, bed_bytes())
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    first = store.version(MANLIO, ALIGNED_BED)
    if change == "bed":
        put(store, BED, bed_bytes(value=0.5))
    elif change == "map":
        put(store, MAP, map_bytes(drift=0.004))
    else:
        store.edit_song(MANLIO, lambda s: setattr(s, "bpm", 118.0), author="Ada",
                        base_version=store.version(MANLIO, "song.yaml"))
    assert jobs.wait_idle(30)
    assert store.version(MANLIO, ALIGNED_BED) != first
    assert warp_state(store.song(*MANLIO.split("/"))).state == "current"


def test_a_change_the_band_does_not_rest_on_starts_nothing(client, song, store, jobs):
    put(store, BED, bed_bytes())
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    before = len(jobs.of_song(MANLIO))
    store.edit_song(MANLIO, lambda s: setattr(s, "notes", "louder"), author="Ada",
                    base_version=store.version(MANLIO, "song.yaml"))
    put(store, "lyrics.txt", b"words")
    assert jobs.wait_idle(30)
    assert [r.kind for r in jobs.of_song(MANLIO)].count("align_warp") == 1
    assert len(jobs.of_song(MANLIO)) == before


def test_a_band_left_behind_before_a_restart_is_lined_up_at_the_start(client, song, store, jobs):
    """What makes Tutti In Fila right after this deploy: its warp is behind already, and nothing
    will write to it to say so."""
    song.path("stems").mkdir(exist_ok=True)
    song.path(BED).write_bytes(bed_bytes())
    song.path("practice").mkdir(exist_ok=True)
    song.path(MAP).write_bytes(map_bytes())
    song.path(ALIGNED_BED).write_bytes(bed_bytes(seconds=2))  # made by old code, never stamped
    jobs.start()
    assert jobs.wait_idle(30)
    assert ("align_warp", "done") in kinds_of(jobs)
    assert warp_state(store.song(*MANLIO.split("/"))).state == "current"


def test_a_band_that_is_behind_is_not_played_under_the_new_drums(client, song, store, jobs):
    """Same rule as a missing one (review.aligned_bed_path): a band that drifts is heard as drums
    in the wrong place. It is silent, and the page says it is being lined up."""
    put(store, BED, bed_bytes())
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    jobs.stop()  # so the change below is seen before it is put right
    song.path(BED).write_bytes(bed_bytes(value=0.6))
    state, side = band(client)
    assert state["state"] == "behind" and state["kind"] == "align_warp"
    assert not side["available"] and "lined up again" in side["why"]


# ── what has to come first, said on the page ─────────────────────────────
def test_with_no_beats_found_the_page_offers_to_find_them(client, song, store):
    put(store, BED, bed_bytes())
    state, side = band(client)
    assert (state["state"], state["kind"]) == ("missing", "align_fit")
    assert "beats" in side["why"] and "Paolo makes it" not in side["why"]


def test_with_no_band_without_drums_the_page_offers_to_split_them_off(client, song, store):
    put(store, MAP, map_bytes())
    state, side = band(client)
    assert (state["kind"], state["params"]) == ("stems", {"only_drums": True})
    assert "Split off the drums" in side["why"]


def test_a_song_with_its_own_base_has_no_band_to_line_up(client, store):
    assert "finished" in align_jobs.needs(store.song(*SUPERMAN.split("/")))


# ── finding the beats: the PC's job ──────────────────────────────────────
def test_finding_the_beats_is_a_pc_job_that_keeps_a_map_moved_by_ear():
    kind = WORKER_KINDS["align_fit"]
    assert kind.argv(None, check_params("align_fit", {}), MANLIO) == [
        "align", MANLIO, "--fit", "--unless-edited"]
    assert kind.argv(None, check_params("align_fit", {"replace": True}), MANLIO) == [
        "align", MANLIO, "--fit"]
    assert [o.path for o in kind.outputs(None, {})] == [MAP]


def test_finding_the_beats_needs_the_drums_on_their_own(client, song, store):
    assert "Split" in WORKER_KINDS["align_fit"].needs(store.song(*MANLIO.split("/")))
    put(store, "stems/drums.wav", bed_bytes())
    assert WORKER_KINDS["align_fit"].needs(store.song(*MANLIO.split("/"))) == ""
    assert WORKER_KINDS["align_fit"].needs(store.song(*SUPERMAN.split("/")))


def test_the_pc_says_it_cannot_find_beats_without_librosa(tmp_path, monkeypatch):
    from rambass import worker

    monkeypatch.setattr(worker, "ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr(worker, "_has", lambda *names: "librosa" not in names)
    said = abilities(tmp_path, probe=lambda *_a: "")
    assert "not installed" in said["align_fit"]


def test_a_map_that_arrives_from_the_pc_is_lined_up_by_the_site(client, song, store, jobs):
    """The two halves meet: the PC's fit lands as a new align.yaml, and that is a change the
    site acts on. Stamped as the PC stamps it, with Windows line endings in its fingerprint."""
    put(store, BED, bed_bytes())
    data = map_bytes()
    song.path("practice").mkdir(exist_ok=True)
    song.path(MAP).write_bytes(data.replace(b"\n", b"\r\n"))
    provenance.stamp(song, song.path(MAP), step="align fit", inputs=[])
    stamps = provenance.read_stamps(song)
    song.path(MAP).unlink()
    put(store, "provenance.yaml", yaml.safe_dump(stamps).encode())
    put(store, MAP, data)  # the site keeps text with LF
    assert jobs.wait_idle(30)
    assert ("align_warp", "done") in kinds_of(jobs)
    assert provenance.verdict(store.song(*MANLIO.split("/")), MAP).state != "edited"


def test_the_kinds_are_offered_with_the_others(client, song):
    kinds = client.get(f"{API}/songs/{MANLIO}/jobs").json()["kinds"]
    assert kinds["align_warp"]["where"] == "server"
    assert kinds["align_fit"]["where"] == "worker"


def test_the_map_that_makes_a_plan_unusable_is_a_sentence(client, song, store, jobs):
    put(store, BED, bed_bytes())
    bad = AlignMap(anchors=[Anchor(bar=1, beat=1.0, at=0.4), Anchor(bar=2, beat=1.0, at=0.5),
                            Anchor(bar=3, beat=1.0, at=8.0)])
    text = yaml.safe_dump({"source": "take.wav", "anchors": [
        {"bar": a.bar, "at": a.at} for a in bad.anchors]})
    put(store, MAP, text.encode())
    assert jobs.wait_idle(30)
    [row] = [r for r in jobs.of_song(MANLIO) if r.kind == "align_warp"]
    assert row.state == "failed" and "beats" in row.message and "practice/" not in row.message
