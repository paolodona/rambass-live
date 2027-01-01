"""The `pedal_midi` job: `midi/gx100.mid` from the pedal changes in `song.yaml`.

What each sound's program number is comes from `config/gx100.yaml` and nowhere else.
"""

from __future__ import annotations

import dataclasses
import tempfile
from pathlib import Path

from ..gx100 import NeedsBankSelect, load_program_map, write_patch_midi
from ..manifest import MANIFEST_NAME
from ..project import ProjectError
from ..provenance import PROVENANCE_NAME, stamp
from .store import Invalid, Store

MIDI = "midi/gx100.mid"


def make_pedal_midi(store: Store, ref: str, *, author: str) -> str:
    """Write the file and the record of what it was made from; returns what to tell the person.
    Raises a `StoreError` whose text is a sentence when it cannot."""
    seen = {name: store.version(ref, name) for name in (MANIFEST_NAME, MIDI, PROVENANCE_NAME)}
    song = store.song(*ref.split("/"))
    if not song.patch_changes:
        raise Invalid("There are no pedal changes to send. List them first.")
    try:
        found = load_program_map(store.project)
    except (ProjectError, ValueError, KeyError, TypeError) as exc:
        raise Invalid("The list of the band's pedal sounds cannot be read. Tell Paolo.") from exc
    for change in song.patch_changes:
        try:
            found.slot_for(change.memory)
        except NeedsBankSelect as exc:
            raise Invalid(f"The site cannot select {change.memory}. Use a sound from U01-1 to "
                          "U32-4.") from exc
        except ProjectError as exc:
            raise Invalid(f"{change.memory} is not in the pedal's program map, so the site cannot "
                          "send it.") from exc
    with tempfile.TemporaryDirectory() as folder:
        # Made beside the song, not in it: the store is the only one that writes there.
        copy = dataclasses.replace(song, directory=Path(folder))
        if seen[PROVENANCE_NAME]:
            data = store.path(ref, PROVENANCE_NAME).read_bytes()
            (copy.dir / PROVENANCE_NAME).write_bytes(data)
        made, events = write_patch_midi(copy.path(MIDI), copy, found)
        stamp(copy, made, step="gx100 midi")
        record = (copy.dir / PROVENANCE_NAME).read_bytes().replace(b"\r\n", b"\n")
        with store.lock(ref):
            if any(store.version(ref, name) != version for name, version in seen.items()):
                raise Invalid("The song changed while the pedal file was being made. Make it "
                              "again.")
            store.write(ref, MIDI, made.read_bytes(), author=author, base_version=seen[MIDI],
                        source="job", note="Pedal changes")
            store.write(ref, PROVENANCE_NAME, record, author=author,
                        base_version=seen[PROVENANCE_NAME], source="job", note="Pedal changes")
    many = len(events)
    return f"The pedal file is ready, with {many} change{'' if many == 1 else 's'}."
