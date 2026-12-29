"""The band under the new drums, lined up with the click by the site (`hosted/align_jobs.py`).

Paolo, 2026-12-23, on Tutti In Fila's drums page: "the band track is out of sync with the MIDI
... it's very hard to put down the MIDI if the music is out of sync", and then: "how would my
bandmates that don't run it locally do this if a song is out of sync and the warp file is stale?
Shouldn't there be a way to do this on the server and control via the UI or done automatically?"

The warp is numpy and ffmpeg, both in the image, so the site makes it, and makes it again by
itself when what it rests on changes. Since 2026-12-23 finding the beats is numpy too
(`rambass.beats`), so that is the site's job as well, and the original drums are stretched with the
band.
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
from rambass.align import AlignMap, Anchor, load_align
from rambass.beats import CHECK
from rambass.hosted import align_jobs
from rambass.review import ALIGNED_BED, WARPED_DRUMS, warp_state
from rambass.worker import WORKER_KINDS, abilities

API = "/api/v1"
DRUMS = f"{API}/songs/{MANLIO}/drums"
MAP, BED, DRUMS_STEM = "practice/align.yaml", "stems/no_drums.wav", "stems/drums.wav"
RATE = 8000


def _decode(path, sample_rate=48000, channels=2):
    with wave.open(str(path)) as handle:
        data = np.frombuffer(handle.readframes(handle.getnframes()), "<i2")
        data = data.reshape(-1, handle.getnchannels()).astype(np.float32) / 32767.0
        return data, handle.getframerate()


def _decode_mono(path, sample_rate=22050):
    data, rate = _decode(path)
    return data.mean(axis=1), rate


@pytest.fixture(autouse=True)
def no_ffmpeg_needed(monkeypatch):
    """`warp_bed` and the beat finder decode with ffmpeg; these files are WAVs this test wrote."""
    monkeypatch.setattr(audio_module, "load_audio", _decode)
    monkeypatch.setattr(audio_module, "load_mono", _decode_mono)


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


def drums_bytes(at=0.4, bpm=117.0, bars=16) -> bytes:
    """A drum stem with a hit on every beat, bar 1 at *at*."""
    beat = 60.0 / bpm
    seconds = at + bars * 4 * beat + 1.0
    out = np.zeros(int(seconds * RATE), dtype=np.float32)
    length = int(0.08 * RATE)
    burst = (np.random.default_rng(5).standard_normal(length)
             * np.exp(-np.arange(length) / (0.02 * RATE)) * 0.6)
    for k in range(bars * 4):
        start = int(round((at + k * beat) * RATE))
        out[start:start + length] += burst
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(np.repeat(np.clip(out, -1, 1) * 32767, 2).astype("<i2").tobytes())
    return buffer.getvalue()


def map_bytes(at=0.4, drift=0.0, bpm=117.0) -> bytes:
    beat = 60.0 / bpm
    anchors = [Anchor(bar=1, beat=1.0, at=at)] + [
        Anchor(bar=bar, beat=1.0, at=at + (bar - 1) * (4 * beat + drift)) for bar in range(2, 17)]
    text = yaml.safe_dump({"source": "take.wav", "detected_bpm": bpm, "anchors": [
        {"bar": a.bar, "at": round(a.at, 3)} for a in anchors]})
    return text.encode()


ORIGINAL = "practice/original-aligned.wav"


def test_the_whole_recording_is_put_on_the_click_too(client, song, store, jobs):
    """Paolo: the words are read against the original, warped so it is in step with the drums --
    not against the band without drums, nor the drums alone."""
    put(store, "source/take.wav", bed_bytes(value=0.4))
    put(store, BED, bed_bytes())
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    with wave.open(str(store.path(MANLIO, ORIGINAL))) as made:
        assert made.getnframes() / made.getframerate() == pytest.approx(16 * 4 * 60 / 117, abs=0.01)


def test_warps_made_before_the_whole_recording_get_only_that_at_start(client, song, store, jobs):
    put(store, BED, bed_bytes())
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    warped = store.version(MANLIO, ALIGNED_BED)
    store.path(MANLIO, "source/take.wav").parent.mkdir(parents=True, exist_ok=True)
    store.path(MANLIO, "source/take.wav").write_bytes(bed_bytes(value=0.4))  # listener not told
    align_jobs.at_start(jobs)
    assert jobs.wait_idle(30)
    assert store.path(MANLIO, ORIGINAL).is_file()
    assert store.version(MANLIO, ALIGNED_BED) == warped


BAR_ONE = b"anchors:\n  - {bar: 1, at: 0.4}\n"  # what `drums transcribe` writes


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
def test_with_no_bar_one_the_page_asks_for_the_drums_to_be_written_out(client, song, store, jobs):
    jobs.stop()  # so what the page says before the site has done it can be seen
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    state, side = band(client)
    assert (state["state"], state["kind"]) == ("missing", "drums_transcribe")
    assert "bar 1" in side["why"] and "Paolo" not in side["why"]


def test_with_no_bar_one_the_site_makes_no_map(client, song, store, jobs):
    """Measured on the review of af82148: guessed, Tutti In Fila's bar 1 came out at 14.270 s
    against the true 0.352 s (the drums enter at bar 7) and the map still looked healthy. So
    the site never guesses: a drum stem with a silent intro and no bar 1 makes no map, and the
    page asks for the drums to be written out, which measures bar 1."""
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes(at=6.0))
    assert jobs.wait_idle(60)
    assert "align_fit" not in [kind for kind, _ in kinds_of(jobs)]
    assert not store.path(MANLIO, MAP).exists()
    state, side = band(client)
    assert state["kind"] == "drums_transcribe" and "bar 1" in side["why"]


def test_asked_to_find_the_beats_with_no_bar_one_it_says_so(client, song, store, jobs):
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    jobs.enqueue(MANLIO, "align_fit", {}, "Ada")
    assert jobs.wait_idle(60)
    [row] = fits(jobs)
    assert row.state == "failed" and "bar 1" in row.message
    assert "/" not in row.message and "rambass" not in row.message
    assert not store.path(MANLIO, MAP).exists()


def test_a_bar_one_written_after_the_stems_finds_the_beats(client, song, store, jobs):
    """The transcription writes bar 1 alone, after the stems: that is when the fit can start."""
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    put(store, MAP, BAR_ONE)
    assert jobs.wait_idle(60)
    made = load_align(store.path(MANLIO, MAP))
    assert made.mode == "piecewise" and made.offset == 0.4 and len(made.anchors) > 50


def test_with_no_band_without_drums_the_page_offers_to_split_them_off(client, song, store):
    put(store, MAP, map_bytes())
    state, side = band(client)
    assert (state["kind"], state["params"]) == ("stems", {"only_drums": True})
    assert "Split off the drums" in side["why"]


def test_a_song_with_its_own_base_has_no_band_to_line_up(client, store):
    assert "finished" in align_jobs.needs(store.song(*SUPERMAN.split("/")))
    assert "finished" in align_jobs.fit_needs(store.song(*SUPERMAN.split("/")))


# ── finding the beats: the site's job now ────────────────────────────────
def test_finding_the_beats_is_the_sites_job_and_nobody_elses():
    """One fitter, not two: librosa on the PC made the map that put the intro of Tutti In Fila
    100 ms early, and `rambass.beats` does it in numpy on the server."""
    from rambass.hosted.jobs import KINDS

    assert "align_fit" not in WORKER_KINDS
    assert KINDS["align_fit"].place == "server"


def test_the_pc_is_not_asked_whether_it_can_find_beats(tmp_path, monkeypatch):
    from rambass import worker

    monkeypatch.setattr(worker, "ffmpeg_path", lambda: "ffmpeg")
    assert "align_fit" not in abilities(tmp_path, probe=lambda *_a: "")


def test_a_new_drum_stem_finds_the_beats_and_lines_everything_up(client, song, store, jobs):
    """Nobody presses anything: the stems arrive, the site finds the beats, and the new map lines
    up the band and the original drums."""
    put(store, MAP, BAR_ONE)
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes(), author="Ada")
    assert jobs.wait_idle(60)
    rows = {r.kind: r for r in jobs.of_song(MANLIO)}
    assert (rows["align_fit"].state, rows["align_fit"].place) == ("done", "server")
    assert rows["align_warp"].state == "done"
    made = load_align(store.path(MANLIO, MAP))
    assert len(made.anchors) > 16 * 4 * 0.9 and made.offset == pytest.approx(0.4, abs=0.01)
    stamps = provenance.read_stamps(store.song(*MANLIO.split("/")))
    assert stamps[MAP]["step"] == "align fit"
    assert set(stamps[MAP]["inputs"]) == {DRUMS_STEM, BED}
    assert store.path(MANLIO, WARPED_DRUMS).is_file()
    assert warp_state(store.song(*MANLIO.split("/"))).state == "current"


def test_bar_one_of_the_map_is_kept_when_the_beats_are_found(client, song, store, jobs):
    """The drum transcription writes a map with bar 1 alone; that is a measurement."""
    put(store, MAP, b"anchors:\n  - {bar: 1, at: 0.412}\n")
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    made = load_align(store.path(MANLIO, MAP))
    assert made.mode == "piecewise" and made.offset == 0.412


def edited_map(store, jobs):
    """A map the site made, then moved by ear."""
    put(store, MAP, BAR_ONE)
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    put(store, MAP, map_bytes(at=0.45))


def fits(jobs):
    return [r for r in jobs.of_song(MANLIO) if r.kind == "align_fit"]


def test_a_map_moved_by_ear_is_not_measured_over(client, song, store, jobs):
    edited_map(store, jobs)
    first = fits(jobs)[0].id
    put(store, DRUMS_STEM, drums_bytes(at=0.41))  # the drums split again
    assert jobs.wait_idle(60)
    assert fits(jobs)[0].id == first
    assert load_align(store.path(MANLIO, MAP)).offset == 0.45
    jobs.enqueue(MANLIO, "align_fit", {}, "Ada")
    assert jobs.wait_idle(60)
    [row] = fits(jobs)
    assert row.state == "failed" and "changed by hand" in row.message
    assert load_align(store.path(MANLIO, MAP)).offset == 0.45


def test_asked_to_replace_it_the_site_measures_a_map_moved_by_ear(client, song, store, jobs):
    edited_map(store, jobs)
    jobs.enqueue(MANLIO, "align_fit", {"replace": True}, "Ada")
    assert jobs.wait_idle(60)
    [row] = fits(jobs)
    assert row.state == "done"
    made = load_align(store.path(MANLIO, MAP))
    assert len(made.anchors) > 16 * 4 * 0.9 and made.offset == 0.45  # bar 1 is still kept


def test_a_pc_job_to_find_beats_left_waiting_is_taken_over_by_the_site(client, song, store,
                                                                      jobs):
    """Rows from before the move: the PC no longer asks for that kind, so they would wait for
    ever and block the site's own."""
    from rambass.hosted.db.models import Job

    put(store, MAP, BAR_ONE)
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    with jobs._change() as db:
        db.add(Job(ref=MANLIO, kind="align_fit", place="worker", author="Old",
                   params='{"replace": false}'))
    jobs.start()  # what the site does when it starts
    assert jobs.wait_idle(60)
    newest = next(r for r in jobs.of_song(MANLIO) if r.kind == "align_fit")
    assert (newest.place, newest.state) == ("server", "done")


def test_a_pc_job_taken_over_keeps_what_it_was_asked(client, song, store, jobs):
    """`replace` asked of the PC is still asked of the site: dropped, the job would refuse with
    "changed by hand", which is the opposite of the request."""
    from rambass.hosted.db.models import Job

    edited_map(store, jobs)
    with jobs._change() as db:
        db.add(Job(ref=MANLIO, kind="align_fit", place="worker", author="Old",
                   params='{"replace": true}'))
    jobs.start()
    assert jobs.wait_idle(60)
    newest = next(r for r in jobs.of_song(MANLIO) if r.kind == "align_fit")
    assert (newest.place, newest.state) == ("server", "done")
    assert len(load_align(store.path(MANLIO, MAP)).anchors) > 50


def test_the_page_says_how_close_the_original_lands_to_the_new_part(client, song, store, jobs):
    put(store, MAP, BAR_ONE)
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    page = client.get(DRUMS).json()
    assert page["band"]["lined_up"] == ""  # no part on the kit's grid yet to measure against
    store.path(MANLIO, CHECK).write_text(yaml.safe_dump({
        "warp": provenance.fingerprint(store.path(MANLIO, WARPED_DRUMS)),
        "measured_against": "midi/drums-restored.mid", "hits": 324, "matched": 291,
        "median_ms": 10.2, "p90_ms": 31.0, "signed_median_ms": -0.3}), encoding="utf-8")
    said = client.get(DRUMS).json()["band"]["lined_up"]
    assert "10 ms" in said and "31 ms" in said and "/" not in said
    # Out of how many: a hit with no drum of the original near it is not counted.
    assert "291" in said and "324" in said
    # And how many were not, said outright (review of 0d4b6b3: on Tutti In Fila that is 315 of
    # 1017, a third, which "of its 1017 hits" left for the reader to work out).
    assert "33 were not measured" in said


def test_when_only_the_original_drums_fell_behind_the_page_says_so(client, song, store, jobs):
    """The band plays fine; telling a bandmate it is out of date would send them looking."""
    put(store, MAP, BAR_ONE)
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    jobs.stop()
    store.path(MANLIO, WARPED_DRUMS).unlink()
    state, _side = band(client)
    assert state["kind"] == "align_warp"
    assert "original drums" in state["why"] and "The band" not in state["why"]


def test_the_kinds_are_offered_with_the_others(client, song):
    kinds = client.get(f"{API}/songs/{MANLIO}/jobs").json()["kinds"]
    assert kinds["align_warp"]["where"] == "server"
    assert kinds["align_fit"]["where"] == "server"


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


def kit_bytes(at=0.4, bpm=117.0, bars=16) -> bytes:
    """Kick on 1 and 3, snare on 2 and 4: a stem a transcription can place, bar 1 at *at*."""
    beat, rate = 60.0 / bpm, 22050
    out = np.zeros(int((at + bars * 4 * beat + 1.0) * rate), dtype=np.float32)
    n = int(0.12 * rate)
    t = np.arange(n) / rate
    kick = np.sin(2 * np.pi * 60 * t) * np.exp(-t / 0.05) * 0.8
    noise = np.random.default_rng(3).standard_normal(n)
    snare = (noise * 0.4 + np.sin(2 * np.pi * 200 * t) * 0.4) * np.exp(-t / 0.04)
    for k in range(bars * 4):
        start = int(round((at + k * beat) * rate))
        out[start:start + n] += kick if k % 2 == 0 else snare
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(np.repeat(np.clip(out, -1, 1) * 32767, 2).astype("<i2").tobytes())
    return buffer.getvalue()


def test_writing_out_the_drums_measures_bar_one_and_the_page_moves_on(client, song, store, jobs,
                                                                       monkeypatch):
    """Review of 0d4b6b3: the button the page offers for a missing bar 1 runs `drums transcribe`,
    which only ever wrote bar 1 from part stems -- and nothing the site makes is a part stem. So
    this runs the real command on a song with no parts, as Paolo's computer would."""
    pytest.importorskip("librosa")
    from rambass import audio
    from rambass.cli import main

    try:
        audio.ffmpeg_path()
    except Exception:  # noqa: BLE001 -- whatever says "no ffmpeg here"
        pytest.skip("needs ffmpeg")
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, kit_bytes())
    assert jobs.wait_idle(60)
    assert band(client)[0]["kind"] == "drums_transcribe"
    monkeypatch.chdir(song.dir.parents[2])
    assert main(["drums", "transcribe", MANLIO]) == 0
    written = song.path(MAP).read_bytes()
    assert load_align(song.path(MAP)).offset == pytest.approx(0.4, abs=0.03)
    assert band(client)[0]["kind"] != "drums_transcribe"
    # And when it arrives on the site, as the worker sends it, the beats are found.
    song.path(MAP).unlink()
    put(store, MAP, written)
    assert jobs.wait_idle(60)
    assert load_align(store.path(MANLIO, MAP)).mode == "piecewise"


def _written_out(song, stem):
    """What `drums transcribe` leaves behind: the first take, stamped with the stem it came from."""
    provenance.stamp(song, song.path("midi/drums-raw.mid"), step="drums transcribe",
                     inputs=[song.path(stem)])


def test_drums_written_out_without_finding_bar_one_are_not_offered_again(client, song, store,
                                                                         jobs):
    """The transcription ran on this very stem and still could not say where bar 1 is (the part
    did not sit on beats). Running it again gives the same answer, so the page says who can."""
    jobs.stop()
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    _written_out(store.song(*MANLIO.split("/")), DRUMS_STEM)
    state, side = band(client)
    assert (state["state"], state["kind"]) == ("missing", None)
    assert "bar 1" in state["why"] and "Paolo" in state["why"] and "by ear" in state["why"]
    assert "/" not in state["why"]


def test_drums_written_out_from_another_stem_are_offered_again(client, song, store, jobs):
    """The stem was split again since: a new transcription may well measure it."""
    jobs.stop()
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes(at=0.5))
    _written_out(store.song(*MANLIO.split("/")), DRUMS_STEM)
    put(store, DRUMS_STEM, drums_bytes())
    assert band(client)[0]["kind"] == "drums_transcribe"


def test_the_site_measures_the_gauge_against_the_part_it_has(client, song, store, jobs):
    """Deployed 2026-12-24: both songs had a part and fresh warps, and no gauge at all.

    `JobRun.work` copies only what the job names, and the warp named the map and the two stems,
    so `beats.part_hits` looked for the drum MIDI in a folder that had none and the check was
    quietly skipped -- the same warp on the PC wrote it (Tutti In Fila 12 / 57 ms, Manlio 9 / 24
    ms, measured by hand on the server)."""
    put(store, PART, part_bytes(song))
    put(store, MAP, map_bytes())
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    assert store.path(MANLIO, CHECK).is_file()
    said = client.get(DRUMS).json()["band"]["lined_up"]
    assert "ms of the new part's kick and snare" in said


PART = "midi/drums-quantized.mid"


def part_bytes(song, *, bars=16) -> bytes:
    """A part on the grid: kick and snare on every beat."""
    from rambass.drummap import load_drum_map
    from rambass.midiio import DrumPerformance, Hit, write_drum_midi

    timeline = song.timeline()
    part = DrumPerformance([Hit("kick" if k % 2 == 0 else "snare",
                                timeline.bar_beat_to_seconds(1 + k // 4, 1 + k % 4), 100)
                            for k in range(bars * 4)], timeline, "part")
    path = song.path("midi", "part-for-test.mid")
    write_drum_midi(path, part, load_drum_map(song.drum_map, None))
    return path.read_bytes()


def test_a_part_written_after_the_warps_is_measured_without_warping_again(
        client, song, store, jobs):
    """The gauge rests on the part as well as the warp, and measuring is seconds where the two
    warps are a minute of CPU: a new part is measured, and the warps are left as they are."""
    put(store, MAP, map_bytes())
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    assert not store.path(MANLIO, CHECK).is_file()
    warped = store.version(MANLIO, WARPED_DRUMS)
    put(store, PART, part_bytes(song))
    assert jobs.wait_idle(60)
    assert store.path(MANLIO, CHECK).is_file()
    assert store.version(MANLIO, WARPED_DRUMS) == warped
    first = yaml.safe_load(store.path(MANLIO, CHECK).read_text(encoding="utf-8"))
    # A part changed again is measured again, not left with the gauge of the one before.
    put(store, PART, part_bytes(song, bars=8))
    assert jobs.wait_idle(60)
    again = yaml.safe_load(store.path(MANLIO, CHECK).read_text(encoding="utf-8"))
    assert again["hits"] < first["hits"]


def test_warps_made_before_the_gauge_reached_the_site_are_measured_at_start(
        client, song, store, jobs):
    """What the site held when this was deployed: current warps, a part, and no gauge."""
    put(store, MAP, map_bytes())
    put(store, BED, bed_bytes())
    put(store, DRUMS_STEM, drums_bytes())
    assert jobs.wait_idle(60)
    store.path(MANLIO, PART).parent.mkdir(parents=True, exist_ok=True)
    store.path(MANLIO, PART).write_bytes(part_bytes(song))  # behind the listener's back
    warped = store.version(MANLIO, WARPED_DRUMS)
    align_jobs.at_start(jobs)
    assert jobs.wait_idle(60)
    assert store.path(MANLIO, CHECK).is_file()
    assert store.version(MANLIO, WARPED_DRUMS) == warped
    assert "ms of the new part's kick and snare" in client.get(DRUMS).json()["band"]["lined_up"]


# ── what the pages that judge against the grid may play ──────────────────
def on_click(client, ref=MANLIO):
    album, folder = ref.split("/")
    return client.get(f"{API}/songs/{album}/{folder}").json()["on_click"]


def test_the_song_page_names_the_one_sound_that_is_on_the_click(client, song, store, jobs):
    """Paolo, 2026-12-29: the Sections tab played the original under a click and nothing said so.
    "no fallback anywhere": the current stretched recording, or nothing and why."""
    put(store, "source/take.wav", bed_bytes(value=0.4))
    said = on_click(client)
    assert said["path"] is None and said["why"]
    put(store, BED, bed_bytes())
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    assert on_click(client) == {"path": ORIGINAL, "why": "", "kind": None, "params": {}}


def test_a_stretched_recording_that_fell_behind_is_not_named(client, song, store, jobs,
                                                             monkeypatch):
    put(store, "source/take.wav", bed_bytes(value=0.4))
    put(store, BED, bed_bytes())
    put(store, MAP, map_bytes())
    assert jobs.wait_idle(30)
    store.path(MANLIO, BED).write_bytes(bed_bytes(seconds=41))  # listener not told
    said = on_click(client)
    assert said["path"] is None and said["why"] and said["kind"] == align_jobs.KIND

