"""One-shots of the studio kit, for the drum grid on the site.

The page plays its own samples so that a change is heard at once. These are every drum of the
grid, hit at a few strengths on the kit `rambass review kit` saved, so the grid sounds like the
studio render without waiting for one. `rambass review samples --push` records and sends them.

The plug-in's sounds are licensed to whoever owns it, not to the world: they are never committed
(the repository is public) and the site hands them only to somebody signed in.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .audio import AudioError, ffmpeg_path, require_module
from .drummap import CANONICAL, GENERAL_MIDI
from .midiio import DrumPerformance, Hit, write_drum_midi
from .timeline import Timeline

#: The strengths each drum is recorded at.
VELOCITIES = (30, 55, 80, 105, 127)
RATE = 44100
MANIFEST = "kit.json"
#: A sample's name, and the only names the site takes: the end is of what is in it, so a browser
#: can keep a file for good and never play an old one.
FILE = re.compile(r"[a-z0-9_]+-[0-9]-[0-9a-f]{8}\.flac")
CREDIT = "Drum sounds: the studio kit."
#: The loudest hit of the whole kit. Everything else keeps its distance from it.
PEAK = 0.98
#: Under this, against the sample's own peak, it has died away.
QUIET_DB = -55.0
#: Under this peak a slot is silence: the kit has no such drum.
SILENCE = 1e-3
#: Seconds kept of each, at most; the first match of the start of the name.
KEEP = (("crash_choke", 1.2), ("china_choke", 1.2), ("crash", 3.5), ("china", 3.0),
        ("ride", 3.0), ("splash", 2.5), ("tom", 2.2), ("hihat_open", 2.0), ("hihat", 0.8),
        ("kick", 1.5), ("", 1.2))
#: Seconds left after a hit before the next, so one does not ring into another. Measured on the
#: band's kit: a ride is still -50 dB under itself 8 seconds on, a tom 3.
RING = (("crash_choke", 3.0), ("china_choke", 3.0), ("crash", 10.0), ("china", 10.0),
        ("ride", 10.0), ("splash", 10.0), ("", 5.0))


@dataclass(frozen=True)
class Slot:
    drum: str
    velocity: int
    at: float          # seconds into the one pass


def _of(table, drum: str) -> float:
    return next(value for start, value in table if drum.startswith(start))


def plan(drums: list[str] | None = None) -> list[Slot]:
    out, at = [], 1.0
    for drum in drums or CANONICAL:
        for velocity in VELOCITIES:
            out.append(Slot(drum, velocity, at))
            at += _of(RING, drum)
    return out


def messages(slots: list[Slot]) -> list:
    """What the plug-in is sent: the slots written and read back as any drum part is, so a note
    and a choke are what they are in a song."""
    from .ezrender import midi_messages

    hits = [Hit(time=s.at, instrument=s.drum, velocity=s.velocity) for s in slots]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "kit.mid"
        write_drum_midi(path, DrumPerformance(hits, Timeline(bpm=120.0)), GENERAL_MIDI)
        return midi_messages(path)


def play(plugin, slots: list[Slot], rate: int = RATE):
    """Every slot, in **one** call. EZdrummer 3 asked a second time in the same process played the
    kick or nothing at all (measured 2026-12-31); in one pass every drum sounds."""
    end = slots[-1].at + _of(RING, slots[-1].drum)
    return plugin(messages(slots), duration=end, sample_rate=float(rate))


def shape(audio, slots: list[Slot], rate: int = RATE) -> tuple[dict, dict]:
    """``({file name: mono samples}, manifest)`` out of the one pass.

    One gain for the whole kit, so the plug-in's own balance stands. A layer says the velocity it
    was recorded ``at``, and the page turns it up or down from there.
    """
    np = require_module("numpy", "vst")
    mono = np.asarray(audio, dtype=np.float32).mean(axis=0)
    cuts = {}
    for i, slot in enumerate(slots):
        start = int(round(slot.at * rate))
        end = int(round(slots[i + 1].at * rate)) if i + 1 < len(slots) else len(mono)
        cut = mono[start:min(end, start + int(_of(KEEP, slot.drum) * rate))]
        top = float(np.abs(cut).max()) if cut.size else 0.0
        if top < SILENCE:
            continue
        last = int(np.nonzero(np.abs(cut) > top * 10 ** (QUIET_DB / 20))[0][-1])
        cut = cut[:last + 1 + int(0.02 * rate)].copy()
        fade = min(len(cut) // 3, int(0.08 * rate))
        if fade:
            cut[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        cuts[slot] = cut
    drums = {s.drum for s in cuts}
    if not drums or {"kick", "snare"} & {s.drum for s in slots} - drums:
        raise AudioError("the drum kit program played nothing for the kick or the snare. Is its "
                         "licence still good, and is a kit loaded (`rambass review kit`)?")
    scale = PEAK / max(float(np.abs(c).max()) for c in cuts.values())
    sounds, layers = {}, {}
    for slot, cut in cuts.items():
        loud = cut * scale
        number = VELOCITIES.index(slot.velocity)
        name = f"{slot.drum}-{number}-{hashlib.sha256(loud.tobytes()).hexdigest()[:8]}.flac"
        sounds[name] = loud
        layers.setdefault(slot.drum, []).append({"file": name, "at": slot.velocity})
    for found in layers.values():
        # Each answers up to half way to the next one that exists; the last for all above.
        for layer, after in zip(found, found[1:], strict=False):
            layer["upto"] = (layer["at"] + after["at"]) // 2
        found[-1]["upto"] = 127
    return sounds, {"recorded": True, "credit": CREDIT, "drums": layers}


def flac(samples, rate: int) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "one.flac"
        done = subprocess.run(
            [ffmpeg_path(), "-v", "error", "-nostdin", "-f", "f32le", "-ar", str(rate), "-ac", "1",
             "-i", "-", "-c:a", "flac", "-sample_fmt", "s16", str(target)],
            input=samples.astype("<f4").tobytes(), capture_output=True)
        if done.returncode != 0:
            raise AudioError(f"ffmpeg could not write a sample: {done.stderr.decode()[-300:]}")
        return target.read_bytes()


def write(folder: Path, sounds: dict, manifest: dict, *, rate: int = RATE,
          encode: Callable = flac) -> Path:
    """The files and their list in *folder*, which holds nothing else of an earlier recording."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.flac"):
        if old.name not in sounds:
            old.unlink()
    for name, samples in sounds.items():
        (folder / name).write_bytes(encode(samples, rate))
    (folder / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return folder


def record(folder: Path, *, plugin_path: Path, preset: Path | None) -> dict:
    """Play the whole kit once and keep it in *folder*. Returns the manifest."""
    from .ezrender import load_instrument

    slots = plan()
    plugin = load_instrument(plugin_path, preset=preset)
    sounds, manifest = shape(play(plugin, slots), slots)
    write(folder, sounds, manifest)
    return manifest


def push(client, folder: Path) -> int:
    """Send a recorded kit to the site, the list last: the site takes it only once every file it
    names is there. Returns how many files went."""
    listed = folder / MANIFEST
    if not listed.is_file():
        raise AudioError(f"there is no recorded kit in {folder}: run `rambass review samples`")
    drums = json.loads(listed.read_text(encoding="utf-8"))["drums"]
    names = sorted({layer["file"] for layers in drums.values() for layer in layers})
    for name in names:
        client.put_kit(name, (folder / name).read_bytes())
    client.put_kit(MANIFEST, listed.read_bytes())
    return len(names) + 1
