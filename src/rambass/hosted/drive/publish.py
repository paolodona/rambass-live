"""The show for the player, kept in `Rambass Live/Show/` (docs/gig-player.md).

One `<setlist>.json` per setlist still to be played: the gig file's `show.json`, which says where
in Drive every file is. Drive for desktop brings it to the computer on stage, and the player takes
what changed from the folder it already has. Count-ins the site makes itself are in no song folder,
so they go up beside the list.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING
from uuid import uuid4

from .client import DriveClient

if TYPE_CHECKING:
    from .engine import DriveSync


def publish(sync: DriveSync, writer: DriveClient, *, check: bool) -> None:
    """Send what differs from what was last sent. *check*: also see that it is all still there."""
    from ..gigfile import describe  # gigfile reads this package's models
    from ..show import setlists, the_show

    for setlist in setlists(sync.store):
        if setlist.historical:
            continue
        stem = setlist.path.stem
        show, _lists = the_show(sync.store, stem)
        entries, sticks = [], []
        try:
            data = describe(sync.store, show, entries, sticks)
        finally:
            for entry in entries:
                entry.file.close()
        if data["drive"] is None:
            return
        for song, wav in sticks:
            name = f"count-{song.dir.parent.name}-{song.dir.name}.wav"
            _send(sync, writer, name, wav, hashlib.sha256(wav).hexdigest(), check)
            data["drive"].append({"song": song.title, "file": "count.wav", "path": f"Show/{name}",
                                  "bytes": len(wav), "sha256": hashlib.sha256(wav).hexdigest()})
        same = json.dumps({**data, "made": ""}, sort_keys=True).encode()
        _send(sync, writer, f"{stem}.json", json.dumps(data, ensure_ascii=False).encode(),
              hashlib.sha256(same).hexdigest(), check)


def _send(sync: DriveSync, writer: DriveClient, name: str, data: bytes, mark: str,
          check: bool) -> None:
    """*data* as `Show/name`, unless what is there already carries *mark*."""
    state = json.loads(sync.get(f"show:{name}") or "{}")
    file_id = state.get("id")
    there = bool(file_id)
    if file_id and (check or state.get("mark") != mark):
        found = writer.get(file_id)
        there = found is not None and not found.get("trashed")
    if there and state.get("mark") == mark:
        return
    create = None
    if not there:
        file_id = writer.new_id()
        create = {"name": name, "parents": [sync._folder(writer, "show", check=True)]}
    # The id is remembered first: an answer that gets lost cannot make a second file.
    sync.put(f"show:{name}", json.dumps({"id": file_id, "mark": ""}))
    folder = sync.settings.data_dir / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"show-{uuid4().hex}.part"
    try:
        part.write_bytes(data)
        writer.upload(part, file_id, create=create)
    finally:
        part.unlink(missing_ok=True)
    sync.put(f"show:{name}", json.dumps({"id": file_id, "mark": mark}))
