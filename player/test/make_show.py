"""A small show for the tests, written by the same code the site sends its gig file with."""
import hashlib
import io
import json
import math
import pathlib
import struct
import sys
import wave

sys.path.insert(0, sys.argv[2])
from rambass.hosted.zipstream import Entry, ZipStream  # noqa: E402

RATE = 48000


def wav(seconds, hz, level=0.4):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<hh", *[int(32767 * level * math.sin(
            2 * math.pi * hz * n / RATE))] * 2) for n in range(int(seconds * RATE))))
    return out.getvalue()


entries, songs, drive = [], [], []
# The folder Google Drive would sync: right, but for one file that is only half here.
synced = pathlib.Path(sys.argv[1]).parent / "Rambass Live"


def song(number, title, seconds, **more):
    files = {}
    for role, data in (("count", wav(2, 1000, .2)), ("backing", wav(seconds, 200 + 50 * number))):
        if not seconds:
            continue
        name = f"media/{number:02d}-x/{role}.wav"
        entries.append(Entry.of(name, data))
        files[role] = {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                       "at": 0 if role == "count" else 2.0}
        place = f"Songs/Test/{number:02d} {title}/Audio/{role}.wav"
        drive.append({"song": title, "file": f"render/{role}.wav", "path": place,
                      "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        (synced / place).parent.mkdir(parents=True, exist_ok=True)
        (synced / place).write_bytes(data[:1000] if (number, role) == (2, "backing") else data)
    lines = [{"start": 2 + i, "end": 2.9 + i, "text": f"Riga {i + 1} di {title}"}
             for i in range(int(seconds))]
    songs.append({"ref": f"a/{number:02d}-x", "number": number, "title": title,
                  "bpm": 120, "key": "",
                  "silent": not seconds, "run_on": False,
                  "count_in": 2.0 if seconds else 0,
                  "clicks": [[i / 2, 1, i + 1] for i in range(4)] if seconds else [],
                  "bar_seconds": 2,
                  "beats": [[2 + i / 2, 1 + i // 4, 1 + i % 4]
                            for i in range(int(seconds * 2))],
                  "sections": [{"name": "intro", "bar": 1, "at": 2},
                               {"name": "verse", "bar": 3, "at": 6}],
                  "wall": lines, "prompter": lines, "words": "" if seconds else "La la la\nla",
                  "pedal": [{"at": 0, "bank": 0, "program": number,
                             "memory": "U01-1", "name": "Clean"},
                            {"at": 4, "bank": 0, "program": number + 10,
                             "memory": "U03-1", "name": "Lead"}],
                  "channel": 1, "files": files, "problems": [], **more})


song(1, "Uno", 8)
song(2, "Due", 5, run_on=True)
song(3, "Tre", 5)
song(4, "Cantata", 0)
show = {"format": 1, "id": "0123456789abcdef", "name": "The test show", "venue": "", "date": "",
        "made": "2026-12-27T00:00:00+00:00", "songs": songs, "drive": drive, "problems": []}
with open(sys.argv[1], "wb") as out:
    for block in ZipStream([Entry.of("show.json", json.dumps(show).encode()), *entries]):
        out.write(block)
