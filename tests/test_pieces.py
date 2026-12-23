"""What each song still needs, read off its files. The rules: docs/hosted.md."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from rambass import pieces as rules
from rambass import provenance
from rambass.manifest import Addition, PatchChange, Section, Song, load_song, save_song
from rambass.pieces import PIECES, RESTS_ON, pieces_for, progress, studio_recording

REPO = Path(__file__).resolve().parents[1]
SRT = "1\r\n00:00:04,000 --> 00:00:06,000\r\nLa prima riga vera\r\n"


def wav(seconds: float = 1.0, *, rate: int = 8000, fill: bytes = b"\x01") -> bytes:
    data = fill * int(seconds * rate)
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate, 1, 8)
    body = b"WAVEfmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data))
    return b"RIFF" + struct.pack("<I", len(body) + len(data)) + body + data


def midi(marker: int = 0) -> bytes:
    track = bytes([0, 0xFF, 0x01, 1, marker, 0, 0xFF, 0x2F, 0])
    return (b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480)
            + b"MTrk" + struct.pack(">I", len(track)) + track)


def mp4(payload: bytes = b"x") -> bytes:
    def box(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", 8 + len(data)) + name + data
    return box(b"ftyp", b"isom") + box(b"mdat", payload) + box(b"moov", b"index")


PNG = b"\x89PNG\r\n\x1a\n" + b"pixels" + b"\x00\x00\x00\x00IEND\xaeB`\x82"


def put(song: Song, path: str, data: bytes | str) -> Path:
    target = song.path(*path.split("/"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data.encode() if isinstance(data, str) else data)
    return target


@pytest.fixture
def make(project):
    """A saved, otherwise empty song: what `rambass new` leaves behind."""
    def build(**fields) -> Song:
        fields.setdefault("sections", [Section("intro", 1)])
        item = Song(slug="prova", title="Prova", album="demo", **fields,
                    directory=project.songs_dir / "demo" / "01-prova")
        save_song(item)
        return item
    return build


@pytest.fixture
def full(make) -> Song:
    """Every piece complete, nothing approved."""
    song = make(bpm=100.0, bars=2, patch_changes=[PatchChange(1, "U01-1")],
                sections=[Section("intro", 1), Section("verse", 2)])
    put(song, "midi/drums-restored.mid", midi())
    put(song, "render/prova.wav", wav(4.8))
    put(song, "render/sticks.wav", wav(4.95))
    put(song, "lyrics.srt", SRT)
    put(song, "video/prova.mp4", mp4())
    put(song, "midi/gx100.mid", midi())
    put(song, "qa/candidate.wav", wav())
    return song


def by_key(song, approvals=None):
    return {piece.key: piece for piece in pieces_for(song, approvals or {})}


def approve_all(song) -> dict[str, str]:
    return {piece.key: piece.fingerprint for piece in pieces_for(song, {})}


# ── which pieces a song has ──────────────────────────────────────────────
@pytest.mark.parametrize("origin, expected", [
    ("extracted", PIECES), ("programmed", PIECES), ("recorded", PIECES),
    ("backing-track", tuple(k for k in PIECES if k != "drums")),
    ("a-cappella", ("video", "rehearsed")),
])
def test_the_origin_decides_which_pieces_apply(make, origin, expected):
    assert tuple(by_key(make(drums_origin=origin))) == expected


def test_an_excluded_song_has_no_pieces(make):
    assert pieces_for(make(excluded=True), {}) == []
    assert progress([]) == (0, 0)


def test_a_piece_never_rests_on_a_later_one():
    for key, upstream in RESTS_ON.items():
        assert all(PIECES.index(up) < PIECES.index(key) for up in upstream)


# ── missing ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("origin", ["extracted", "programmed", "backing-track", "a-cappella"])
def test_a_new_song_has_nothing_whatever_its_status_says(make, origin):
    song = make(drums_origin=origin)
    song.status = dict.fromkeys(song.status or ("render", "lyrics", "video"), "done")
    found = pieces_for(song, {})
    assert {piece.state for piece in found} == {"missing"}
    assert all(piece.outputs == [] and piece.next_action for piece in found)


@pytest.mark.parametrize("template", [
    (REPO / "songs" / "_template" / "lyrics.md").read_text(encoding="utf-8"),
    "# Prova\n\n[bar 1] image: ../../../video/assets/logo.png\n\n"
    "[bar 9]\nPrima riga del testo\nSeconda riga\n",
    "# Prova\n\n[bar 1]\n", "",
])
def test_template_lyrics_are_nothing(make, template):
    song = make()
    put(song, "lyrics.md", template)
    assert by_key(song)["lyrics"].state == "missing"
    assert by_key(song)["lyrics"].outputs == []


def test_what_rambass_new_writes_is_nothing(project, monkeypatch):
    from rambass.cli import main

    monkeypatch.chdir(project.root)
    assert main(["new", "Prova", "--album", "demo", "--create-album"]) == 0
    song = load_song(project.find_song_dir("prova"))
    assert by_key(song)["lyrics"].state == "missing"


# ── each piece ───────────────────────────────────────────────────────────
def test_everything_there_waits_for_ears(full):
    found = pieces_for(full, {})
    assert {p.key: p.state for p in found} == {
        **dict.fromkeys(PIECES, "needs_listen"), "rehearsed": "missing"}
    assert {p.key: p.warnings for p in found if p.warnings} == {}
    assert not any(p.check_again or p.blocked_by for p in found)
    assert progress(found) == (0, 8)


@pytest.mark.parametrize("fields, state", [
    ({}, "missing"), ({"bpm": 118.0}, "in_progress"), ({"key": "Am"}, "in_progress"),
    ({"sections": [Section("intro", 1), Section("verse", 9)]}, "in_progress"),
    ({"bars": 40}, "needs_listen"),
])
def test_facts(make, fields, state):
    assert by_key(make(**fields))["facts"].state == state


@pytest.mark.parametrize("name, state", [
    ("raw", "in_progress"), ("mine", "in_progress"), ("quantized", "needs_listen"),
    ("consolidated", "needs_listen"), ("restored", "needs_listen"),
])
def test_drums(make, name, state):
    song = make()
    put(song, f"midi/drums-{name}.mid", midi())
    piece = by_key(song)["drums"]
    assert piece.state == state
    assert [o["path"] for o in piece.outputs] == [f"midi/drums-{name}.mid"]


def test_the_pedal_file_is_not_a_drum_part(make):
    song = make()
    put(song, "midi/gx100.mid", midi())
    assert by_key(song)["drums"].state == "missing"


def test_drum_outputs_are_what_you_would_listen_to(full):
    put(full, "stems/drums.wav", wav())
    put(full, "stems/parts/kick.wav", wav())
    outputs = by_key(full)["drums"].outputs
    assert outputs[0] == {"path": "qa/candidate.wav", "kind": "audio",
                          "label": "New drums, to listen to"}
    assert {"midi/drums-restored.mid", "stems/drums.wav", "stems/parts/kick.wav"} <= {
        o["path"] for o in outputs}


def test_an_old_recording_of_the_drums_is_told_apart(full):
    old = full.path("qa", "candidate.wav")
    os.utime(old, (1_000_000, 1_000_000))
    assert studio_recording(full) == "old"


def test_the_midi_to_use_is_named_and_the_earlier_steps_come_last(full):
    put(full, "midi/drums-raw.mid", midi())
    outputs = by_key(full)["drums"].outputs
    labels = {o["path"]: o["label"] for o in outputs}
    assert labels["midi/drums-restored.mid"] == "Drum MIDI to use in Reaper"
    assert labels["midi/drums-raw.mid"].startswith("Working file")
    assert outputs[-1]["label"].startswith("Working file")


def test_a_named_base_that_is_not_here_is_missing_and_says_which(make):
    song = make(drums_origin="backing-track", backing_track="Mix_3 BASE.wav")
    piece = by_key(song)["backing"]
    assert piece.state == "missing"
    assert "Mix_3 BASE.wav" in piece.next_action
    put(song, "render/Mix_3 BASE.wav", wav())
    assert by_key(song)["backing"].state == "needs_listen"


def test_a_mix_nobody_chose_is_in_progress_but_the_click_is_not_a_mix(make):
    song = make()
    put(song, "render/sticks.wav", wav())
    put(song, "render/click.wav", wav())
    assert by_key(song)["backing"].state == "missing"
    put(song, "render/rough.mp3", b"ID3")
    assert by_key(song)["backing"].state == "in_progress"


def test_a_base_shorter_than_the_song_is_flagged(full):
    put(full, "render/prova.wav", wav(1.0))
    assert "shorter than the 2 bars" in by_key(full)["backing"].warnings[0]


def test_a_count_in_made_at_another_tempo_is_flagged(full):
    full.bpm = 60.0
    assert "another tempo" in by_key(full)["count_in"].warnings[0]


def test_no_count_in_can_be_a_decision(make):
    assert by_key(make(count_in_bars=0))["count_in"].state == "needs_listen"


def test_a_lyrics_draft_is_in_progress(make):
    song = make()
    put(song, "lyrics.md", "# Prova\n\n[bar 1]\n")
    put(song, "lyrics.draft.srt", SRT)
    piece = by_key(song)["lyrics"]
    assert piece.state == "in_progress"
    assert [o["path"] for o in piece.outputs] == ["lyrics.draft.srt"]


def test_real_bar_lyrics_count_and_half_a_template_does_not(make):
    song = make()
    put(song, "lyrics.md", "[bar 9]\nParole vere\n")
    assert by_key(song)["lyrics"].state == "needs_listen"
    put(song, "lyrics.md", "[bar 9]\nParole vere\nSeconda riga\n")
    assert by_key(song)["lyrics"].state == "in_progress"


def test_a_line_past_the_guessed_length_is_still_a_line(make):
    song = make()                                # bars unset: total_bars guesses
    put(song, "lyrics.md", "[bar 200]\nUltima riga\n")
    assert by_key(song)["lyrics"].state == "needs_listen"


def test_timing_lyrics_is_blocked_only_with_no_audio_at_all(make):
    song = make()
    assert by_key(song)["lyrics"].blocked_by
    vocals = put(song, "stems/vocals.wav", wav())
    assert by_key(song)["lyrics"].blocked_by == []
    vocals.unlink()
    put(song, "lyrics.srt", SRT)                 # timed already: nothing to block
    assert by_key(song)["lyrics"].blocked_by == []


def test_video_needs_the_words_but_an_unaccompanied_song_only_a_card(make):
    song = make()
    put(song, "video/prova-card.png", PNG)
    assert by_key(song)["video"].state == "in_progress"
    song.drums_origin = "a-cappella"
    assert by_key(song)["video"].state == "needs_listen"


def test_pedal_changes_without_a_file_are_in_progress(make):
    song = make(patch_changes=[PatchChange(1, "U01-1")])
    assert by_key(song)["pedal"].state == "in_progress"


# ── approvals ────────────────────────────────────────────────────────────
def test_approving_everything_finishes_the_song(full):
    done = pieces_for(full, approve_all(full))
    assert progress(done) == (8, 8)
    assert {p.next_action for p in done} == {""}


@pytest.mark.parametrize("change, again", [
    (lambda s: setattr(s, "bpm", 101.0), set(PIECES)),
    (lambda s: put(s, "midi/drums-restored.mid", midi(1)),
     {"drums", "backing", "lyrics", "video", "rehearsed"}),
    (lambda s: s.drum_additions.append(Addition(1)),
     {"drums", "backing", "lyrics", "video", "rehearsed"}),
    (lambda s: put(s, "render/prova.wav", wav(4.8, fill=b"\x02")),
     {"backing", "lyrics", "video", "rehearsed"}),
    (lambda s: put(s, "render/sticks.wav", wav(4.95, fill=b"\x02")), {"count_in"}),
    (lambda s: put(s, "lyrics.srt", SRT.replace("vera", "nuova")),
     {"lyrics", "video", "rehearsed"}),
    (lambda s: put(s, "video/prova.mp4", mp4(b"y")), {"video"}),
    (lambda s: put(s, "midi/gx100.mid", midi(1)), {"pedal", "rehearsed"}),
    (lambda s: setattr(s, "notes", "just a comment"), set()),
    (lambda s: s.status.update(render="todo"), set()),
])
def test_a_change_asks_again_for_what_rests_on_it_and_nothing_else(full, change, again):
    approvals = approve_all(full)
    change(full)
    found = by_key(full, approvals)
    assert {key for key, piece in found.items() if piece.check_again} == again
    for key, piece in found.items():
        assert piece.state == ("needs_listen" if key in again else "approved")


def test_a_finished_base_still_notices_the_tempo_moving(make):
    song = make(drums_origin="backing-track", bars=2)
    put(song, "render/prova.wav", wav(4.0))
    approvals = approve_all(song)
    song.bpm = 130.0
    assert by_key(song, approvals)["backing"].check_again


def test_an_approved_file_that_goes_away_is_missing_again(full):
    approvals = approve_all(full)
    full.path("render", "prova.wav").unlink()
    piece = by_key(full, approvals)["backing"]
    assert (piece.state, piece.check_again) == ("missing", False)
    assert "done before" in piece.warnings[-1]


def test_a_draft_cannot_be_approved_into_being_finished(make):
    song = make()
    put(song, "lyrics.draft.srt", SRT)
    assert by_key(song, approve_all(song))["lyrics"].state == "in_progress"


# ── fingerprints ─────────────────────────────────────────────────────────
def test_fingerprints_survive_a_load_and_save_and_another_folder(full, tmp_path):
    import shutil

    full.time_signature = (4, 4)
    full.drum_accents = {"kick": 100}
    full.sections[1].voicing = {"hihat_open": "ride_bell"}
    before = approve_all(full)
    save_song(full)
    assert approve_all(load_song(full.dir)) == before
    text = full.path("song.yaml").read_bytes().replace(b"\r\n", b"\n")
    full.path("song.yaml").write_bytes(text.replace(b"\n", b"\r\n"))
    moved = tmp_path / "elsewhere" / "demo" / "01-prova"
    shutil.copytree(full.dir, moved)             # new mtimes, same content
    for path in moved.rglob("*.wav"):
        os.utime(path, (2_000_000, 2_000_000))
    assert approve_all(load_song(moved)) == before


def test_whole_numbers_and_floats_are_the_same_tempo(full):
    before = approve_all(full)
    full.bpm = 100
    full.sections[1].beat = 1
    assert approve_all(full) == before


def test_a_file_is_hashed_once_per_version(full, monkeypatch):
    read = []
    monkeypatch.setattr(rules, "_HASHES", {})
    real = rules.hashlib.sha256
    pieces_for(full, {})
    monkeypatch.setattr(rules.hashlib, "sha256",
                        lambda *a: (read.append(1) if not a else None) or real(*a))
    pieces_for(full, {})
    assert read == []
    put(full, "render/prova.wav", wav(4.8, fill=b"\x03"))
    pieces_for(full, {})
    assert read == [1]


# ── broken files ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("path, piece", [
    ("render/prova.wav", "backing"), ("render/sticks.wav", "count_in"),
    ("midi/drums-restored.mid", "drums"), ("midi/gx100.mid", "pedal"),
    ("video/prova.mp4", "video"), ("lyrics.srt", "lyrics"),
])
@pytest.mark.parametrize("damage", [
    lambda data: data[: len(data) // 2], lambda data: b"\xff\xfe\x00garbage" * 3,
])
def test_a_damaged_file_is_a_warning_and_never_ready(full, path, piece, damage):
    target = full.path(*path.split("/"))
    if path == "lyrics.srt" and damage(b"abcd") == b"ab":
        target.write_bytes(b"1\n00:00:04,0")      # cut inside the first time
    else:
        target.write_bytes(damage(target.read_bytes()))
    found = by_key(full, approve_all(full))[piece]
    assert found.state == "in_progress"
    assert any(target.name in text for text in found.warnings)


@pytest.mark.parametrize("path", [
    "render/prova.wav", "render/sticks.wav", "midi/drums-restored.mid",
    "midi/gx100.mid", "video/prova.mp4", "lyrics.srt", "provenance.yaml",
])
def test_an_empty_file_is_never_ready_and_never_raises(full, path):
    put(full, path, b"")
    found = by_key(full)
    assert len(found) == 8
    owner = {"render/prova.wav": "backing", "render/sticks.wav": "count_in",
             "midi/drums-restored.mid": "drums", "midi/gx100.mid": "pedal",
             "video/prova.mp4": "video", "lyrics.srt": "lyrics"}.get(path)
    if owner:
        assert found[owner].state != "needs_listen" and found[owner].warnings


def test_a_wav_written_down_a_pipe_is_not_damaged(full):
    data = bytearray(wav(4.8))
    data[40:44] = b"\xff\xff\xff\xff"
    put(full, "render/prova.wav", bytes(data))
    assert by_key(full)["backing"].state == "needs_listen"


@pytest.mark.parametrize("record", ["{ broken", "- a list", "midi/drums-restored.mid: 3"])
def test_a_broken_provenance_record_is_only_a_warning(full, record):
    put(full, "provenance.yaml", record)
    piece = by_key(full)["drums"]
    assert piece.state == "needs_listen"
    assert "may be out of date" in piece.warnings[0]


def test_a_manifest_cannot_point_outside_the_song(make, project):
    (project.root / "secret.wav").write_bytes(wav())
    (project.root / "secret.srt").write_text(SRT, encoding="utf-8")
    song = make(backing_track="../../../../secret.wav", lyrics_file="../../../secret.srt")
    assert song.backing_track_path().is_file() and song.lyrics_path().is_file()
    found = by_key(song)
    assert found["backing"].state == found["lyrics"].state == "missing"
    assert not any(piece.outputs for piece in found.values())


# ── out of date ──────────────────────────────────────────────────────────
def test_a_part_made_before_the_sections_moved_says_so(full):
    part = full.path("midi", "drums-restored.mid")
    provenance.stamp(full, part, step="drums restore")
    assert by_key(full)["drums"].warnings == []
    full.sections[1].bar, full.sections[1].beat = 1, 3.0
    assert "the sections" in by_key(full)["drums"].warnings[0]


def test_new_code_alone_does_not_put_a_warning_on_every_song(full):
    part = full.path("midi", "drums-restored.mid")
    provenance.stamp(full, part, step="drums restore")
    path = full.path("provenance.yaml")
    stamps = yaml.safe_load(path.read_text(encoding="utf-8"))
    stamps["midi/drums-restored.mid"]["code"] = "another version"
    path.write_text(yaml.safe_dump(stamps), encoding="utf-8")
    assert by_key(full)["drums"].warnings == []


# ── what people read, and what it may import ─────────────────────────────
def test_no_sentence_is_a_command(make, full):
    for song in (make(), full):
        for piece in pieces_for(song, {}):
            for text in (piece.summary, piece.next_action, *piece.warnings, *piece.blocked_by):
                assert "rambass " not in text and "--" not in text


def test_the_rules_stay_in_the_core_tier():
    heavy = "librosa scipy demucs pedalboard fastapi sqlalchemy"
    code = ("import sys, rambass.pieces; "
            f"sys.exit(' '.join(m for m in '{heavy}'.split() if m in sys.modules) or None)")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


# ── files that would hold up the page ────────────────────────────────────
def test_a_huge_file_is_not_read_to_draw_a_page(full, monkeypatch):
    """The set page asks about every song; one upload must not cost it hundreds of MB."""
    monkeypatch.setattr(rules, "MAX_READ", 1000)
    for path in ("midi/drums-restored.mid", "lyrics.srt"):
        put(full, path, full.path(*path.split("/")).read_bytes() + b"\0" * 2000)
    read, real = [], Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: read.append(self) or real(self))
    found = by_key(full)
    assert found["drums"].state == found["lyrics"].state == "in_progress"
    assert any("too big" in text for text in found["drums"].warnings)
    assert any("too big" in text for text in found["lyrics"].warnings)
    assert full.path("midi", "drums-restored.mid") not in read


@pytest.mark.parametrize("path, data", [
    ("video/prova.mp4", mp4() + struct.pack(">I4s", 8, b"free") * 200_000),
    ("render/prova.wav", wav(4.8)[:12] + b"junk\0\0\0\0" * 200_000 + wav(4.8)[12:]),
    ("midi/drums-restored.mid", midi() + b"junk\0\0\0\0" * 200_000),
], ids=["mp4", "wav", "midi"])
def test_a_file_of_endless_empty_parts_is_given_up_on(full, path, data):
    put(full, path, data)
    owner = {"video": "video", "render": "backing", "midi": "drums"}[path.partition("/")[0]]
    assert by_key(full)[owner].state == "in_progress"


def test_a_header_is_walked_once_per_version(full, monkeypatch):
    monkeypatch.setattr(rules, "_HASHES", {})
    pieces_for(full, {})
    walked = []
    monkeypatch.setattr(rules.struct, "unpack", lambda *a: walked.append(a))
    pieces_for(full, {})
    assert walked == []


@pytest.mark.parametrize("before, after", [(b"\r\n", b"\n"), (b"\n", b"\r\n")])
def test_other_line_ends_do_not_make_a_video_old(full, before, after):
    """Stamped on Windows, looked at on the server: the push turned CRLF into LF."""
    lyrics, layout = full.path("lyrics.srt"), put(full, "video/prova.ass", b"[Script Info]\n")
    plain = lyrics.read_bytes().replace(b"\r\n", b"\n")
    lyrics.write_bytes(plain.replace(b"\n", before))
    layout.write_bytes(b"[Script Info]" + before)
    provenance.stamp(full, layout, step="video ass", inputs=[lyrics])
    provenance.stamp(full, full.path("video", "prova.mp4"), step="video render",
                     inputs=[layout])
    lyrics.write_bytes(plain.replace(b"\n", after))
    layout.write_bytes(b"[Script Info]" + after)
    assert not any("made before" in text for text in by_key(full)["video"].warnings)
    lyrics.write_bytes(plain.replace(b"prima", b"altra").replace(b"\n", after))
    assert any("the lyrics" in text for text in by_key(full)["video"].warnings)


def test_a_record_that_goes_round_in_circles(full):
    record = {f"midi/{name}.mid": {"inputs": {f"midi/{other}.mid": "x"}} for name, other in
              (("drums-restored", "drums-quantized"), ("drums-quantized", "drums-restored"))}
    put(full, "provenance.yaml", yaml.safe_dump(record))
    drums = by_key(full)["drums"]
    assert drums.state == "needs_listen"
    assert not any("broken" in text for text in drums.warnings)  # it came to an end by itself
    put(full, "provenance.yaml", "[" * 5000)
    assert "may be out of date" in by_key(full)["drums"].warnings[0]


def test_a_part_written_here_says_which_sections_are_still_empty(make):
    song = make(drums_origin="programmed", bars=12, drum_additions=[Addition(5, 1.0, "kick", 96)],
                sections=[Section("intro", 1), Section("verse", 5), Section("out", 9)])
    put(song, "midi/drums-restored.mid", midi())
    consolidated = put(song, "midi/drums-consolidated.mid", midi())
    said = "Nothing is played yet in intro and out."
    assert said not in by_key(song)["drums"].warnings  # somebody's own file: it may be meant so
    provenance.stamp(song, consolidated, step="drums from scratch")
    assert said in by_key(song)["drums"].warnings
