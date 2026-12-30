"""From `song.yaml` to the drum MIDI, on the server: the `drums_rebuild` job, and the very same
sum in memory for the grid, so what somebody sees and hears is what the job will write.

These are the steps of `rambass drums clean`, `consolidate` and `restore` with their default
settings; `tests/hosted/test_drums_build.py` holds them to the commands' own files, byte for byte.
None of it needs librosa: what has to listen to a recording is the worker's.

Nothing here edits MIDI. A correction is a line in `song.yaml`, and the files follow from it.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from .. import provenance
from ..drummap import DrumMap, load_drum_map
from ..manifest import Song
from ..midiio import (
    DrumPerformance,
    follows_tempo,
    on_timeline,
    read_drum_midi,
    settle,
    write_drum_midi,
)
from ..project import Project
from ..quantize import (
    CYMBALS,
    DEFAULT_SUBDIVISIONS,
    ConsolidateSettings,
    QuantizeSettings,
    consolidate,
    deflam,
    quantize,
    shape_velocities,
    trim_to_bars,
)
from ..restore import (
    apply_edits,
    fill_hat_runs,
    hold_bars,
    revoice_sections,
    voice_backbeats,
)
from .store import UNREADABLE, StoreError

if TYPE_CHECKING:
    from .jobs import JobRun

RAW, QUANTIZED, CONSOLIDATED, RESTORED = (
    f"midi/drums-{variant}.mid" for variant in ("raw", "quantized", "consolidated", "restored"))
STEPS = {QUANTIZED: "drums clean", CONSOLIDATED: "drums consolidate", RESTORED: "drums restore"}
#: What the stamp of `drums-consolidated.mid` says when it is not a vote but where a part that
#: was never in a recording begins: an empty grid, or a MIDI file somebody made and sent.
FROM_SCRATCH, FROM_UPLOAD = "drums from scratch", "drums uploaded"


class DrumsError(StoreError):
    """The part cannot be made; the message is a sentence for a person."""


@dataclass
class Built:
    """The drum part as `song.yaml` describes it now, and the files that are behind it."""

    #: scratch: nothing was ever recorded; upload: somebody's own MIDI file; recording: transcribed
    start: str
    performance: DrumPerformance
    #: The part before anybody's corrections and before the sections' declared patterns.
    base: DrumPerformance
    #: The part before sections were evened out, when they were. Fills are in here.
    before_vote: DrumPerformance | None
    drum_map: DrumMap
    #: Files whose content would change, in the order they are made.
    files: dict[str, bytes] = field(default_factory=dict)
    steps: dict[str, str] = field(default_factory=dict)
    #: Why writing the finished part would throw somebody's work away, or "".
    by_hand: str = ""
    #: Sections that were evened out before and cannot be any more.
    not_evened: bool = False
    #: What the corrections were put on.
    first: str = CONSOLIDATED
    report: dict = field(default_factory=dict)


# ── the sum ──────────────────────────────────────────────────────────────
def build(song: Song, project: Project, *, even_out: bool = False) -> Built | None:
    """None when there is no part yet and the song waits for one out of a recording.

    Sections are voted on again when they were before. The first time is somebody's decision
    (`even_out`): it takes out every fill, and a song with half its sections marked would become
    one bar, repeated."""
    drum_map = load_drum_map(song.drum_map, project)
    stamps = read_stamps(song)
    on_disk = {path for path in (RAW, QUANTIZED, CONSOLIDATED, RESTORED)
               if song.path(path).is_file()}
    made: dict[str, DrumPerformance] = {}
    steps = dict(STEPS)
    before_vote, not_evened = None, False

    def read(path: str) -> DrumPerformance:
        performance = (_through_a_file(made[path], drum_map) if path in made
                       else _read(song.path(path), drum_map))
        performance.timeline = song.timeline()
        return performance

    transcribed = bool({RAW, QUANTIZED} & on_disk)
    if transcribed or song.drums_origin == "extracted":
        start = "recording"
        if RAW in on_disk and (QUANTIZED not in on_disk or _outdated(song, QUANTIZED, stamps)):
            made[QUANTIZED] = _clean(song, on_timeline(_read(song.path(RAW), drum_map),
                                                       song.timeline()))
        if QUANTIZED in made or QUANTIZED in on_disk:
            if _step_of(stamps, CONSOLIDATED) == FROM_SCRATCH:
                on_disk.discard(CONSOLIDATED)  # the empty grid from before there was a take
            if CONSOLIDATED in on_disk and not can_even_out(song) and _outdated(
                    song, CONSOLIDATED, stamps, moved=QUANTIZED in made):
                # Voting again over one section would make the song one bar, repeated. So the part
                # is what was played, and it is voted on again once there are sections.
                on_disk.discard(CONSOLIDATED)
                not_evened = True
            if CONSOLIDATED in on_disk or (even_out and can_even_out(song)):
                before_vote = read(QUANTIZED)
                if CONSOLIDATED not in on_disk or _outdated(song, CONSOLIDATED, stamps,
                                                            moved=QUANTIZED in made):
                    made[CONSOLIDATED] = _consolidate(song, before_vote)
        voted = CONSOLIDATED in made or CONSOLIDATED in on_disk
        first = CONSOLIDATED if voted else QUANTIZED
        if first not in made and first not in on_disk:
            if RESTORED not in on_disk:
                return None
            first = RESTORED  # all that is left; nothing says what it was made from
        base = read(first)
        if QUANTIZED in on_disk and QUANTIZED not in made and first != RESTORED:
            base = settle(base, _read(song.path(QUANTIZED), drum_map),
                          (song.drum_subdivision, song.drum_cymbal_subdivision))
    else:
        first = CONSOLIDATED
        mine = _step_of(stamps, RESTORED) == STEPS[RESTORED] and not _by_hand(song, RESTORED,
                                                                            stamps)
        if RESTORED in on_disk and not (mine and CONSOLIDATED in on_disk):
            # Somebody's own file. It stays as it came, under the name corrections start from.
            start, steps[CONSOLIDATED] = "upload", FROM_UPLOAD
            made[CONSOLIDATED] = _retimed(song, _read(song.path(RESTORED), drum_map))
        elif CONSOLIDATED in on_disk:
            start = ("scratch" if _step_of(stamps, CONSOLIDATED) == FROM_SCRATCH else "upload")
            made[CONSOLIDATED] = _retimed(song, _read(song.path(CONSOLIDATED), drum_map))
            steps[CONSOLIDATED] = _step_of(stamps, CONSOLIDATED) or FROM_UPLOAD
        else:
            start, steps[CONSOLIDATED] = "scratch", FROM_SCRATCH
            made[CONSOLIDATED] = DrumPerformance([], song.timeline())
        base = read(first)

    performance, report = _restore(song, base)
    made[RESTORED] = performance
    drum_map = _with_unknown_notes(drum_map, performance, base)
    built = Built(start=start, performance=performance, base=base, before_vote=before_vote,
                  drum_map=drum_map, report=report, steps=steps, not_evened=not_evened,
                  first=first)
    for path, part in made.items():
        data = midi_bytes(part, drum_map)
        if not song.path(path).is_file() or song.path(path).read_bytes() != data:
            built.files[path] = data
    if (start == "recording" and RESTORED in built.files and RESTORED in on_disk
            and first != RESTORED):
        built.by_hand = _by_hand(song, RESTORED, stamps)
    return built


def can_even_out(song: Song) -> bool:
    """Voting needs marked sections. One section over the whole song is only what a new song
    starts with, and a vote in it would turn the song into one bar, repeated."""
    return len(song.sections) > 1


def _through_a_file(performance: DrumPerformance, drum_map: DrumMap) -> DrumPerformance:
    """What the next command would read: ticks round, and hits at one tick get MIDI's order."""
    drum_map = _with_unknown_notes(drum_map, performance)
    with tempfile.TemporaryDirectory(prefix="drums-") as folder:
        return read_drum_midi(write_drum_midi(Path(folder) / "part.mid", performance, drum_map),
                              drum_map)


def _read(path: Path, drum_map: DrumMap) -> DrumPerformance:
    try:
        return read_drum_midi(path, drum_map)
    except Exception as exc:  # noqa: BLE001 -- mido raises whatever it trips over
        raise DrumsError(f"{path.name} is not a MIDI file the site can read."
                         ) from exc


def _retimed(song: Song, performance: DrumPerformance) -> DrumPerformance:
    """The same bars and beats at the song's tempo. A file somebody made holds a part, not a
    measurement in seconds, so it follows when the tempo is corrected."""
    was, now = performance.timeline, song.timeline()
    hits = [hit.moved_to(now.quarters_to_seconds(was.seconds_to_quarters(hit.time)))
            for hit in performance.hits]
    return DrumPerformance(hits, now, performance.name)


def _end_bar(song: Song) -> int:
    return (song.bars or song.total_bars()) + 1


def _clean(song: Song, performance: DrumPerformance) -> DrumPerformance:
    """`rambass drums clean` with nothing but its defaults and what `song.yaml` says."""
    if song.bars:
        performance = trim_to_bars(performance, 1, song.bars)
    performance, _removed = deflam(performance, 25.0)
    if any(section.backbeat for section in song.sections):
        performance, _report = voice_backbeats(
            performance, song.sections, end_bar=_end_bar(song),
            velocity=song.drum_backbeat_velocity or None)
    performance, _report = quantize(performance, QuantizeSettings(
        subdivision=song.drum_subdivision, strength=1.0, swing=0.0, tolerance_steps=0.35,
        per_instrument={name: (song.drum_cymbal_subdivision if name in CYMBALS
                               else song.drum_subdivision) for name in DEFAULT_SUBDIVISIONS},
        force=True))
    if song.drum_accents or song.drum_downbeat_boost:
        performance = shape_velocities(performance, accents=dict(song.drum_accents),
                                       downbeat_boost=song.drum_downbeat_boost)
    return performance


def _consolidate(song: Song, performance: DrumPerformance) -> DrumPerformance:
    settings = ConsolidateSettings(subdivision=song.drum_subdivision, threshold=0.55, unit_bars=0,
                                   stop_beats=1.25, phantom_snare_velocity=50)
    return consolidate(performance, song.consolidation_spans(), settings=settings,
                       keep=song.drum_keep)[0]


def _restore(song: Song, performance: DrumPerformance) -> tuple[DrumPerformance, dict]:
    """Fill, then re-voice what was filled, then the held bars, then the corrections, which have
    the last word."""
    end = _end_bar(song)
    if any(section.hats for section in song.sections):
        performance, _report = fill_hat_runs(performance, song.sections, end_bar=end,
                                             subdivision=song.drum_subdivision)
    if any(section.voicing for section in song.sections):
        performance, _report = revoice_sections(performance, song.sections, end_bar=end)
    performance = hold_bars(performance, song.drum_held)
    return apply_edits(performance, additions=song.drum_additions, removals=song.drum_removals)


def _with_unknown_notes(drum_map: DrumMap, *parts: DrumPerformance) -> DrumMap:
    """A note the map has no name for reads as `note22`. It goes back out as it came in."""
    extra = {hit.instrument: int(hit.instrument[4:]) for part in parts for hit in part.hits
             if hit.instrument.startswith("note") and hit.instrument[4:].isdigit()}
    return replace(drum_map, notes={**drum_map.notes, **extra}) if extra else drum_map


def midi_bytes(performance: DrumPerformance, drum_map: DrumMap) -> bytes:
    with tempfile.TemporaryDirectory(prefix="drums-") as folder:
        return write_drum_midi(Path(folder) / "part.mid", performance, drum_map).read_bytes()


# ── what is behind ───────────────────────────────────────────────────────
def read_stamps(song: Song) -> dict:
    try:
        stamps = provenance.read_stamps(song)
    except (OSError, *UNREADABLE):
        return {}
    return {key: value for key, value in stamps.items() if isinstance(value, dict)} \
        if isinstance(stamps, dict) else {}


def _step_of(stamps: dict, path: str) -> str:
    return str(stamps.get(path, {}).get("step", ""))


def _by_hand(song: Song, path: str, stamps: dict) -> str:
    """Why nobody but a person may replace this file, or ""."""
    name = path.rpartition("/")[2]
    stamp = stamps.get(path)
    if not stamp:
        return f"Nothing says how {name} was made, so it may have been changed by hand."
    if stamp.get("self") and stamp["self"] != provenance.fingerprint(song.path(path)):
        return f"{name} was changed by hand after it was made."
    return ""


def _outdated(song: Song, path: str, stamps: dict, *, moved: bool = False) -> bool:
    """Was this file made from another `song.yaml`, or from another version of what it rests on?

    `rambass stale`'s questions but one: new code alone is no reason here, or every deploy would
    change parts nobody touched. A file that was changed by hand is used as it is."""
    if _by_hand(song, path, stamps):
        return False
    step = provenance.step_for(path)
    was = stamps[path]
    if moved or step is None:
        return moved
    fields = was.get("manifest")
    if isinstance(fields, dict) and provenance.fields_moved(
            fields, provenance.manifest_hashes(song, step.fields)):
        return True
    inputs = was.get("inputs")
    return isinstance(inputs, dict) and any(
        song.path(name).is_file() and provenance.fingerprint(song.path(name)) != before
        for name, before in inputs.items())


def take_behind(song: Song) -> bool:
    """Was the first take written out at another tempo? Its hits are seconds in the recording, so
    they stay where the band played them while the bars move under them."""
    was = read_stamps(song).get(RAW, {}).get("manifest")
    if not (song.path(RAW).is_file() and isinstance(was, dict) and "tempo" in was
            and was["tempo"] != provenance.manifest_hashes(song, ("tempo",))["tempo"]):
        return False
    try:  # a tempo rounded a hair is followed; there is nothing to write out again
        raw = _read(song.path(RAW), load_drum_map(song.drum_map, None))
    except (DrumsError, OSError):
        return True
    return not follows_tempo(raw, song.timeline())


# ── the job ──────────────────────────────────────────────────────────────
def rebuild(run: JobRun) -> str:
    """Write the drum part `song.yaml` describes. Returns a sentence about what was done.

    `{"replace": true}` lets it replace a part that was changed by hand, which stays in the
    song's history; `{"even_out": true}` votes on the sections for the first time."""
    song = run.work(RAW, QUANTIZED, CONSOLIDATED, RESTORED)
    if song.drums_origin in ("a-cappella", "backing-track"):
        raise DrumsError("This song has no drum part of its own.")
    built = build(song, Project(song.dir.parents[2]), even_out=bool(run.params.get("even_out")))
    if built is None:
        raise DrumsError("There is no drum part yet. It has to come out of the recording first.")
    if built.by_hand and not run.params.get("replace"):
        raise DrumsError(f"{built.by_hand} It was left as it is.")
    if not built.files:
        return f"The drum part was up to date already: {_hits(built)}."
    for path, data in built.files.items():
        song.path(path).parent.mkdir(parents=True, exist_ok=True)
        song.path(path).write_bytes(data)
        provenance.stamp(song, song.path(path), step=built.steps[path],
                         inputs=_made_from(song, path, built.first))
    run.save(song, *built.files)
    return f"The new drum part is ready: {_hits(built)}."


def _made_from(song: Song, path: str, first: str) -> list[Path]:
    before = {QUANTIZED: (RAW,), CONSOLIDATED: (QUANTIZED,),
              RESTORED: (QUANTIZED if first == QUANTIZED else CONSOLIDATED,)}[path]
    return [song.path(name) for name in before if song.path(name).is_file()]


def _hits(built: Built) -> str:
    count = len(built.performance.hits)
    return f"{count} hit{'' if count == 1 else 's'}"


__all__ = ["Built", "DrumsError", "build", "can_even_out", "rebuild", "take_behind"]
