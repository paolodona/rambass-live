"""Make the drum grid's samples from MuldjordKit: a few loudness layers of each drum, mono FLAC.

The samples are not in this repository. The Docker build runs this (see the Dockerfile); on a PC,
``python scripts/build_kit.py`` puts them in ``web/kit/`` (git-ignored). Without them the grid
plays its own synthetic kit.

MuldjordKit by Lars Muldjord, stereo version by the FreePats project, licensed CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/). Changed here: a few velocity layers kept, mixed
to mono, shortened, faded and levelled. https://freepats.zenvoid.org/Percussion/acoustic-drum-kit.html
"""

from __future__ import annotations

import argparse
import array
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

URL = ("https://github.com/freepats/muldjordkit/releases/download/2020-10-18/"
       "MuldjordKit-20201018.h2drumkit")
SHA256 = "0c229b453d27accc22294febf8c505cbaced88b8f754989531aabe95c078b181"
RATE = 44100
#: (velocity the layer is taken for, the highest velocity it plays)
LAYERS = ((0.35, 63), (0.65, 100), (0.95, 127))
CREDIT = "Drum sounds: MuldjordKit by Lars Muldjord and FreePats, CC BY 4.0, adapted."

#: grid drum -> (instrument in the kit, seconds kept, level: the loudest layer's peak)
DRUMS = {
    "kick": ("Kick drum right", 0.7, 1.0),
    "kick_alt": ("Kick drum left", 0.7, 1.0),
    "snare": ("Snare 1", 0.8, 0.95),
    "snare_electric": ("Snare 2", 0.8, 0.95),
    "hihat_closed": ("Hi-hat closed", 0.35, 0.45),
    "hihat_pedal": ("Hi-hat closed", 0.12, 0.3),
    "hihat_open": ("Hi-hat open", 1.4, 0.5),
    "tom_highest": ("Tom 1", 1.2, 0.85),
    "tom_high": ("Tom 1", 1.2, 0.85),
    "tom_high_mid": ("Tom 1", 1.2, 0.85),
    "tom_mid": ("Tom 2", 1.4, 0.85),
    "tom_low_mid": ("Tom 3", 1.4, 0.85),
    "tom_low": ("Tom 4", 1.6, 0.9),
    "crash": ("Crash left", 2.8, 0.65),
    "crash_2": ("Crash right", 2.8, 0.65),
    "crash_choke": ("Crash left", 0.4, 0.65),
    "china": ("China", 2.0, 0.65),
    "china_choke": ("China", 0.35, 0.65),
    "ride": ("Ride right", 2.0, 0.45),
    "ride_2": ("Ride left", 2.0, 0.45),
    "ride_bell": ("Ride bell right", 2.0, 0.55),
}


def ffmpeg() -> str:
    folder = os.environ.get("RAMBASS_FFMPEG")
    found = shutil.which("ffmpeg", path=folder) if folder else shutil.which("ffmpeg")
    if not found:
        sys.exit("ffmpeg is not found: put it on PATH or point RAMBASS_FFMPEG at its folder")
    return found


def pick(layers: list[tuple[str, float]], wanted: float) -> str:
    """The file whose loudness range is nearest to *wanted* (0..1); layers are (file, middle)."""
    return min(layers, key=lambda layer: abs(layer[1] - wanted))[0]


def instruments(xml: Path) -> dict[str, list[tuple[str, float]]]:
    out = {}
    for node in ET.parse(xml).getroot().iter():
        if node.tag.rsplit("}", 1)[-1] != "instrument":
            continue
        fields = {c.tag.rsplit("}", 1)[-1]: c for c in node}
        layers = []
        for inner in node.iter():
            if inner.tag.rsplit("}", 1)[-1] != "layer":
                continue
            values = {c.tag.rsplit("}", 1)[-1]: (c.text or "") for c in inner}
            middle = (float(values["min"]) + float(values["max"])) / 2
            layers.append((values["filename"], middle))
        out[fields["name"].text] = layers
    return out


def shape(source: Path, target: Path, seconds: float, level: float) -> None:
    run = [ffmpeg(), "-v", "error", "-nostdin", "-y"]
    raw = subprocess.run([*run, "-i", str(source), "-t", str(seconds), "-ac", "1", "-ar",
                          str(RATE), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    samples = array.array("f", raw)
    top = max(map(abs, samples), default=0) or 1.0
    fade = min(len(samples), int(RATE * min(0.08, seconds / 3)))
    scale = 0.98 * level / top
    for i in range(len(samples)):
        samples[i] *= scale * min(1.0, (len(samples) - i) / fade)
    subprocess.run([*run, "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-",
                    "-c:a", "flac", "-sample_fmt", "s16", str(target)],
                   input=samples.tobytes(), capture_output=True, check=True)


def build(archive: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(archive) as packed:
            packed.extractall(tmp, filter="data")
        xml = next(Path(tmp).rglob("drumkit.xml"))
        found = instruments(xml)
        manifest: dict[str, list[dict]] = {}
        for drum, (name, seconds, level) in DRUMS.items():
            manifest[drum] = []
            for number, (wanted, upto) in enumerate(LAYERS):
                file = f"{drum}-{number}.flac"
                shape(xml.parent / pick(found[name], wanted), out / file, seconds, level)
                manifest[drum].append({"file": file, "upto": upto})
    (out / "kit.json").write_text(
        json.dumps({"credit": CREDIT, "drums": manifest}, indent=1), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    here = Path(__file__).resolve().parent.parent
    parser.add_argument("--out", type=Path, default=here / "web" / "kit")
    parser.add_argument("--archive", type=Path, help="an already downloaded copy of the kit")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        archive = args.archive
        if archive is None:
            archive = Path(tmp) / "kit.h2drumkit"
            urllib.request.urlretrieve(URL, archive)  # noqa: S310 -- a fixed https address
        with archive.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != SHA256:
            sys.exit(f"the kit is not the one expected (sha256 {digest})")
        build(archive, args.out)
    size = sum(p.stat().st_size for p in args.out.glob("*"))
    print(f"{len(DRUMS)} drums in {args.out}, {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
