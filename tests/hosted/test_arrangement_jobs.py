"""`hosted/pedal_jobs.py`: the pedal changes as the MIDI file the show sends."""

from __future__ import annotations

import mido
import pytest
import yaml
from hosted_helpers import MANLIO

from rambass.hosted.pedal_jobs import make_pedal_midi
from rambass.hosted.store import StoreError
from rambass.manifest import PatchChange
from rambass.pieces import pieces_for

MIDI = "midi/gx100.mid"


@pytest.fixture
def store(client):
    return client.app.state.store


def list_changes(store, *changes, **fields):
    def edit(song):
        song.patch_changes = [PatchChange(*c) for c in changes]
        for name, value in fields.items():
            setattr(song, name, value)
    store.edit_song(MANLIO, edit, author="A", base_version=store.version(MANLIO, "song.yaml"))


def pedal(store):
    return next(p for p in pieces_for(store.song(*MANLIO.split("/"))) if p.key == "pedal")


def test_the_file_holds_the_changes_and_the_piece_is_ready_to_try(store):
    list_changes(store, (1, "U01-1", "Clean"), (6, "U32-4"))
    said = make_pedal_midi(store, MANLIO, author="A")
    assert said == "The pedal file is ready, with 2 changes."
    sent = [m for m in mido.MidiFile(store.path(MANLIO, MIDI)).tracks[0]
            if m.type == "program_change"]
    assert [m.program for m in sent] == [0, 127]
    piece = pedal(store)
    assert (piece.state, piece.warnings) == ("needs_listen", [])
    row = store.history(MANLIO, MIDI)[0]
    assert (row.source, row.author) == ("job", "A")


def test_a_later_change_says_the_file_is_behind_and_making_it_again_settles_it(store):
    list_changes(store, (1, "U01-1"))
    make_pedal_midi(store, MANLIO, author="A")
    list_changes(store, (1, "U01-2"))
    assert "the pedal changes" in pedal(store).warnings[0]
    make_pedal_midi(store, MANLIO, author="A")
    assert pedal(store).warnings == []


def test_what_other_files_were_made_from_is_kept(store):
    store.write(MANLIO, "provenance.yaml", b"render/sticks.wav: {step: sticks}\n", author="A",
                base_version=None)
    list_changes(store, (1, "U01-1"))
    make_pedal_midi(store, MANLIO, author="A")
    stamps = yaml.safe_load(store.path(MANLIO, "provenance.yaml").read_text(encoding="utf-8"))
    assert set(stamps) == {"render/sticks.wav", MIDI}


def test_nothing_to_send_and_a_sound_the_map_does_not_have(store):
    with pytest.raises(StoreError, match="no pedal changes"):
        make_pedal_midi(store, MANLIO, author="A")
    config = store.project.config_dir
    config.mkdir(exist_ok=True)
    (config / "gx100.yaml").write_text("sequential_default: false\n", encoding="utf-8")
    list_changes(store, (1, "U01-1"))
    with pytest.raises(StoreError, match="U01-1 is not in the pedal's program map"):
        make_pedal_midi(store, MANLIO, author="A")
    assert store.version(MANLIO, MIDI) is None


def test_a_sound_past_u32_4_gets_no_file_and_says_why(store):
    list_changes(store, (1, "U33-1"))
    with pytest.raises(StoreError, match="cannot select U33-1. Use a sound from U01-1 to U32-4"):
        make_pedal_midi(store, MANLIO, author="A")
    assert store.version(MANLIO, MIDI) is None


def test_a_song_changed_meanwhile_gets_no_old_file(store, monkeypatch):
    from rambass.hosted import pedal_jobs
    list_changes(store, (1, "U01-1"))
    real = pedal_jobs.write_patch_midi

    def slow(*args, **kwargs):
        out = real(*args, **kwargs)
        list_changes(store, (1, "U01-2"))
        return out

    monkeypatch.setattr(pedal_jobs, "write_patch_midi", slow)
    with pytest.raises(StoreError, match="changed while"):
        make_pedal_midi(store, MANLIO, author="A")
    assert store.version(MANLIO, MIDI) is None
