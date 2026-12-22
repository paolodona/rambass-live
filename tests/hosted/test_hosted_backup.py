"""The nightly backup holds what cannot be made again."""

from __future__ import annotations

import io
import sqlite3
import tarfile

from hosted_helpers import MANLIO, SUPERMAN

from rambass.hosted.backup import write_backup


def test_the_database_and_the_small_files_are_in_it(client, data_dir, tmp_path):
    store = client.app.state.store
    store.write(MANLIO, "midi/a.mid", b"midi", author="A", base_version=None)
    (data_dir / "secrets").mkdir()
    (data_dir / "secrets" / "key.json").write_text("secret", encoding="utf-8")
    out = io.BytesIO()
    assert write_backup(data_dir, out) == 6  # four songs, a setlist, a MIDI file
    with tarfile.open(fileobj=io.BytesIO(out.getvalue())) as tar:
        names = tar.getnames()
        (tmp_path / "live.db").write_bytes(tar.extractfile("live.db").read())
    assert f"project/songs/{MANLIO}/midi/a.mid" in names and "project/setlists/gig.yaml" in names
    assert f"project/songs/{SUPERMAN}/render/superman.wav" not in names
    assert not [n for n in names if "secret" in n]
    db = sqlite3.connect(tmp_path / "live.db")
    assert db.execute("SELECT path FROM file_versions").fetchall() == [("midi/a.mid",)]
    db.close()
