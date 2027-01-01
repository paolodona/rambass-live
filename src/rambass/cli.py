"""``rambass`` — the command line for building the show.

Run ``rambass`` with no arguments for the command list, or ``rambass <cmd> -h``
for one command. ``rambass doctor`` first, if something is not working.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .drummap import load_drum_map
from .manifest import (
    DRUM_ORIGINS,
    STAGES,
    STATUS_VALUES,
    PatchChange,
    Section,
    Song,
    load_song,
    save_song,
)
from .project import Project, ProjectError, parse_position, slugify

#: Mirrors :data:`rambass.align.DEFAULT_LAM`, and is duplicated rather than
#: imported because `align` pulls in numpy and the parser is built on every run
#: -- the layering in CLAUDE.md keeps the core tier importable on a laptop at a
#: venue. `--help` wants the actual number, so the two are pinned together by
#: `test_the_cli_default_lambda_matches_the_module`.
_DEFAULT_LAM = 1.0

EPILOGUE = """\
typical order of work for one song:
  rambass new "Titolo" --album tutti-in-fila --track 4
  rambass analyze <song> --write        # find the tempo, write it to song.yaml
  rambass stems <song>                  # extracted songs only
  rambass drums transcribe <song>       # or: rambass drums import <song> take.mid
  rambass drums clean <song>            # de-flam, quantise, shape velocities
  rambass click <song>
  rambass gx100 midi <song>
  rambass reaper build <song>           # then run the ReaScript in Reaper
  rambass video ass <song>

or drive the whole thing from the console:
  rambass console                       # same as: rambass review serve
"""


# ── small helpers ────────────────────────────────────────────────────────
def _project() -> Project:
    return Project.discover()


def _songs(project: Project, refs: list[str], album: str | None, every: bool) -> list[Song]:
    if every or (not refs and album):
        return [load_song(d) for d in project.song_dirs(album)]
    if not refs:
        raise ProjectError("name a song, or pass --all")
    return [load_song(project.find_song_dir(ref)) for ref in refs]


def _mark(song: Song, stage: str, state: str = "done") -> None:
    if stage in STAGES:
        song.status[stage] = state
        save_song(song)


def use_utf8() -> None:
    """Make stdout and stderr able to carry the characters the CLI prints.

    Measured on Paolo's machine before this existed::

        $ rambass sections manlio
        rambass: 'charmap' codec can't encode characters in position 0-1:
                 character maps to <undefined>

    Every report here opens with ``──``, the tables use ``→`` and the prose uses
    en dashes. On Windows a console that has not been switched to UTF-8 hands
    Python a ``cp1252`` stdout, so the *first* line of output raises
    ``UnicodeEncodeError`` and the command produces nothing at all — with an
    error message that points at a codec rather than at a codepage.

    Setting ``PYTHONIOENCODING=utf-8`` in a shell profile fixes it for one person
    on one machine. This fixes it everywhere, which matters because
    docs/setup.md promises these commands run on a venue laptop and a venue is
    the last place anybody will debug a codepage.

    Everything here is best-effort on purpose. ``sys.stdout`` can be ``None``
    (pythonw, a frozen build), or something without ``reconfigure`` (a pipe
    wrapper, a test double), and none of that may take the CLI down before it has
    printed a word.
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None or getattr(stream, "encoding", "").lower() in (
                "utf-8", "utf8"):
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError, AttributeError):
            pass


def _say(message: str = "") -> None:
    print(message)


def _mmss(seconds: float) -> str:
    minutes, secs = divmod(int(round(seconds)), 60)
    return f"{minutes}:{secs:02d}"


# ── commands: inventory ──────────────────────────────────────────────────
def cmd_doctor(args: argparse.Namespace) -> int:
    from .doctor import report

    text, ok = report()
    _say(text)
    return 0 if ok else 1


def cmd_list(args: argparse.Namespace) -> int:
    project = _project()
    songs = [load_song(d) for d in project.song_dirs(args.album)]
    if not songs:
        _say("no songs yet. `rambass new \"Titolo\" --album <album>`")
        return 0
    width = max(len(s.title) for s in songs)
    for song in songs:
        if song.excluded and not args.all_songs:
            continue
        done, total = song.progress()
        tail = "CUT" if song.excluded else f"{done}/{total}"
        _say(
            f"{song.album:<22} {song.title.ljust(width)}  "
            f"{song.bpm:>6.1f} BPM  {song.time_signature[0]}/{song.time_signature[1]}  "
            f"{song.drums_origin:<14} {tail}"
        )
    cut = [s for s in songs if s.excluded]
    if cut and not args.all_songs:
        _say(f"\n{len(cut)} song(s) cut from the set — `rambass list --all-songs` "
             "to see them")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    from .reaper import describe

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        _say(describe(song.timeline(), song))
        _say()
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    from .status import board, next_actions

    project = _project()
    songs = [load_song(d) for d in project.song_dirs(args.album)]
    _say(board(songs, markdown=args.markdown))
    if not args.markdown:
        upcoming = next_actions(songs)
        if upcoming:
            _say()
            _say(upcoming)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    project = _project()
    problems = warnings = 0
    for song_dir in project.song_dirs(args.album):
        try:
            song = load_song(song_dir)
        except ProjectError as exc:
            _say(f"BROKEN {song_dir}: {exc}")
            problems += 1
            continue
        if song.excluded:
            continue
        found = song.problems()
        if (not args.no_audio_check
                and song.drums_origin not in ("programmed", "a-cappella")
                and song.source_path() is None):
            hint = f" — download it from {song.source_url}" if song.source_url else ""
            found.append(f"no audio in source/{hint}")
        # Advisories are said but never fail the check: they are never a reason not to load.
        advised = song.advisories()
        if found or advised:
            _say(f"{song.album}/{song.slug}")
            for problem in found:
                _say(f"  - {problem}")
            for advice in advised:
                _say(f"  ! warning: {advice}")
            problems += len(found)
            warnings += len(advised)
    if warnings:
        _say(f"\n{warnings} warning(s)")
    if problems:
        _say(f"\n{problems} problem(s) found")
        return 1
    _say("all manifests look consistent")
    return 0


def cmd_new(args: argparse.Namespace) -> int:
    project = _project()
    slug = args.slug or slugify(args.title)
    album = args.album
    album_dir = project.songs_dir / album
    if not album_dir.is_dir():
        if not args.create_album:
            raise ProjectError(
                f"no album {album!r}. Existing: {', '.join(project.albums()) or 'none'}. "
                "Pass --create-album to make it."
            )
        album_dir.mkdir(parents=True)

    track = args.track
    if not track:
        existing = [d.name for d in album_dir.iterdir() if d.is_dir()]
        numbers = [int(n[:2]) for n in existing if n[:2].isdigit()]
        track = max(numbers, default=0) + 1

    directory = album_dir / f"{track:02d}-{slug}"
    if directory.exists() and not args.force:
        raise ProjectError(f"{directory} already exists (pass --force to overwrite song.yaml)")

    song = Song(
        slug=slug,
        title=args.title,
        album=album,
        track=track,
        directory=directory,
        bpm=args.bpm,
        time_signature=tuple(int(x) for x in args.time_signature.split("/")),  # type: ignore[arg-type]
        count_in_bars=args.count_in,
        drums_origin=args.drums,
        bars=args.bars,
        sections=[Section("intro", 1)],
    )
    song.status = song.default_status()
    path = save_song(song, directory)

    lyrics = directory / song.lyrics_file
    if not lyrics.exists():
        lyrics.write_text(
            f"# {song.title}\n\n"
            "[bar 1] image: ../../../video/assets/logo.png\n\n"
            "[bar 9]\nPrima riga del testo\nSeconda riga\n",
            encoding="utf-8",
        )
    _say(f"created {path}")
    _say(f"  put the original mix in {directory / 'source'}/")
    return 0


# ── commands: audio analysis ─────────────────────────────────────────────
def _tempo_is_settled(song: Song, detected: float, force: bool) -> bool:
    """Whether writing *detected* would overwrite a tempo already decided.

    ``status.analyze == "done"`` is the record that the tempo is settled — there
    is no artifact to hash, because the value lands in ``song.yaml`` itself, so
    `provenance` cannot speak for it. A detection that agrees is not a change
    and is allowed through, so a re-run on a finished song is still a no-op
    rather than a nag.
    """
    if force or song.status.get("analyze") != "done":
        return False
    return detected != song.bpm


def cmd_analyze(args: argparse.Namespace) -> int:
    from .analyze import analyze_tempo

    project = _project()
    refused = False
    for song in _songs(project, args.song, args.album, args.all):
        source = Path(args.file) if args.file else song.source_path()
        if not source:
            _say(f"{song.slug}: nothing in source/ to analyse")
            continue
        _say(f"── {song.title}  ({source.name})")
        analysis = analyze_tempo(source, round_to=args.round_to)
        _say(analysis.summary())
        if args.write and _tempo_is_settled(song, analysis.bpm_rounded, args.force):
            # A settled tempo is a decision, and re-detecting is not an
            # improvement on it. Manlio's own `notes:` are the case: detection
            # said 60.02, the flat 60 was chosen deliberately, and the
            # transcription was re-run against 60 rather than re-quantised —
            # then one console click on "Find the tempo" put 60.02 back
            # silently, which is 107 ms across that song's 320 beats and every
            # hit placed against the wrong grid. Refuse, loudly, and let
            # --force be the way to say you mean it.
            _say(f"   REFUSED: song.yaml says {song.bpm:g} BPM and analyze is "
                 f"marked done — detection now says {analysis.bpm_rounded:g}.")
            _say("   A settled tempo is a decision: every hit is placed "
                 "against it, so changing it invalidates the transcription.")
            _say(f"   Re-run with --force to overwrite it, or leave "
                 f"{song.bpm:g} alone.")
            _say()
            refused = True
            continue
        if args.write:
            song.bpm = analysis.bpm_rounded
            if not song.bars and analysis.estimated_bars:
                song.bars = analysis.estimated_bars
            # The tempo question is not a decision any more — the drums are
            # always re-programmed to a fixed grid — so analysis is done as soon
            # as the tempo is known. Wander only predicts how much hand-checking
            # the transcription will want; it does not hold the stage open.
            song.status["analyze"] = "done"
            save_song(song)
            _say(f"→ wrote bpm {song.bpm:g} to song.yaml")
            if not analysis.steady:
                _say(f"   the take wanders {analysis.wander_pp:.0f} ms against that grid "
                     f"(budget {analysis.subdivision_budget_ms:.0f} ms) — check the "
                     f"`drums clean` report for hits snapped to the wrong subdivision")
        _say()
    return 1 if refused else 0


def cmd_stems(args: argparse.Namespace) -> int:
    from .stems import separate

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        source = song.source_path()
        if not source:
            _say(f"{song.slug}: nothing in source/ to separate")
            continue
        _say(f"── {song.title}: separating with {args.model} "
             f"({'drums only' if args.drums_only else 'four stems'})")
        result = separate(
            source,
            song.path("stems"),
            model=args.model,
            two_stems="drums" if args.drums_only else None,
            device=args.device,
            shifts=args.shifts,
            jobs=args.jobs,
        )
        for name, path in sorted(result.stems.items()):
            _say(f"   {name:<10} {path}")
        drums = result.stems.get("drums")
        if drums:
            _stamp(song, drums, "stems", [source])
        _mark(song, "stems")
    return 0


def _stamp(song, artifact, step: str, inputs) -> None:
    """Record what produced *artifact*, so `rambass stale` can tell later.

    Deliberately best-effort: a failure to write provenance must never fail the
    command that just produced a good file.
    """
    from .provenance import stamp

    try:
        stamp(song, artifact, step=step, inputs=[p for p in inputs if p])
    except OSError:
        pass


def _warn_if_stale(song, artifact) -> None:
    """Say so before a command builds on something outdated.

    The alert belongs *here* rather than only in `rambass stale`, because nobody
    runs a status command before every step -- and the failure this exists to stop
    is somebody spending an evening listening to a file that two commits of fixes
    never reached.
    """
    from .provenance import stale_report

    relative = str(artifact).replace("\\", "/")
    for entry in stale_report(song):
        if not relative.endswith(entry.artifact):
            continue
        if entry.state in ("stale", "unknown"):
            _say(f"   ! {entry.artifact} is {entry.state}: "
                 f"{'; '.join(entry.reasons)}")
            _say(f"     re-run `{entry.command}` first, or accept it knowingly")
        return


def cmd_stale(args: argparse.Namespace) -> int:
    """Which derived files are out of date, and which of the three reasons.

    Paolo: "how do I avoid working on stale files?" An artifact goes stale three
    ways and only one of them is the one make would catch: an input changed, the
    manifest changed, or **the code that produced it changed**. The third is the
    one that bit us -- drums-quantized.mid was two commits old with the wrong
    articulation in it, and every timestamp on disk said it was current.

    It reports and prints the command. It does not rebuild: a re-transcription is
    minutes of CPU and it can change the part under you, so that decision belongs
    to somebody who is about to listen to the result.
    """
    from .provenance import stale_report

    MARK = {"ok": "ok", "missing": "--", "unknown": "??", "stale": "STALE",
            "edited": "EDITED"}
    project = _project()
    todo: list[str] = []
    for song in _songs(project, args.song, args.album, args.all):
        entries = stale_report(song)
        if not entries:
            continue
        interesting = [e for e in entries if e.state != "ok"]
        if args.quiet and not [e for e in interesting if e.state != "missing"]:
            continue
        _say(f"── {song.title}")
        for entry in entries:
            if args.quiet and entry.state == "ok":
                continue
            _say(f"   {MARK[entry.state]:<7}{entry.artifact:<34}"
                 f"{'; '.join(entry.reasons)}")
            if entry.state in ("stale", "missing"):
                todo.append(entry.command)
        _say()
    if todo:
        _say("In order:")
        seen = set()
        for command in todo:
            if command not in seen:
                seen.add(command)
                _say(f"   {command}")
        _say()
        _say("Nothing was rebuilt. A re-transcription can change the part, so")
        _say("run these when you are ready to listen to the result.")
    else:
        _say("Everything derived is current.")
    return 0


# ── commands: drums ──────────────────────────────────────────────────────
def _part_stems(song) -> dict[str, Path]:
    """The five isolated part stems, if the Stage 2 split has been run.

    docs/drums-rebuild.md Stage 2: the split itself is an external tool, so what
    the repo can do is notice its output and use it.
    """
    found = {}
    for part in ("kick", "snare", "toms", "hihat", "cymbals"):
        candidate = song.path("stems", "parts", f"{part}.wav")
        if candidate.exists():
            found[part] = candidate
    return found


def _write_align(song, anchor: float, report: dict) -> None:
    """Record a measured anchor so it is never silently re-derived.

    Only the source side is in seconds — the target is the musical grid, so a
    BPM edit keeps working (CLAUDE.md, docs/practice-tracks.md).
    """
    path = song.path("practice", "align.yaml")
    path.parent.mkdir(parents=True, exist_ok=True)
    source = song.source_path()
    lines = [
        "# Where this song's musical grid sits inside the original recording.",
        "# Measured by analyze.find_grid_anchor. Correct it by ear if it is wrong:",
        "# `rambass drums transcribe` reads this file before measuring anything.",
        f'source: "{source.name if source else ""}"',
        f"detected_bpm: {song.bpm:g}",
        "mode: offset",
        "anchors:",
        f"  - {{bar: 1, at: {anchor:.3f}}}",
        f"evidence: {{on_beat: {report.get('on_beat', 0)}, "
        f"runner_up: {report.get('runner_up_on_beat', 0)}, "
        f"on_subdivision: {report.get('on_subdivision', 0)}}}",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _grid_clock(song, args):
    """The beat map's ``recording -> grid`` clock when it is to place the hits, else None.

    Every song places by the map when it has a usable one, unless song.yaml says
    ``drums.placement: own`` (a part reviewed on the old placement); ``--map`` overrides that
    for one run and ``--no-map`` places the old way for one run.
    """
    from .align import load_align
    from .placement import grid_clock

    if getattr(args, "no_map", False) or getattr(args, "file", None):
        return None
    if not (getattr(args, "map", False) or song.places_by_map):
        return None
    return grid_clock(load_align(song.path("practice", "align.yaml")), song.timeline(),
                      bars=song.bars or song.total_bars())


def _keep_heard(song, heard, *, merged: bool, offset: float, stems) -> Path:
    """Write ``midi/drums-detected.yaml`` and stamp it with the stems it was heard in."""
    from .transcribe import HEARD_PATH, Heard, save_heard

    path = song.path(*HEARD_PATH.split("/"))
    save_heard(path, Heard(hits=list(heard), merged=merged, offset=offset))
    _stamp(song, path, "drums detect", stems)
    return path


def cmd_drums_transcribe(args: argparse.Namespace) -> int:
    from .midiio import write_drum_midi
    from .transcribe import (
        bands_with_hat_delta,
        detect_anchor,
        transcribe_drums,
        transcribe_parts,
    )

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        parts = {} if args.no_parts else _part_stems(song)
        clock = _grid_clock(song, args)
        the_map = song.path("practice", "align.yaml") if clock else None
        if parts and not args.file:
            kit = song.stem_path("drums")
            offset, anchor_report = args.offset, {}
            if offset is None:
                # Measured, not guessed — see analyze.find_grid_anchor for what
                # guessing cost. An anchor read off a stored align.yaml wins,
                # because a human may have corrected it by ear.
                offset = song.align_anchor()
                if offset is None and kit:
                    offset, anchor_report = detect_anchor(kit, song.bpm)
                offset = offset or 0.0
            _say(f"── {song.title}: {len(parts)} part stems "
                 f"({', '.join(sorted(parts))}), offset {offset:.3f}s")
            performance, reports = transcribe_parts(
                parts, timeline=song.timeline(), offset=offset, kit_mix=kit,
                subdivision=song.drum_subdivision,
                bands=bands_with_hat_delta(args.hat_delta), clock=clock,
            )
            reports["kit"].anchor_seconds = offset
            reports["kit"].anchor_report = anchor_report
            _say(reports["kit"].summary())
            if anchor_report and reports["kit"].confidence.get("ratio", 0) >= 1.8:
                _write_align(song, offset, anchor_report)
                _say(f"   recorded the anchor in {song.path('practice', 'align.yaml')}")
            if reports["kit"].confidence.get("ratio", 0) < 1.8:
                _say("   ^ this part does not sit on beats. Do not build on it — "
                     "re-measure the anchor (docs/drums.md) before going further.")
            target = song.drum_midi_path("raw")
            write_drum_midi(target, performance, load_drum_map(song.drum_map, project))
            heard = _keep_heard(song, reports["kit"].heard, merged=True, offset=offset,
                                stems=[*parts.values(), kit])
            # align.yaml only when it placed the hits: then a new map moves them. Placed the old
            # way, only its bar 1 does, which provenance keeps as a scalar (provenance.SCALARS),
            # and what was heard is not its input either: that MIDI is made from the detections
            # as they fired, so the attacks (beats.py, placement.py) never reach it.
            _stamp(song, target, "drums transcribe",
                   [*parts.values(), kit, *((heard, the_map) if clock else ())])
            _say(f"→ {target}  ({len(performance.hits)} hits)")
            _mark(song, "drums_midi", "wip")
            continue
        stem = Path(args.file) if args.file else song.stem_path("drums")
        if not stem:
            _say(f"{song.slug}: no stems/drums.* — run `rambass stems` first")
            continue

        # Bar 1 the same way as the part path: a stored one first (a human may have corrected
        # it by ear), else measured on the stem. Not `analyze_tempo().downbeat_time`, the first
        # strong hit among eight beats, which `analyze.find_grid_anchor` exists to replace. And
        # written down when the part holds it up, because this is the path a song brought in
        # through the site takes (it has no part stems), and the site never guesses bar 1.
        offset, anchor_report = args.offset, {}
        if offset is None:
            offset = None if args.file else song.align_anchor()
            if offset is None:
                offset, anchor_report = detect_anchor(stem, song.bpm)
                _say(f"── {song.title}: bar 1 measured at {offset:.3f}s")
            else:
                _say(f"── {song.title}: bar 1 at {offset:.3f}s, from practice/align.yaml")
        else:
            _say(f"── {song.title}: offset {offset:.3f}s")

        performance, report = transcribe_drums(
            stem, timeline=song.timeline(), offset=offset,
            detect_cymbals=not args.no_cymbals,
            follow=not args.no_follow, clock=clock,
        )
        report.anchor_seconds = offset
        report.anchor_report = anchor_report
        _say(report.summary())
        holds = report.confidence.get("ratio", 0) >= 1.8
        if anchor_report and holds and not args.file:
            _write_align(song, offset, anchor_report)
            _say(f"   recorded the anchor in {song.path('practice', 'align.yaml')}")
        if not holds:
            _say("   ^ this part does not sit on beats. Do not build on it — "
                 "re-measure the anchor (docs/drums.md) before going further.")
        target = song.drum_midi_path("raw")
        write_drum_midi(target, performance, load_drum_map(song.drum_map, project))
        if not args.file:
            heard = _keep_heard(song, report.heard, merged=False, offset=offset, stems=[stem])
            _stamp(song, target, "drums transcribe",
                   [stem, *((heard, the_map) if clock else ())])
        _say(f"→ {target}  ({len(performance.hits)} hits)")
        _mark(song, "drums_midi", "wip")
    return 0


def cmd_drums_place(args: argparse.Namespace) -> int:
    """``midi/drums-raw.mid`` again from ``midi/drums-detected.yaml`` and the beat map.

    What the site's ``drums_place`` job does whenever the map changes: the transcription is
    minutes of librosa, the placement a fraction of a second of numpy, and only the placement
    depends on the map.
    """
    from .transcribe import place_song

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        drum_map = load_drum_map(song.drum_map, project)
        target, report = place_song(song, drum_map)
        _say(f"── {song.title}")
        _say(report.summary())
        _say(f"→ {target}  ({sum(report.per_instrument.values())} hits)")
    return 0


def cmd_drums_import(args: argparse.Namespace) -> int:
    from .midiio import read_drum_midi, write_drum_midi

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    drum_map = load_drum_map(args.map or song.drum_map, project)
    performance = read_drum_midi(args.file, drum_map, channel=args.channel)
    _say(f"read {len(performance.hits)} hits from {args.file}")
    _say(f"  source tempo   {performance.timeline.bpm:.2f} BPM")
    _say(f"  instruments    {', '.join(performance.instruments())}")
    for instrument, count in performance.count().items():
        _say(f"    {instrument:<16} {count}")

    if args.retempo:
        performance.timeline = song.timeline()
        _say(f"  retimed onto the manifest grid at {song.bpm:g} BPM")
    target = song.drum_midi_path("raw")
    write_drum_midi(target, performance, drum_map)
    _say(f"→ {target}")
    _mark(song, "drums_midi")
    return 0


def cmd_drums_clean(args: argparse.Namespace) -> int:
    from .midiio import on_timeline, read_drum_midi, write_drum_midi
    from .quantize import (
        CYMBALS,
        DEFAULT_SUBDIVISIONS,
        QuantizeSettings,
        deflam,
        humanize,
        quantize,
        shape_velocities,
        trim_to_bars,
    )

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        source = Path(args.file) if args.file else song.drum_midi_path(args.input)
        if not source.exists():
            _say(f"{song.slug}: no {source.name} — transcribe or import first")
            continue
        drum_map = load_drum_map(song.drum_map, project)
        performance = on_timeline(read_drum_midi(source, drum_map), song.timeline())
        _say(f"── {song.title}: {len(performance.hits)} hits from {source.name}")
        _warn_if_stale(song, source)

        # The song's own statement of where it ends bounds the part. A stem runs
        # to the end of the album track, so a transcription happily reports
        # whatever is out there after the band stopped: on Manlio that was a
        # sung note two seconds after the final snare, which arrived as a lone
        # hi-hat at the velocity floor in bar 79 and read exactly like a
        # phantom. It was real audio and correctly detected -- just not the drum
        # part, and not played at the gig. bars: 0 means unmeasured, which is not
        # the same as zero, so it trims nothing.
        if song.bars:
            before = len(performance.hits)
            performance = trim_to_bars(performance, 1, song.bars)
            if before != len(performance.hits):
                _say(f"   trim          -{before - len(performance.hits)} hits "
                     f"outside bars 1-{song.bars}")

        if args.deflam_ms > 0:
            performance, removed = deflam(performance, args.deflam_ms)
            _say(f"   de-flam       -{removed} duplicate hits "
                 f"(within {args.deflam_ms:g} ms)")

        # Before quantising, so the declared stroke is the one that gets snapped,
        # and well before `drums consolidate`, so the section's vote sees a
        # consistent backbeat and stamps it across the bars that missed one.
        if not args.no_voicing and any(s.backbeat for s in song.sections):
            from .restore import voice_backbeats

            # The level belongs to the song, so the manifest wins over the
            # measured median and an explicit flag wins over both. 0 in the
            # manifest means "not decided", not velocity 0.
            backbeat_velocity = (args.backbeat_velocity
                                 if args.backbeat_velocity is not None
                                 else (song.drum_backbeat_velocity or None))
            performance, voicing = voice_backbeats(
                performance, song.sections,
                end_bar=(song.bars or song.total_bars()) + 1,
                velocity=backbeat_velocity)
            for entry in voicing["sections"]:
                _say(f"   voicing       {entry['name']:<18} "
                     f"{entry['renamed']} -> {entry['articulation']} "
                     f"at v{entry['velocity'] if entry['velocity'] else '(unchanged)'}, "
                     f"{entry['dropped']} coincident hand hits dropped"
                     + (f", {entry['empty_slots']} empty slots left for the vote"
                        if entry["empty_slots"] else ""))

        # The grid belongs to the song, so the manifest wins over the built-in
        # default and an explicit flag wins over both.
        subdivision = (args.subdivision if args.subdivision is not None
                       else song.drum_subdivision)
        cymbal_subdivision = (args.cymbal_subdivision
                              if args.cymbal_subdivision is not None
                              else song.drum_cymbal_subdivision)

        # DEFAULT_SUBDIVISIONS is an *absolute* table, so it silently wins over
        # `subdivision` for every instrument it lists -- which is all of them
        # except the toms. An explicit subdivision could therefore never change
        # the grid the kick, snare or hats were snapped to. Build the table here
        # so the setting means what it says. The defaults reproduce
        # DEFAULT_SUBDIVISIONS exactly: everything on `subdivision`, the crash
        # family a step coarser.
        per_instrument = {
            name: (cymbal_subdivision if name in CYMBALS else subdivision)
            for name in DEFAULT_SUBDIVISIONS
        }
        performance, report = quantize(performance, QuantizeSettings(
            subdivision=subdivision,
            strength=args.strength,
            swing=args.swing,
            tolerance_steps=args.tolerance,
            per_instrument=per_instrument,
            # Strictly on the grid: the part goes on to a humaniser (Paolo, 2026-12-24).
            force=not args.keep_off_grid,
        ))
        advice = song.grid_advice()
        if advice and args.subdivision is None and args.cymbal_subdivision is None:
            _say(f"   ! {advice}")
        grid = ("triplet 8ths" if subdivision == 3 else
                "16ths" if subdivision == 4 else f"{subdivision}/beat")
        _say(f"   quantise      {report['hits']} hits on {grid} "
             f"(cymbals {cymbal_subdivision}/beat), "
             f"{report['left_alone']} left alone, "
             f"mean move {report['mean_shift_ms']} ms, "
             f"max {report['largest_shift_ms']} ms")
        for item in report["far"]:
            _say(f"      ! {item.bar + song.count_in_bars}.{item.beat:g} "
                 f"{item.instrument} was {item.distance_ms:g} ms off the grid and was "
                 f"snapped to the nearest slot: check it is the right one")
        for item in report["unresolved"]:
            _say(f"      ! {item.bar + song.count_in_bars}.{item.beat:g} "
                 f"{item.instrument} is {item.distance_ms:g} ms off grid "
                 f"(tolerance {item.tolerance_ms:g} ms) — needs a call: "
                 f"syncopation, a flam, or a miss")

        # The accent belongs to the song, so the manifest wins over "trust the
        # measured contour" and an explicit flag wins over both -- same
        # precedence as the subdivision and the backbeat velocity, and for the
        # same reason: a value only in a flag is gone at the next plain
        # `drums clean`.
        accents = dict(song.drum_accents)
        if args.accent_kick:
            accents["kick"] = args.accent_kick
        if args.accent_snare:
            accents["snare"] = args.accent_snare
        downbeat_boost = args.downbeat_boost or song.drum_downbeat_boost
        if accents or downbeat_boost:
            performance = shape_velocities(
                performance, accents=accents, downbeat_boost=downbeat_boost
            )
            _say(f"   velocities    {accents}"
                 + (f" +{downbeat_boost} on downbeats" if downbeat_boost else ""))

        if args.humanize > 0:
            performance = humanize(
                performance, timing_ms=args.humanize, seed=args.seed,
            )
            _say(f"   humanise      ±{args.humanize:g} ms (seed {args.seed}, kick untouched)")

        target = song.drum_midi_path(args.output)
        write_drum_midi(target, performance, drum_map)
        _stamp(song, target, "drums clean", [source])
        _say(f"→  {target}")
        _mark(song, "quantize")
    return 0


def cmd_align(args: argparse.Namespace) -> int:
    """Fit ``practice/align.yaml`` from the stems, and warp the band and the original drums.

    Paolo: "I would like to rebuild the drums... until I have them over the
    original time warped track (minus the original drums), so I can hear them in
    context." A single offset cannot do that — Manlio's own align.yaml records
    that the band drifts -88 to +258 ms across the song, so a reference laid at
    one offset flams by a quarter second by the end.

    The fit is :mod:`rambass.beats`, the same numpy code the site's ``align_fit``
    job runs: one fitter, not one here and another there. The warp is
    :func:`rambass.align.warp_song`, the site's ``align_warp``.

    Practice scope (CLAUDE.md, docs/practice-tracks.md): this writes only under
    the song's `practice/` folder, touches no musical field in `song.yaml`, and is
    not a pipeline stage. It must never gate the gig.
    """
    from .align import (
        edited_by_hand,
        load_align,
        plan_problem,
        residual_holdout_ms,
        save_align,
        smooth_anchors,
        warp_bed,
        warp_song,
    )
    from .beats import NO_BAR_ONE, every_nth_beat, fit_song

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        target = song.path("practice", "align.yaml")
        timeline = song.timeline()
        bars = song.bars or song.total_bars()
        amap = load_align(target)

        if args.fit and args.unless_edited and edited_by_hand(song):
            # A map moved by ear is somebody's work, and a fit replaces every
            # anchor but bar 1.
            raise ProjectError(
                "The beat map was changed by hand after it was measured, so it was "
                "left as it is.")
        if args.fit:
            if not (song.stem_path("drums") or song.source_path()):
                _say(f"{song.slug}: nothing to fit against — separate the stems "
                     f"or put the source mix in place first")
                continue
            _say(f"── {song.title}: finding the beats")
            if args.keep_bar_one and song.align_anchor() is None:
                # Bar 1 is a measurement and everything downstream reads it as one; a guess
                # put Tutti In Fila's 6.73 bars late. Guess only on request.
                _say(f"   {NO_BAR_ONE} (`rambass drums transcribe {song.slug}`), or pass "
                     f"--refit-bar-one to guess it at the first strong hit.")
                continue
            found = fit_song(song, keep_bar_one=args.keep_bar_one, lam=args.lam)
            fitted = found.amap
            bars = song.bars or fitted.bars or bars
            if args.every_beats > 1:
                fitted.anchors = every_nth_beat(fitted.anchors, timeline, args.every_beats)
                # The residual saved with the map describes the map that is saved.
                fitted.residual_max_ms, fitted.residual_mean_ms = residual_holdout_ms(
                    fitted, timeline)
            if len(fitted.anchors) < 2:
                _say("   no beat found near where the tempo puts it — bar 1 is "
                     "probably wrong, or the tempo is")
                continue
            worst, mean = fitted.residual_max_ms, fitted.residual_mean_ms
            _say(f"   {len(fitted.anchors)} anchors ({found.from_band} heard in the band "
                 f"where the drums are silent), {len(found.rejected)} rejected"
                 + ("" if worst is None else
                    f", leave-one-out residual {worst:.0f} ms worst / {mean:.0f} ms mean")
                 + (" — bar 1 GUESSED at the first hit" if found.bar_one_guessed else ""))
            for gone in found.rejected[:10]:
                _say(f"   rejected bar {gone.bar} beat {gone.beat:g}: {gone.off_ms:+.0f} ms "
                     f"off the smooth path")
            # What the render will actually do: the path is smoothed before it
            # warps, so it does not pass through these anchors. See
            # align.smooth_anchors -- the gap is rejected noise, not error.
            if args.lam > 0 and len(fitted.anchors) >= 3:
                moved = sorted(abs(new.at - old.at) * 1000.0 for old, new in zip(
                    sorted(fitted.anchors, key=lambda a: a.position),
                    smooth_anchors(fitted.anchors, timeline, lam=args.lam),
                    strict=False))
                _say(f"   smoothed at lam {args.lam:g}: the render will sit "
                     f"{moved[len(moved) // 2]:.0f} ms from these anchors at the "
                     f"median, {moved[-1]:.0f} ms at the worst")
            problem = plan_problem(fitted, timeline, bars=bars, lam=args.lam)
            if problem and not args.force:
                _say(f"   ! {problem}")
                _say("     NOT written — the map you have still works. Check the "
                     "tempo and bar 1, or --force to write it anyway.")
                continue
            if args.dry_run:
                _say("   dry run — nothing written.")
            else:
                save_align(target, fitted)
                _stamp(song, target, "align fit",
                       [song.stem_path("drums"), song.stem_path("no_drums")])
                _say(f"→  {target}")
            amap = fitted

        if not args.warp:
            continue
        if amap.mode == "none":
            _say(f"{song.slug}: no anchors yet — run `rambass align {song.slug} "
                 f"--fit` first")
            continue
        if args.stem:
            source = song.stem_path(args.stem)
            if not source:
                _say(f"{song.slug}: no stems/{args.stem}.wav to warp")
                continue
            made = [warp_bed(song, amap, stem=args.stem, lam=args.lam,
                             write=not args.dry_run)]
            if not args.dry_run:
                _stamp(song, made[0].path, "align warp", [target, source])
            lined = None
        else:
            # The site's align_warp job runs the same function: one way to make them.
            if not song.stem_path("no_drums"):
                _say(f"{song.slug}: no stems/no_drums.wav to warp")
                continue
            done = warp_song(song, amap, lam=args.lam, write=not args.dry_run)
            made, lined = done.results, done.line_up
        for result in made:
            _say(f"── {song.title}: warped {result.path.name} over {result.segments} "
                 f"segments, rate {result.rate_min:.3f}-{result.rate_max:.3f}, "
                 + (f"smoothed at lam {args.lam:g}" if args.lam > 0
                    else "NOT smoothed (lam 0)")
                 + f", worst step {result.worst_step * 100:.1f}%")
            if not args.dry_run:
                _say(f"→  {result.path}")
        if lined is not None:
            _say(f"   the stretched drums land {lined.median_ms:.0f} ms from the part's kick "
                 f"and snare at the median, {lined.p90_ms:.0f} ms at p90 "
                 f"({lined.signed_median_ms:+.0f} ms signed, {lined.count} of {lined.hits} "
                 f"hits)")
        if args.dry_run:
            _say("   dry run — nothing written.")
            continue
        _say("   Drop them on tracks at the count-in and play the new drums "
             "against them. They are a reference, not a deliverable.")
    _say()
    return 0


def cmd_drums_missing(args: argparse.Namespace) -> int:
    """The ledger: everything the pipeline removed or never named.

    Paolo: "There needs to be a clear list of missing hits so I dont mistakenly
    forget some in the process." Every deliberate omission upstream is knowable,
    so this writes them down in Reaper bar numbers and ticks off the ones already
    covered by `drums.additions`.
    """
    from .midiio import read_drum_midi
    from .restore import (
        NOTICEABLE,
        checklist,
        crash_candidates,
        group_missing,
        missing_hits,
        propose_additions,
    )

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        before_path = song.drum_midi_path(args.before)
        after_path = song.drum_midi_path(args.after)
        for path in (before_path, after_path):
            if not path.exists():
                _say(f"{song.slug}: no {path.name} — run the earlier stages first")
                break
        else:
            drum_map = load_drum_map(song.drum_map, project)
            before = read_drum_midi(before_path, drum_map)
            after = read_drum_midi(after_path, drum_map)
            before.timeline = after.timeline = song.timeline()
            end_bar = (song.bars or song.total_bars()) + 1
            items = missing_hits(
                before, after, song.sections, end_bar=end_bar,
                subdivision=song.drum_subdivision,
                instruments=None if args.everything else NOTICEABLE,
                reason=f"in {before_path.name}, gone from {after_path.name}")
            if not args.no_crashes:
                items = sorted(
                    items + crash_candidates(after, song.sections, end_bar=end_bar),
                    key=lambda item: item.position)

            groups = group_missing(items)
            _say(f"── {song.title}: {len(groups)} things to put back, "
                 f"{len(items)} hits ({before_path.name} → {after_path.name})")
            _say(f"   {'reaper':>8}  {'instrument':<16}{'section':<18}why")
            for group in groups:
                many = f" x{group.count}" if group.count > 1 else ""
                _say(f"   {group.bar + song.count_in_bars:>5}.{group.beat:<3g}  "
                     f"{group.instrument + many:<16}{group.section:<18}{group.reason}")
            counts: dict[str, int] = {}
            for item in items:
                counts[item.instrument] = counts.get(item.instrument, 0) + 1
            if counts:
                _say("   " + ", ".join(f"{n} {k}" for k, n in
                                       sorted(counts.items(), key=lambda kv: -kv[1])))

            if args.propose:
                proposed, skipped = propose_additions(
                    items, existing=song.drum_additions)
                if proposed:
                    song.drum_additions = list(song.drum_additions) + proposed
                    save_song(song)
                    _say(f"   proposed {len(proposed)} additions into "
                         f"drums.additions ({skipped} left for your ears) — "
                         f"read the diff, then `rambass drums restore "
                         f"{song.slug}`")
                else:
                    _say(f"   nothing confident enough to propose "
                         f"({skipped} left for your ears)")

            target = song.path("qa", "missing-hits.md")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                checklist(song.title, items, count_in_bars=song.count_in_bars,
                          additions=song.drum_additions),
                encoding="utf-8")
            _say(f"→  {target}")
    _say()
    return 0


def cmd_review_rebuild(args: argparse.Namespace) -> int:
    """Run every stale or missing pipeline step for a song, in order.

    The console's rebuild button, as a command — and a command *first*, so a
    terminal gets exactly what the button does. It packages `rambass stale`'s
    judgement without changing it: `stale` and `missing` steps run, via the
    exact commands that report already prints; `edited` and `unknown` are
    reported and never touched, because a hand edit's risk runs the opposite
    way — re-running the step throws it away. `--force <artifact>` overrides
    for one artifact at a time, and writes a `.bak` first: a one-key rebuild
    must not make that mistake easier to make than the terminal already does.
    """
    from . import review

    project = _project()
    failed = False
    for song in _songs(project, args.song, args.album, False):
        result = review.rebuild_song(
            song, project_root=project.root, dry_run=args.dry_run,
            force=args.force, step=args.step)
        if result["backup"]:
            _say(f"{song.slug}: kept a copy of the hand-edited file at "
                 f"{result['backup']}")
        if not result["commands"] and result["held"]:
            # "nothing stale or missing" is the wrong sentence for a file this
            # same report calls hand-edited or un-provenanced: it reads as
            # "there is nothing to do". Name the one way in.
            first = result["held"][0]["artifact"]
            _say(f"{song.slug}: nothing here rebuilds on its own — "
                 f"run it anyway with --force {first}")
        elif not result["commands"]:
            _say(f"{song.slug}: nothing stale or missing — nothing to rebuild")
        elif args.dry_run:
            _say(f"{song.slug}: would run, in order:")
            for command in result["commands"]:
                _say(f"   {command}")
        else:
            _say(f"{song.slug}: ran {result['ran']} of "
                 f"{len(result['commands'])} steps")
            if result["failed"]:
                _say(f"   FAILED: {result['failed']} — stopping here; the "
                     f"steps after it still need their inputs")
                failed = True
        for held in result["held"]:
            _say(f"   left alone ({held['state']}): {held['artifact']} — "
                 f"{'; '.join(held['reasons'])}")
    return 1 if failed else 0


def cmd_review_serve(args: argparse.Namespace) -> int:
    """Start the console: the dashboard, stage screens and the A/B review tool.

    A local page over the same data the CLI prints — `rambass status` is the
    grid, `rambass stale` is the rings, review.py is every button. Local only.
    """
    from .console import serve

    serve(_project(), port=args.port, setlist=args.setlist,
          open_browser=not args.no_browser)
    return 0


def cmd_review_clips(args: argparse.Namespace) -> int:
    """Cut the A/B clips: one candidate/reference pair per section.

    The candidate is on the fixed grid (the Stage 9 bounce starts at musical
    bar 1). With both warps current the reference is the stretched drum stem and
    is cut on that grid too; otherwise it breathes, so its positions come from
    practice/align.yaml — the same map the practice warp uses. Wavs land under
    qa/clips/, which the global *.wav ignore already keeps out of git.
    """
    from .align import load_align
    from .review import (
        candidate_path,
        clip_name,
        clip_offsets,
        clip_sources,
        clip_spans,
        cut_clip,
        on_the_grid,
        reference_path,
    )

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        candidate = candidate_path(song, args.candidate)
        # Warped, the reference is the stretched drums and every side is cut on the
        # grid's clock (review.GRID_CLOCK); otherwise each take keeps its own.
        grid = on_the_grid(song)
        if not grid:
            reference_path(song)  # no stem at all is still an error that says what to run
        sources = clip_sources(song, args.candidate, warped=grid)
        reference = sources["ref"].path if sources["ref"].available else None
        # The band beds are optional here, unlike the two drum sides: a song
        # with no warped bed yet is still perfectly reviewable, and raising
        # would take the A/B away over the layer under it.
        beds = {side: source for side, source in sources.items()
                if side.endswith("-band") and source.available}
        amap = load_align(song.path("practice", "align.yaml"))
        spans = clip_spans(song, amap)
        target_dir = song.path("qa", "clips")
        for span in spans:
            cut_clip(candidate, target_dir / clip_name(span, "cand"),
                     start=span.candidate_start, duration=span.duration)
            if reference:
                start, duration = clip_offsets(span, "ref", warped=grid)
                cut_clip(reference, target_dir / clip_name(span, "ref", warped=grid),
                         start=start, duration=duration)
            for side, source in beds.items():
                start, duration = clip_offsets(span, side, warped=grid)
                cut_clip(source.path, target_dir / clip_name(span, side, warped=grid),
                         start=start, duration=duration)
        if not reference:
            _say(f"   no reference clips: {sources['ref'].hint}")
        for side in ("cand-band", "ref-band"):
            if side not in beds:
                _say(f"   no {side} layer: "
                     + clip_sources(song, args.candidate)[side].hint
                       .splitlines()[-1].strip())
        _say(f"{song.title}: {len(spans)} section pairs -> {target_dir}"
             + ("  (all on the grid's clock)" if grid else "")
             + ("  (reference timing is offset-only — fit "
                "`rambass align --fit` for exact positions)"
                if spans and spans[0].approximate and not grid else ""))
    return 0


def cmd_review_render(args: argparse.Namespace) -> int:
    """Render the drum MIDI through a VST3 instrument, headless.

    The spike docs/review-ui.md scoped as Phase 4, answered: EZdrummer 3's
    VST3 does instantiate without a window or a licence dialog, so the review
    candidate no longer has to be a hand bounce out of the DAW. Writes
    qa/candidate.wav — a QA render off a stereo master, never the Stage 9
    base, which is still mixed by hand through the multi-out rig.
    """
    from .ezrender import kit_path, render_candidate

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        kit = kit_path(song)
        preset = args.preset or (kit if kit.is_file() else None)
        target, seconds = render_candidate(
            song, plugin_path=args.plugin, preset=preset, out=args.out,
            sample_rate=args.sample_rate, tail=args.tail)
        played = Path(preset).name if preset else "the plug-in's default kit"
        _say(f"{song.title}: {seconds:.1f}s on {played} -> {target}")
    return 0


def cmd_review_kit(args: argparse.Namespace) -> int:
    """Choose the kit review renders play on, in the plug-in's own window."""
    from .ezrender import KIT_NAME, locate_plugin, save_kit

    kit = _project().config_dir / KIT_NAME
    _say("Adjust your kit in the EZdrummer window, then close the window."
         if kit.is_file() else
         "Load your preset in the EZdrummer window, then close the window.")
    target = save_kit(args.plugin or locate_plugin(), kit)
    _say(f"saved -> {target}")
    _say("`review render` plays on it from now on.")
    return 0


def cmd_review_samples(args: argparse.Namespace) -> int:
    """Record every drum of the saved kit for the grid on the site, and send them there."""
    from . import kitsamples
    from .ezrender import KIT_NAME, locate_plugin

    config = _project().config_dir
    folder, kit = config / "kit-samples", config / KIT_NAME
    if not args.push_only:
        if not kit.is_file():
            _say("no kit saved yet, so this is the plug-in's default. `review kit` chooses one.")
        _say("Recording every drum, a few minutes...")
        manifest = kitsamples.record(folder, plugin_path=args.plugin or locate_plugin(),
                                     preset=kit if kit.is_file() else None)
        _say(f"{len(manifest['drums'])} drums -> {folder}")
        if missing := sorted(set(kitsamples.CANONICAL) - set(manifest["drums"])):
            _say("the kit has no " + ", ".join(missing) + ": the grid keeps its own for those")
    if args.push or args.push_only:
        from . import remote

        count = kitsamples.push(remote.Client(*remote.load_login()), folder)
        _say(f"{count} files sent. Reload the drum page to hear them.")
    else:
        _say("`--push-only` sends them to the site.")
    return 0


def cmd_review_note(args: argparse.Namespace) -> int:
    """Log one review note against a bar, without opening the console.

    Keeps the ledger scriptable: what the browser posts and what this writes
    are the same `qa/review.yaml`, so a note taken at a rehearsal on a phone
    over SSH counts exactly as much as one clicked in.
    """
    from datetime import date

    from .review import NOTE_KINDS, Note, add_note

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    bar, beat = parse_position(args.bar)
    quoted = f"{bar}.{beat:g}"
    if args.reaper_bar:
        bar -= song.count_in_bars
        if bar < 1:
            raise ProjectError(
                f"Reaper bar {quoted} is inside the {song.count_in_bars}-bar "
                f"count-in, so it is before the music starts")
    if args.kind not in NOTE_KINDS:
        raise ProjectError(
            f"--kind {args.kind!r}: expected one of {', '.join(NOTE_KINDS)}")

    if args.swap_to and args.kind != "swap-hit":
        raise ProjectError(
            "--swap-to only means anything on --kind swap-hit: it names the "
            "drum that should replace --instrument at that position")

    filed = Note(
        bar=bar, beat=beat, kind=args.kind, instrument=args.instrument,
        swap_to=args.swap_to, velocity=args.velocity, comment=args.comment,
        created=date.today().isoformat())
    # Silent in the console, where the chip is already on screen; said out
    # loud here, where "noted" for a note that added nothing is a small lie.
    from .review import load_review, observation_of

    already = any(observation_of(one) == observation_of(filed)
                  for one in load_review(song.path("qa", "review.yaml"))[1])
    add_note(song, filed)
    if already:
        _say(f"{song.title}: already noted {args.kind} at bar {bar} beat "
             f"{beat:g}"
             + (f" on {args.instrument}" if args.instrument else "")
             + " — left as it was")
        return 0
    _say(f"{song.title}: noted {args.kind} at bar {bar} beat {beat:g}"
         + (f" (Reaper {quoted})" if args.reaper_bar else "")
         + f" -> {song.path('qa', 'review.yaml')}")
    return 0


def cmd_review_promote(args: argparse.Namespace) -> int:
    """Turn confident open notes into ``drums.additions`` / ``drums.removals``.

    Machine proposes, `git diff` reviews, `drums restore` applies — the same
    split `drums missing --propose` already uses. Timing and velocity
    complaints stay in the ledger for a human.
    """
    from .review import load_review, merge_notes, promote_notes, write_ledger

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        version, notes = load_review(song.path("qa", "review.yaml"))
        if not notes:
            _say(f"{song.slug}: no notes to promote")
            continue
        promoted, skipped = promote_notes(song, notes)
        if promoted:
            # Promoting the second half of a swap is what makes the pair
            # mergeable: the declaration has just been rewritten, so the one
            # note describing it is now exactly true. See review.merge_notes.
            notes, _ = merge_notes(notes)
            song.validate()
            save_song(song)
            write_ledger(song, notes, version=version)
            _say(f"{song.title}: promoted {promoted} into song.yaml "
                 f"({skipped} left for your ears) — read the diff, then "
                 f"`rambass drums restore {song.slug}`")
        else:
            _say(f"{song.title}: nothing confident enough to promote "
                 f"({skipped} left for your ears)")
    return 0


def cmd_review_demote(args: argparse.Namespace) -> int:
    """Take a promoted note's edit back out of ``song.yaml`` and reopen it.

    The other half of `review promote`, which was a one-way door: a note
    promoted by mistake could only be undone by hand-editing the manifest.
    Selects by musical bar (or a ruler reading with --reaper-bar), narrowed by
    --instrument when two notes share a bar.
    """
    from .review import demote_note, load_review, note_key, write_ledger

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    bar, beat = parse_position(args.bar)
    quoted = f"{bar}.{beat:g}"
    if args.reaper_bar:
        bar -= song.count_in_bars
    version, notes = load_review(song.path("qa", "review.yaml"))
    wanted = [note for note in notes
              if note.bar == bar and note.status == "promoted"
              and (args.beat_any or abs(note.beat - beat) < 1e-6)
              and (not args.instrument or note.instrument == args.instrument)]
    if not wanted:
        raise ProjectError(
            f"{song.slug}: no promoted note at bar {quoted}"
            f"{f' on {args.instrument}' if args.instrument else ''}. "
            f"`rambass review status {song.slug}` counts what is there.")

    removed = 0
    for note in wanted:
        _, took = demote_note(song, notes, note_key(note))
        removed += took
    song.validate()
    save_song(song)
    write_ledger(song, notes, version=version)
    _say(f"{song.title}: demoted {len(wanted)} note(s) at bar {quoted}, took "
         f"{removed} edit(s) out of song.yaml — read the diff, then "
         f"`rambass drums restore {song.slug}`")
    return 0


def cmd_review_status(args: argparse.Namespace) -> int:
    """Open-note counts per song — the review work still owed."""
    from .review import load_review

    project = _project()
    for song in _songs(project, args.song, args.album,
                       args.all or not (args.song or args.album)):
        _, notes = load_review(song.path("qa", "review.yaml"))
        if not notes:
            continue
        counts = {"open": 0, "promoted": 0, "dismissed": 0}
        for note in notes:
            counts[note.status] = counts.get(note.status, 0) + 1
        _say(f"{song.album}/{song.slug}: {counts['open']} open, "
             f"{counts['promoted']} promoted, {counts['dismissed']} dismissed")
    return 0


def cmd_drums_restore(args: argparse.Namespace) -> int:
    """Stage 7: reapply the hand edits declared in ``song.yaml``.

    Its own variant on purpose, the same argument `drums consolidate` makes: the
    unrestored part stays on disk so the two can be A/B'd, and a re-run of the
    whole pipeline reproduces the restored file rather than losing it.
    """
    from .midiio import read_drum_midi, settle, write_drum_midi
    from .restore import apply_edits, fill_hat_runs, hold_bars, revoice_sections

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        source = song.drum_midi_path(args.input)
        if not source.exists():
            _say(f"{song.slug}: no {source.name} — consolidate it first")
            continue
        voiced = [s for s in song.sections if getattr(s, "voicing", None)]
        hatted = [s for s in song.sections if getattr(s, "hats", "")]
        # A section voicing is the third kind of declared Stage 7 edit, and a
        # declared hi-hat pattern the fourth, so both have to keep this command
        # from bailing before they are applied.
        if (not song.drum_additions and not song.drum_removals
                and not voiced and not hatted and not song.drum_held):
            _say(f"{song.slug}: no drums.additions, drums.removals, section "
                 f"voicing or section hats in song.yaml. `rambass drums missing "
                 f"{song.slug}` lists what Stage 7 has to put back.")
            continue
        drum_map = load_drum_map(song.drum_map, project)
        performance = read_drum_midi(source, drum_map)
        performance.timeline = song.timeline()
        take = song.drum_midi_path("quantized")
        if take.exists() and source != take.with_name("drums-restored.mid"):
            performance = settle(performance, read_drum_midi(take, drum_map),
                                 (song.drum_subdivision, song.drum_cymbal_subdivision))
        # Fill, then re-voice what was filled, then let the declared additions
        # win over both. The order is the whole argument for one field rather
        # than two: `hats` says where the hat plays and `voicing` says which hat
        # it is, so a section can declare `hats: run` and `hihat_open: ride_bell`
        # and get a ride run -- and a hat deliberately declared in
        # `drums.additions` still overrides everything, because additions are
        # the last word everywhere else in Stage 7 (see restore.apply_edits).
        filling = {"added": 0, "sections": []}
        if hatted:
            performance, filling = fill_hat_runs(
                performance, song.sections,
                end_bar=(song.bars or song.total_bars()) + 1,
                subdivision=song.drum_subdivision)
        revoicing = {"renamed": 0, "sections": []}
        if voiced:
            performance, revoicing = revoice_sections(
                performance, song.sections,
                end_bar=(song.bars or song.total_bars()) + 1)
        performance = hold_bars(performance, song.drum_held)
        performance, report = apply_edits(
            performance,
            additions=song.drum_additions, removals=song.drum_removals)
        _say(f"── {song.title}: {len(performance.hits)} hits from {source.name}")
        for entry in filling["sections"]:
            _say(f"   hats          {entry['name']:<18} "
                 f"+{entry['added']} filled at v{entry['velocity']} "
                 f"({entry['velocity_from']})")
            for stop in entry.get("stopped", []):
                _say(f"      · bar {stop['bar'] + song.count_in_bars} stops "
                     f"playing at beat {stop['beat']:g}, so the pattern was not "
                     f"filled past it")
        for entry in revoicing["sections"]:
            played = ", ".join(f"{a} → {b}" for a, b in entry["voicing"].items())
            _say(f"   voicing       {entry['name']:<18} "
                 f"{entry['renamed']} renamed  ({played})")
        if song.drum_held:
            _say(f"   held          {len(song.drum_held)} bars as they were kept")
        _say(f"   restore       +{report['added']} added, "
             f"-{report['removed']} removed, "
             f"{report['already_there']} already there"
             + (f", {report['velocity_from_median']} took the instrument's "
                f"median velocity" if report["velocity_from_median"] else ""))
        for bar, beat, instrument in report.get("contradicted", []):
            _say(f"   ! the removal at bar {bar} beat {beat:g}"
                 f"{' for ' + instrument if instrument else ''} names a hit "
                 f"drums.additions declares, and a removal cannot delete a "
                 f"declared hit — the addition wins and the hit stays. Take "
                 f"the addition out instead, or change its instrument")
        for bar, beat, instrument in report["stale_removals"]:
            _say(f"   ! stale removal at bar {bar} beat {beat:g}"
                 f"{' for ' + instrument if instrument else ''} matched nothing — "
                 f"the hit it names is already gone, so drop the line")
        if args.dry_run:
            _say("   dry run — nothing written.")
            continue
        target = song.drum_midi_path(args.output)
        write_drum_midi(target, performance, drum_map)
        _stamp(song, target, "drums restore", [source])
        _say(f"→  {target}")
    _say()
    return 0


def cmd_drums_consolidate(args: argparse.Namespace) -> int:
    """Stage 6: replace each section with the pattern its bars agree on.

    Its own command and its own variant, deliberately. `consolidate` removes the
    fills by design — a fill is the bar that does not repeat, so no threshold can
    keep it and be doing its job — and on a song like Manlio that is the breaks,
    the closing fill and every tom run, all to be put back by hand at Stage 7.
    Folding that into `drums clean` would make a large musical change a side
    effect of a command that is run constantly, and would overwrite the only copy
    of the unconsolidated part. Keeping both on disk is what lets it be judged by
    ear.
    """
    from .midiio import read_drum_midi, write_drum_midi
    from .quantize import ConsolidateSettings, consolidate

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        source = song.drum_midi_path(args.input)
        if not source.exists():
            _say(f"{song.slug}: no {source.name} — transcribe and clean it first")
            continue
        spans = song.consolidation_spans()
        if not spans:
            _say(f"{song.slug}: no sections, so there is nothing to vote within. "
                 f"Add them with `rambass section` — `rambass sections {song.slug}` "
                 f"reviews them.")
            continue

        drum_map = load_drum_map(song.drum_map, project)
        performance = read_drum_midi(source, drum_map)
        performance.timeline = song.timeline()
        _say(f"── {song.title}: {len(performance.hits)} hits from {source.name}, "
             f"{len(spans)} sections")
        _warn_if_stale(song, source)

        performance, report = consolidate(performance, spans, settings=ConsolidateSettings(
            subdivision=args.subdivision or song.drum_subdivision,
            threshold=args.threshold,
            unit_bars=args.unit_bars,
            stop_beats=args.stop_beats,
            phantom_snare_velocity=args.phantom_snare_velocity,
        ), keep=song.drum_keep)

        _say(f"   {'section':<16}{'spans':>6}{'reps':>6}{'unit':>6}"
             f"{'hits':>12}{'agree':>7}")
        for entry in report["sections"]:
            if "skipped" in entry:
                _say(f"   {entry['name']:<16}{entry['spans']:>6}{'—':>6}{'—':>6}"
                     f"{entry['hits_before']:>6} kept{'':>7}   {entry['skipped']}")
                if entry.get("phantom_snares"):
                    _say(f"      · {entry['name']}: dropped "
                         f"{entry['phantom_snares']} snare"
                         f"{'s' if entry['phantom_snares'] != 1 else ''} at the "
                         f"velocity floor — nothing was voted on here, and in an "
                         f"unvoted section that is a phantom six times out of "
                         f"seven. `--phantom-snare-velocity 0` keeps them")
                continue
            _say(f"   {entry['name']:<16}{entry['spans']:>6}{entry['repeats']:>6}"
                 f"{entry['unit_bars']:>5}b{entry['hits_before']:>6} ->"
                 f"{entry['hits_after']:>4}{entry['coverage']:>7.0%}")
            for item in entry.get("stopped", []):
                _say(f"      · {entry['name']} bar "
                     f"{item['bar'] + song.count_in_bars} stops playing at beat "
                     f"{item['beat']:g}, so {item['withheld']} hit"
                     f"{'s' if item['withheld'] != 1 else ''} of the pattern "
                     f"were not stamped over the silence — the band lifted off "
                     f"here. `--stop-beats 0` stamps it anyway")
            for item in entry.get("demoted", []):
                _say(f"      ! {entry['name']} {item['bar'] + song.count_in_bars}."
                     f"{item['beat']:g}: {item['kept']} and "
                     f"{', '.join(item['dropped'])} each qualify on their own "
                     f"but only played together {item['joint_coverage']:.0%} "
                     f"of the time — kept {item['kept']}, dropped "
                     f"{', '.join(item['dropped'])} for a listen")
        _say(f"   {'total':<16}{'':>6}{'':>6}{'':>6}"
             f"{report['hits_before']:>6} ->{report['hits_after']:>4}"
             f"   ({report['untouched']} outside every section, untouched)")

        if args.dry_run:
            _say("   dry run — nothing written.")
            continue
        target = song.drum_midi_path(args.output)
        write_drum_midi(target, performance, drum_map)
        _stamp(song, target, "drums consolidate", [source])
        _say(f"→  {target}")
    _say()
    _say("Stage 6 deliberately removes the fills: a fill is the bar that does not")
    _say("repeat, so no threshold keeps it. Put them back by hand — Stage 7 of")
    _say("docs/drums-rebuild.md. The input variant is untouched, so A/B the two.")
    return 0


def cmd_drums_remap(args: argparse.Namespace) -> int:
    from .midiio import read_drum_midi, write_drum_midi

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    source_map = load_drum_map(args.from_map or song.drum_map, project)
    target_map = load_drum_map(args.to_map, project)
    source = Path(args.file) if args.file else song.drum_midi_path(args.input)
    performance = read_drum_midi(source, source_map)
    performance.timeline = song.timeline()
    target = song.drum_midi_path(f"{args.input}-{target_map.name}")
    write_drum_midi(target, performance, target_map)
    _say(f"{source_map.name} → {target_map.name}: {target}")
    if args.set_default:
        song.drum_map = target_map.name
        save_song(song)
        _say(f"song.yaml now defaults to drum map {target_map.name}")
    return 0


# ── commands: click, reaper, gx100, video ────────────────────────────────
def cmd_click(args: argparse.Namespace) -> int:
    """Render the rehearsal / overdub click for the song proper."""
    from .click import render_click_file

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        bars = args.bars or song.total_bars()
        target = Path(args.out) if args.out else song.path("render", "click.wav")
        render_click_file(
            target, song.timeline(), bars,
            sample_rate=args.sample_rate,
            accent_downbeat=bool(song.click.get("accent_downbeat", True)),
            level_db=args.level,
        )
        if not args.out:
            _stamp(song, target, "click", [])
        _say(f"{song.title}: {bars} bars at {song.bpm:g} BPM -> {target.name} "
             f"(starts at bar 1 — the count-in is the sticks stem)")
    _say()
    _say("for rehearsal and for tracking overdubs onto a finished base. Keep it")
    _say("out of the PA, and never render it into the backing track.")
    return 0


def cmd_countin(args: argparse.Namespace) -> int:
    """Render the drumstick count-in as its own stem."""
    from .audio import load_audio
    from .click import render_sticks_file

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        bars = args.bars or song.count_in_bars
        if bars < 1:
            _say(f"{song.slug}: count_in.bars is {song.count_in_bars}, nothing to render")
            continue

        sample = None
        if args.sample:
            data, _ = load_audio(args.sample, args.sample_rate, channels=1)
            sample = data[:, 0]

        target = Path(args.out) if args.out else song.path("render", "sticks.wav")
        render_sticks_file(
            target, song.timeline(), bars,
            sample_rate=args.sample_rate,
            level_db=args.level,
            sample=sample,
        )
        timeline = song.timeline()
        _say(f"{song.title}: {bars} bar count-in at {song.bpm:g} BPM "
             f"({timeline.count_in_seconds:.2f}s"
             + (f", from {Path(args.sample).name}" if args.sample else ", synthesised")
             + f") -> {target.name}")
    _say()
    _say("this is a separate stem — it sits at 0 on the timeline and the backing")
    _say("track starts where it ends. Nothing was written into the base.")
    return 0


def cmd_reaper_build(args: argparse.Namespace) -> int:
    from .reaper import build_song_script

    project = _project()
    project.reaper_build_dir.mkdir(parents=True, exist_ok=True)
    for song in _songs(project, args.song, args.album, args.all):
        script = build_song_script(
            song,
            sticks_wav=song.path("render", "sticks.wav"),
            click_wav=song.path("render", "click.wav"),
            backing_wav=song.backing_track_path(),
            drum_midi=(song.drum_midi_path(args.midi) if args.midi
                       else song.best_drum_midi()),
            gx100_midi=song.path("midi", "gx100.mid"),
            include_reference=not args.no_reference,
        )
        target = project.reaper_build_dir / f"{song.album}-{song.slug}.rbs"
        script.write(target, header_comment=f"{song.album} / {song.title}")
        _say(f"{song.title}: {target}")
    _say()
    _say("in Reaper: File > New Project, then Actions > ReaScript > "
         "reaper/scripts/rambass_build_song.lua")
    return 0


def cmd_reaper_setlist(args: argparse.Namespace) -> int:
    """Assemble the whole show into one Reaper project."""
    from .reaper import build_setlist_script, plan_show
    from .setlist import Setlist, find_setlist

    project = _project()
    setlist = Setlist.load(find_setlist(project, args.setlist))
    songs = setlist.resolve(project)
    slots = plan_show(songs, gap_seconds=args.gap)

    _say(f"{setlist.name} — {len(songs)} songs")
    _say()
    _say(f"{'#':>3}  {'song':<30} {'start':>8}  {'length':>8}  from      needs")
    _say("-" * 92)
    for slot in slots:
        source = "audio" if slot.measured else "bars?"
        needs = ", ".join(slot.missing) or "-"
        _say(f"{slot.index:>3}  {slot.song.title:<30} "
             f"{_mmss(slot.start):>8}  {_mmss(slot.length):>8}  {source:<8}  {needs}")

    ready = [s for s in slots if not s.missing]
    guessed = [s for s in slots if not s.measured]
    _say()
    _say(f"{len(ready)}/{len(slots)} songs have everything the show needs")
    if guessed:
        _say(f"{len(guessed)} region length(s) came from a guessed bar count, so "
             f"those regions will not match their audio")

    script = build_setlist_script(
        songs, gap_seconds=args.gap, include_video=not args.no_video
    )
    target = project.reaper_build_dir / f"setlist-{setlist.path.stem}.rbs"
    script.write(target, header_comment=f"setlist: {setlist.name}")
    _say()
    _say(f"-> {target}")
    _say("rebuild this whenever the order changes — nothing per-song is touched")
    return 0


def cmd_gx100_midi(args: argparse.Namespace) -> int:
    from .gx100 import load_program_map, write_patch_midi

    project = _project()
    program_map = load_program_map(project)
    for song in _songs(project, args.song, args.album, args.all):
        if not song.patch_changes:
            _say(f"{song.slug}: no gx100.changes in song.yaml — nothing to send")
            continue
        target, events = write_patch_midi(
            song.path("midi", "gx100.mid"), song, program_map, lead_ms=args.lead_ms
        )
        _stamp(song, target, "gx100 midi", [])
        _say(f"{song.title}: {target}")
        for event in events:
            _say(f"   bar {event.bar:>4}  {event.memory:<7} "
                 f"bank {event.bank} PC {event.program:<4} {event.name}")
        _mark(song, "gx100")
    return 0


def cmd_gx100_map(args: argparse.Namespace) -> int:
    from .gx100 import load_program_map

    program_map = load_program_map(_project())
    _say(f"GX-100 program map (RX channel {program_map.channel}, "
         f"sequential default: {program_map.sequential_default})")
    _say("bank  PC   memory")
    for bank, program, memory in program_map.table(limit=args.limit):
        _say(f"{bank:>4} {program:>4}   {memory}")
    if args.limit:
        _say(f"... limited to {args.limit} rows; pass --limit 0 for all")
    return 0


def cmd_gx100_sheet(args: argparse.Namespace) -> int:
    from .gx100 import load_program_map, patch_sheet
    from .setlist import Setlist, find_setlist

    project = _project()
    if args.setlist:
        setlist = Setlist.load(find_setlist(project, args.setlist))
        songs = setlist.resolve(project)
    else:
        songs = [load_song(d) for d in project.song_dirs(args.album)]
    text = patch_sheet(songs, load_program_map(project))
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        _say(f"wrote {args.out}")
    else:
        _say(text)
    return 0


# ── commands: lyrics ─────────────────────────────────────────────────────
def _cue_path(song: Song, explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit)
    found = song.lyrics_path()
    if found is None or found.suffix.lower() == ".md":
        return song.path("lyrics.srt")
    return found


def _load_cues(song: Song) -> tuple[list, str]:
    """Cues for a song plus a label saying where they came from.

    A hand-timed SRT always wins over the bar-cue markdown draft. When both
    exist the markdown is still read, but only for its ``image:`` cues — words
    from the SRT, pictures from the markdown.
    """
    from .lyrics import from_bar_cues, load
    from .reaper import project_length_seconds

    path = song.lyrics_path()
    if path is None:
        raise ProjectError(
            f"{song.slug}: no lyrics file. Write {song.path('lyrics.srt')}, "
            f"import one with `rambass lyrics import`, or draft one with "
            f"`rambass lyrics transcribe`."
        )
    if path.suffix.lower() == ".md":
        cues = from_bar_cues(
            path.read_text(encoding="utf-8"),
            song.timeline(),
            end_seconds=project_length_seconds(song),
        )
    else:
        cues = load(path)
    return cues, path.name


def cmd_lyrics_import(args: argparse.Namespace) -> int:
    from .lyrics import load, problems, save, shift, stats

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    cues = load(args.file)
    if args.shift:
        cues = shift(cues, args.shift)
    target = song.path(f"lyrics{Path(args.file).suffix.lower()}")
    if args.as_srt:
        target = song.path("lyrics.srt")
    save(target, cues, title=song.title)

    _say(f"{song.title}: {len(cues)} cues -> {target}")
    for key, value in stats(cues).items():
        _say(f"   {key:<16} {value}")
    found = problems(cues)
    for problem in found[:10]:
        _say(f"   ! {problem}")
    if len(found) > 10:
        _say(f"   ! ... and {len(found) - 10} more (see `rambass lyrics check`)")
    if song.lyrics_file != target.name:
        song.lyrics_file = target.name
        save_song(song)
        _say(f"   song.yaml now points video.lyrics at {target.name}")
    _mark(song, "video", "wip")
    return 0


def cmd_lyrics_transcribe(args: argparse.Namespace) -> int:
    from .audio import load_audio
    from .lyrics import (
        HEARD_NAME,
        fit_words,
        listen,
        phrases,
        problems,
        save,
        save_heard,
        snap_words,
        stats,
        wrap_lines,
    )

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        source = Path(args.file) if args.file else (
            song.stem_path("vocals") or song.source_path()
        )
        if not source:
            _say(f"{song.slug}: nothing to transcribe — no stems/vocals.* and no source/")
            continue
        from_vocals = song.stem_path("vocals") is not None and not args.file
        written = Path(args.words) if args.words else song.path("lyrics.txt")
        if args.words and not written.is_file():
            raise ProjectError(f"no such file: {written}")
        text = ("" if args.no_words or not written.is_file()
                else written.read_text(encoding="utf-8-sig"))
        prompt = args.prompt
        if not prompt and args.prompt_file:
            prompt = Path(args.prompt_file).read_text(encoding="utf-8")

        _say(f"── {song.title}: transcribing {source.name}"
             + ("" if from_vocals else "  (full mix — separate the vocals first "
                                       "with `rambass stems` for much better results)"))
        words, report = listen(
            source, language=args.language, model=args.model, prompt=prompt, device=args.device,
            progress=lambda part: print(f"   {part * 100:3.0f}%", flush=True),
        )
        samples, rate = load_audio(source, 16000, 1)
        words = snap_words(words, samples[:, 0], rate)
        fit = fit_words(text, words)
        cues = wrap_lines(phrases(fit.words or words, max_chars=args.max_chars,
                                  breaks=fit.breaks), args.max_chars)
        if fit.words:
            rows = [r for r in text.splitlines() if any(c.isalnum() for c in r)]
            _say(f"   the words are the ones in {written.name}; only their times were heard")
            for n in fit.guessed:
                _say(f"   ? not heard, so its time is a guess: {rows[n].strip()}")
            for cue in fit.extra:
                _say(f"   + sung at {cue.start:.0f} s and not in {written.name}: {cue.text}")
        for key, value in report.items():
            _say(f"   {key:<22} {value}")
        target = song.path(args.output)
        save(target, cues, title=song.title)
        _say(f"→  {target}  ({len(cues)} cues)")
        if words and not args.file:     # the times of another file are not this song's
            save_heard(song.path(HEARD_NAME), words,
                       recording=source.relative_to(song.dir).as_posix())
        for key, value in stats(cues).items():
            _say(f"   {key:<16} {value}")
        found = problems(cues)
        if found:
            _say(f"   {len(found)} thing(s) to fix — `rambass lyrics check {song.slug}`")
        _say("   this is a draft: read every line against the audio before rendering")
    return 0


def cmd_lyrics_export(args: argparse.Namespace) -> int:
    from .lyrics import WRITERS, save, shift

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        try:
            cues, origin = _load_cues(song)
        except ProjectError as exc:
            _say(f"{exc}")
            continue
        if args.offset:
            cues = shift(cues, args.offset)
        if args.count_in:
            cues = shift(cues, song.timeline().count_in_seconds)
        for fmt in args.format:
            if fmt not in WRITERS:
                raise ProjectError(f"unknown format {fmt!r}; "
                                   f"known: {', '.join(sorted(WRITERS))}")
            target = Path(args.out) if args.out else song.path("video", f"{song.slug}.{fmt}")
            save(target, cues, title=song.title)
            _say(f"{song.title}: {origin} -> {target}  ({len(cues)} cues)")
    return 0


def cmd_lyrics_check(args: argparse.Namespace) -> int:
    from .lyrics import problems, stats
    from .reaper import project_length_seconds

    project = _project()
    total = 0
    for song in _songs(project, args.song, args.album, args.all):
        try:
            cues, origin = _load_cues(song)
        except ProjectError:
            if args.quiet:
                continue
            _say(f"{song.album}/{song.slug}: no lyrics yet")
            continue
        duration = project_length_seconds(song) if song.bars else None
        found = problems(cues, duration=duration)
        summary = stats(cues)
        _say(f"{song.album}/{song.slug}  ({origin})  "
             f"{summary['cues']} cues, {summary['words']} words, "
             f"{summary['first']}s-{summary['last']}s")
        for problem in found:
            _say(f"   ! {problem}")
        total += len(found)
    if total:
        _say(f"\n{total} problem(s) across all songs")
        return 1
    _say("\nall cue files look sane")
    return 0


def cmd_lyrics_shift(args: argparse.Namespace) -> int:
    from .lyrics import retime, save, shift

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    cues, origin = _load_cues(song)
    if args.seconds:
        cues = shift(cues, args.seconds)
        _say(f"{song.title}: shifted {len(cues)} cues by {args.seconds:+g}s")
    if args.from_bpm and args.to_bpm:
        cues = retime(cues, args.from_bpm, args.to_bpm)
        _say(f"{song.title}: retimed {args.from_bpm:g} -> {args.to_bpm:g} BPM")
    target = _cue_path(song, args.out)
    if origin.endswith(".md") and not args.out:
        raise ProjectError(
            "this song's cues live in lyrics.md, which is anchored to bars — "
            "change the tempo in song.yaml instead of shifting the cues, or pass "
            "--out to write a shifted subtitle file"
        )
    save(target, cues, title=song.title)
    _say(f"→ {target}")
    return 0


def cmd_lyrics_bars(args: argparse.Namespace) -> int:
    """Convert a subtitle file into the bar-anchored markdown format."""
    from .lyrics import to_bar_cues

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    cues, origin = _load_cues(song)
    text = to_bar_cues(cues, song.timeline())
    target = Path(args.out) if args.out else song.path("lyrics.bars.md")
    target.write_text(f"# {song.title}\n\n{text}", encoding="utf-8")
    _say(f"{song.title}: {origin} -> {target}")
    _say("   note: cue times were snapped to the nearest beat — this is lossy, "
         "and is meant for re-timing, not as a round trip")
    return 0


# ── commands: reaper import ──────────────────────────────────────────────
def cmd_reaper_import(args: argparse.Namespace) -> int:
    from .gx100 import load_program_map
    from .reaper import import_into_song, parse_rpp

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    parsed = parse_rpp(text)
    data, notes = import_into_song(
        parsed, song, offset=args.offset, program_map=load_program_map(project)
    )

    _say(f"── {Path(args.file).name} -> {song.album}/{song.slug}")
    for note in notes:
        _say(f"   {note}")
    _say("")
    _say(f"   would set: bpm {data['bpm']:g}, "
         f"{data['time_signature'][0]}/{data['time_signature'][1]}, "
         f"{data['bars']} bars, {len(data['sections'])} sections, "
         f"{len(data['patch_changes'])} patch changes")

    if not args.write:
        _say("")
        _say("   nothing written — re-run with --write to apply this to song.yaml")
        return 0

    song.bpm = data["bpm"]
    song.time_signature = data["time_signature"]
    if data["bars"]:
        song.bars = data["bars"]
    if data["sections"]:
        song.sections = data["sections"]
    if data["patch_changes"] and not args.keep_patches:
        song.patch_changes = data["patch_changes"]
    if data["media"] and not song.source_audio:
        song.source_audio = data["media"][0]
    song.status["analyze"] = "done"
    song.notes = (song.notes + "\n" if song.notes else "") + (
        f"imported from {Path(args.file).name} "
        f"(musical zero at {data['offset']:.3f}s in that project)"
    )
    song.validate()
    save_song(song)
    _say("")
    _say(f"   written to {song.path('song.yaml')}")
    _say("   check the section bars against the audio: the marker positions came "
         "from a project whose musical zero had to be guessed")
    return 0


def _image_cues(song: Song):
    """Image cues, which only the bar-anchored markdown format can express."""
    from .video import parse_lyrics

    markdown = song.path("lyrics.md")
    if not markdown.is_file():
        return []
    return [c for c in parse_lyrics(markdown.read_text(encoding="utf-8")) if c.image]


def cmd_video_ass(args: argparse.Namespace) -> int:
    from .lyrics import format_ass

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        try:
            cues, origin = _load_cues(song)
        except ProjectError as exc:
            _say(f"{exc}")
            continue
        target = song.path("video", f"{song.slug}.ass")
        target.parent.mkdir(parents=True, exist_ok=True)
        card_seconds = _card_seconds(song, args)
        target.write_text(
            format_ass(
                cues, title=song.title,
                card_seconds=card_seconds, card_subtitle=args.subtitle,
            ),
            encoding="utf-8",
        )
        _stamp(song, target, "video ass", [song.path("lyrics.srt")])
        _say(f"{song.title}: {origin} -> {target}  ({len(cues)} cues"
             + (f", title card for {card_seconds:.1f}s" if card_seconds else "")
             + ")")
    return 0


def cmd_video_render(args: argparse.Namespace) -> int:
    from .lyrics import format_ass
    from .reaper import project_length_seconds
    from .video import image_segments, render_video

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        words = song.lyrics_path()
        drafted = (args.draft and (words is None or words.suffix.lower() == ".md")
                   and song.path("lyrics.draft.srt").is_file())
        try:
            if drafted:
                from .lyrics import load

                cues, origin = load(song.path("lyrics.draft.srt")), "lyrics.draft.srt"
            else:
                cues, origin = _load_cues(song)
        except ProjectError as exc:
            _say(f"{exc}")
            continue

        timeline = song.timeline()
        duration = args.duration or max(
            project_length_seconds(song),
            (cues[-1].end + 2.0) if cues else 0.0,
        )

        ass_path = song.path("video", f"{song.slug}.ass")
        ass_path.parent.mkdir(parents=True, exist_ok=True)
        card_seconds = _card_seconds(song, args)
        ass_path.write_text(
            format_ass(
                cues, title=song.title,
                card_seconds=card_seconds, card_subtitle=args.subtitle,
            ),
            encoding="utf-8",
        )

        audio = None
        if args.with_audio:
            for candidate in (song.path("render", f"{song.slug}.wav"), song.source_path()):
                if candidate and Path(candidate).exists():
                    audio = candidate
                    break

        images = image_segments(_image_cues(song), timeline, duration)
        style = {"width": args.width, "height": args.height} if args.width else None
        _say(f"── {song.title}: {len(cues)} cues from {origin}, "
             f"{len(images)} image cues, {duration:.1f}s"
             + (f", title card for {card_seconds:.1f}s" if card_seconds else "")
             + (f", audio from {Path(audio).name}" if audio else ", silent"))
        target = song.path("video", f"{song.slug}{'-draft' if drafted else ''}.mp4")
        if args.plain:
            render_video(
                target, ass_path,
                duration=duration,
                images=images,
                image_dir=song.dir,
                audio=audio,
                style=style,
                crf=args.crf,
            )
        else:
            from . import lookvideo

            if images:
                _say("   the pictures in lyrics.md are left out; --plain shows them")
            lookvideo.render(
                target,
                {"ref": f"{song.dir.parent.name}/{song.dir.name}", "title": song.title,
                 "bpm": song.bpm, "countIn": card_seconds,
                 "lines": [{"start": c.start, "end": c.end, "text": c.text} for c in cues]},
                duration=duration, audio=audio, crf=args.crf,
                width=args.width or 1280, height=args.height or 720, say=_say,
            )
        _say(f"→ {target}")
        if drafted:
            continue                      # a look at it, not the song's video
        _stamp(song, ass_path, "video ass", [song.path("lyrics.srt")])
        _stamp(song, target, "video render", [ass_path])
        _mark(song, "video")
    return 0


def _card_seconds(song: Song, args: argparse.Namespace) -> float:
    """How long the title card holds at the head of a song's own video.

    The count-in, because that is exactly the stretch of video with no lyric on
    it — cues start at bar 1 — and because the show project parks the transport
    at the region start between songs, so this is what is on the projector while
    the band talks. A song with no count-in gets no card in its video; it needs a
    standalone one from `rambass video card`.
    """
    if getattr(args, "no_card", False):
        return 0.0
    return song.timeline().count_in_seconds


def cmd_video_card(args: argparse.Namespace) -> int:
    """Render a standalone title card — the whole screen for a song with no video.

    Two songs in the set are a cappella and can never have a lyric video: there
    is no backing track to time cues against. The Tier C songs have no cues yet
    either. A still title card is what goes on the screen instead, and the show
    project holds it for the length of the region.
    """
    from .reaper import card_path, project_length_seconds
    from .video import card_ass, render_card

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        duration = args.duration or project_length_seconds(song)
        style = {"width": args.width, "height": args.height} if args.width else None

        ass_path = song.path("video", f"{song.slug}-card.ass")
        ass_path.parent.mkdir(parents=True, exist_ok=True)
        ass_path.write_text(
            card_ass(song.title, subtitle=args.subtitle, duration=duration, style=style),
            encoding="utf-8",
        )
        _say(f"{song.title}: {ass_path}")
        if args.ass_only:
            continue

        target = (
            song.path("video", f"{song.slug}-card.mp4") if args.mp4 else card_path(song)
        )
        render_card(
            target, ass_path,
            duration=duration, background=args.background, style=style, crf=args.crf,
        )
        _say(f"→ {target}")
    return 0


def cmd_video_probe(args: argparse.Namespace) -> int:
    """Report which software wrote a video file.

    QuickTime and MP4 files carry the encoder in their metadata, so the question
    "what made this video?" has a definite answer that does not need guessing at
    filenames. Apple tools write ``com.apple.quicktime.software`` and a handler
    of ``Core Media Video``; ffmpeg and anything built on it writes
    ``encoder: Lavf...`` with a ``VideoHandler`` handler; DaVinci Resolve, Adobe
    and Final Cut each stamp their own name.
    """
    from .audio import ffprobe_path, run

    result = run([
        ffprobe_path(), "-v", "error", "-hide_banner",
        "-show_entries",
        "format=format_name,duration,bit_rate:format_tags:stream=index,codec_name,"
        "codec_type,width,height,r_frame_rate:stream_tags",
        "-of", "default=noprint_wrappers=0",
        str(args.file),
    ])
    _say(result.stdout.strip() or "(ffprobe returned nothing)")
    interesting = [
        line for line in result.stdout.splitlines()
        if any(key in line.lower() for key in
               ("encoder", "software", "handler_name", "writing", "creation_time"))
    ]
    if interesting:
        _say("")
        _say("identifying tags:")
        for line in interesting:
            _say(f"   {line.strip()}")
    return 0


def cmd_setlist_show(args: argparse.Namespace) -> int:
    from .setlist import Setlist, find_setlist, running_order

    project = _project()
    setlist = Setlist.load(find_setlist(project, args.setlist))
    songs = setlist.resolve(project)
    text = running_order(setlist, songs, gap_seconds=args.gap)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        _say(f"wrote {args.out}")
    else:
        _say(text)
    return 0


def cmd_setlist_arc(args: argparse.Namespace) -> int:
    """Show a running order's shape and what it gets wrong."""
    from .arrange import review, table
    from .setlist import Setlist, find_setlist

    project = _project()
    setlist = Setlist.load(find_setlist(project, args.setlist))
    songs = setlist.resolve(project)

    _say(f"{setlist.name} — {len(songs)} songs"
         + ("   [already played — reviewed, not judged]" if setlist.historical else ""))
    _say()
    _say(table(songs))
    _say()

    findings = review(songs)
    problems = [f for f in findings if f.severity == "problem"]
    watch = [f for f in findings if f.severity == "watch"]

    if not findings:
        _say("no issues — this order holds up against the usual principles")
        return 0
    for finding in problems:
        _say(f"  !  {finding.where}")
        _say(f"     {finding.what}")
    for finding in watch:
        _say(f"  ?  {finding.where}")
        _say(f"     {finding.what}")
    _say()
    _say(f"{len(problems)} problem(s), {len(watch)} to look at")
    if setlist.historical:
        _say("(a played set — findings are hindsight, not a failing grade)")
        return 0
    return 1 if problems else 0


def cmd_set_status(args: argparse.Namespace) -> int:
    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        song.status[args.stage] = args.state
        save_song(song)
        _say(f"{song.album}/{song.slug}: {args.stage} = {args.state}")
    return 0


def cmd_scope(args: argparse.Namespace) -> int:
    """Cut a song from the show, or put it back."""
    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        if args.state == "out":
            song.excluded = True
            song.exclude_reason = args.reason
            song.status = song.default_status()
            _say(f"cut  {song.album}/{song.slug}"
                 + (f" — {args.reason}" if args.reason else ""))
        else:
            song.excluded = False
            song.exclude_reason = ""
            # Put the stages back to what this kind of song should start from,
            # keeping anything already finished.
            defaults = song.default_status()
            song.status = {
                stage: (song.status.get(stage, "todo")
                        if song.status.get(stage) in ("done", "wip")
                        and defaults[stage] != "n/a"
                        else defaults[stage])
                for stage in defaults
            }
            _say(f"back in the set  {song.album}/{song.slug}")
        save_song(song)
    return 0


def cmd_accompaniment(args: argparse.Namespace) -> int:
    """Set how a song's accompaniment arrives — including 'a-cappella'."""
    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        song.drums_origin = args.origin
        if args.reason:
            note = f"a cappella: {args.reason}" if args.origin == "a-cappella" else args.reason
            if note not in song.notes:
                song.notes = (song.notes + "\n" if song.notes else "") + note
        defaults = song.default_status()
        song.status = {
            stage: (song.status.get(stage, "todo")
                    if defaults[stage] != "n/a" and song.status.get(stage) in ("done", "wip")
                    else defaults[stage])
            for stage in defaults
        }
        song.validate()
        save_song(song)
        applicable = [s for s, v in song.status.items() if v != "n/a"]
        _say(f"{song.album}/{song.slug}: {args.origin} — "
             f"stages that still apply: {', '.join(applicable) or 'none'}")
    return 0


def cmd_patch_add(args: argparse.Namespace) -> int:
    project = _project()
    song = load_song(project.find_song_dir(args.song))
    song.patch_changes = [c for c in song.patch_changes if c.bar != args.bar]
    song.patch_changes.append(PatchChange(bar=args.bar, memory=args.memory, name=args.name))
    song.patch_changes.sort(key=lambda c: c.bar)
    song.validate()
    save_song(song)
    _say(f"{song.title}: bar {args.bar} -> {args.memory.upper()}")
    return 0


def cmd_sections(args: argparse.Namespace) -> int:
    """List the sections and review them. Suggests; never edits."""
    from .midiio import read_drum_midi
    from .reaper import reaper_position
    from .sections import check_sections

    project = _project()
    for song in _songs(project, args.song, args.album, args.all):
        ordered = sorted(song.sections, key=lambda s: s.position)
        _say(f"── {song.title}: {len(ordered)} sections, {song.total_bars()} bars")
        if not ordered:
            _say("   none yet. `rambass section <song> <bar.beat> <name>` adds one.")
            continue

        timeline = song.timeline()
        spans = song.consolidation_spans()
        lengths = {(s.name, s.start_bar, s.start_beat): s for s in spans}
        _say(f"   {'reaper':>8}{'bars':>7}   section")
        for section in ordered:
            span = lengths.get((section.name, section.bar, section.beat))
            length = 0.0
            if span is not None:
                length = (timeline.bar_beat_to_seconds(span.end_bar, span.end_beat)
                          - timeline.bar_beat_to_seconds(span.start_bar, span.start_beat)
                          ) / timeline.bar_length_seconds(section.bar)
            _say(f"   {reaper_position(song, section):>8}{length:>7.2f}   {section.name}")

        performance = None
        path = song.drum_midi_path(args.midi)
        if path.exists():
            performance = read_drum_midi(path, load_drum_map(song.drum_map, project))
            performance.timeline = timeline
        else:
            _say(f"   (no {path.name} — the pattern checks need it)")

        if args.hats and performance is not None:
            from .sections import propose_hats

            _say()
            _say(f"   hi-hat occupancy per section in {path.name} — which slots "
                 f"the part plays in")
            _say("   at least half the bars they could appear in. A "
                 "**proposal**: occupancy cannot")
            _say("   tell a continuous run from a shuffle (Manlio's chorus-1 "
                 "reads 6 of 12 slots")
            _say("   and is a run; chorus-2 reads 9 and is a shuffle), so this "
                 "is for an ear.")
            _say()
            thin = False
            for proposal in propose_hats(song, performance):
                slots = "[" + ",".join(str(s) for s in proposal.slots) + "]"
                declared = (f"  (declares hats: {proposal.declared})"
                            if proposal.declared else "")
                note = f"  ({proposal.note})" if proposal.note else ""
                mark = " ?" if proposal.thin else "  "
                thin = thin or proposal.thin
                _say(f"  {mark}{proposal.section:<16}{slots:<30}"
                     f"{proposal.mask}{note}{declared}")
            if thin:
                _say()
                _say("   ? = too short for consolidate to vote on, so every slot "
                     "is played in one bar")
                _say("     or two and the share says very little. On Manlio these "
                     "are the sections")
                _say("     where the part has *more* than the review pass, not "
                     "less — listen, do not")
                _say("     take the mask.")
            _say()
            _say("   nothing was changed. Put the one you hear in `song.yaml` as")
            _say("   `hats: run`, `hats: shuffle` or the mask, then `rambass "
                 "drums restore`.")

        findings = check_sections(song, performance)
        if not findings:
            _say("   nothing to suggest.")
            continue
        _say()
        for finding in findings:
            _say(f"   {finding}")
        _say()
        _say("   suggestions only — nothing was changed. Sectioning is a musical")
        _say("   judgement; this just says where the drums disagree with the list.")
    return 0


def cmd_section_add(args: argparse.Namespace) -> int:
    from .sections import add_section, to_musical

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    bar, beat = parse_position(args.bar)
    quoted = f"{bar}.{beat:g}"
    bar = to_musical(song, bar, reaper=args.reaper_bar)
    section = add_section(song, bar=bar, beat=beat, name=args.name,
                          backbeat=args.backbeat)
    save_song(song)
    where = f" (Reaper {quoted})" if args.reaper_bar else ""
    timeline = song.timeline()
    _say(f"{song.title}: bar {bar} beat {beat:g}{where} at "
         f"{timeline.audio_time(bar, beat):.2f}s -> {args.name}")
    if section.backbeat:
        _say(f"   backbeat: {section.backbeat}")
    return 0


def cmd_section_remove(args: argparse.Namespace) -> int:
    """Take a section out. The counterpart `section` never had, so the only way
    to undo a mis-typed boundary was to open song.yaml in an editor."""
    from .sections import remove_section, to_musical

    project = _project()
    song = load_song(project.find_song_dir(args.song))
    bar, beat = parse_position(args.bar)
    bar = to_musical(song, bar, reaper=args.reaper_bar)
    gone = remove_section(song, bar=bar, beat=beat)
    save_song(song)
    _say(f"{song.title}: removed {gone.name!r} at bar {bar} beat {beat:g}")
    return 0


# ── the band site ────────────────────────────────────────────────────────
def cmd_remote_login(args: argparse.Namespace) -> int:
    """Store a token made on the site. Never an argument: the shell would remember it."""
    import getpass

    from . import remote

    url = remote.check_url(args.url)
    token = (sys.stdin.readline() if args.token_stdin
             else getpass.getpass(f"Token from {url}: ")).strip()
    if not token:
        raise ProjectError("no token given; make one on the site and paste it here")
    name = remote.Client(url, token).me()
    path = remote.save_login(url, token)
    _say(f"signed in to {url} as {name} (kept in {path})")
    return 0


def _sync_plan(args: argparse.Namespace):
    from . import remote

    project = _project()
    client = remote.Client(*remote.load_login())
    state = remote.State(project, client.url)
    there = client.files()
    only = None
    if args.song:
        on_site = {ref for ref, _path in there}
        only = {ref if ref in on_site else "{0.parent.name}/{0.name}".format(
            project.find_song_dir(ref)) for ref in args.song}
    plan = remote.compare(project, state, there, media=args.media, only=only)
    return remote, project, client, state, plan


def _sync_report(args: argparse.Namespace, plan, todo: list, verb: str, other: str,
                 waiting: list, fix: str) -> None:
    if args.dry_run:
        for item in todo:
            _say(f"  would {verb}  {item.name}  ({item.size / 1e6:.1f} MB)")
    count = f"{len(todo)} file(s) {'to ' + verb if args.dry_run else 'done'}"
    _say(f"{count}, {len(plan.same)} the same"
         + (f", {len(waiting)} waiting for `rambass {other}`" if waiting else ""))
    for item in plan.notes:
        _say(f"  note: {item.name}: {item.why}")
    if plan.conflicts:
        _say(f"{len(plan.conflicts)} conflict(s), nothing was touched:")
        for item in plan.conflicts:
            _say(f"  {item.name}: {item.why}")
        _say(f"  {fix}")
    if not args.media:
        _say("audio, video and pictures were left out; add --media for those")


_CONFLICT_HELP = ("to settle one: `rambass pull --theirs <name>` takes the site's version, "
                  "`rambass push --mine <name>` sends yours")


def cmd_pull(args: argparse.Namespace) -> int:
    remote, project, client, state, plan = _sync_plan(args)
    remote.choose(plan, args.theirs, "pull")
    if not args.dry_run:
        remote.record_same(state, plan)
        late = remote.pull(project, client, state, plan.pull, _say)
        plan.pull = [item for item in plan.pull if item not in late]
        plan.conflicts += late
    _sync_report(args, plan, plan.pull, "get", "push", plan.push, _CONFLICT_HELP)
    return 1 if plan.conflicts else 0


def cmd_push(args: argparse.Namespace) -> int:
    remote, _project_, client, state, plan = _sync_plan(args)
    remote.choose(plan, args.mine, "push")
    if not args.dry_run:
        remote.record_same(state, plan)
        late = remote.push(client, state, plan.push, _say)
        plan.push = [item for item in plan.push if item not in late]
        plan.conflicts += late
    _sync_report(args, plan, plan.push, "send", "pull", plan.pull, _CONFLICT_HELP)
    return 1 if plan.conflicts else 0


def cmd_worker(args: argparse.Namespace) -> int:
    """Do the heavy work the band site asks for, until Ctrl+C (docs/worker.md)."""
    from . import remote
    from .worker import run_worker

    return run_worker(remote.load_login, folder=args.folder, config=_project().config_dir,
                      say=_say, once=args.once, check=args.check, only=args.only)


# ── parser ───────────────────────────────────────────────────────────────
def _add_song_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("song", nargs="*", help="song reference (slug, album/slug or path)")
    parser.add_argument("--album", help="operate on every song in this album")
    parser.add_argument("--all", action="store_true", help="operate on every song")


def _add_serve_args(parser: argparse.ArgumentParser) -> None:
    """The console's flags, shared by `rambass console` and `review serve`."""
    # Imported here, not at module scope: cli.py keeps its imports lazy, and the
    # default must be the one constant rather than a second copy of 8433.
    from .console import DEFAULT_PORT

    # One console per project: `serve` asks an older one on this port to stand
    # down (see console.ConsoleServer). --port is how you deliberately run two.
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help=f"port to serve on (default {DEFAULT_PORT}); a "
                             f"console already on it is replaced")
    parser.add_argument("--setlist", default="gig",
                        help="which running order the dashboard rows follow")
    parser.add_argument("--no-browser", action="store_true",
                        help="do not open a browser tab")
    parser.set_defaults(func=cmd_review_serve)


def _add_card_args(parser: argparse.ArgumentParser) -> None:
    """The title card that fills a lyric video's count-in."""
    parser.add_argument("--subtitle", default="",
                        help="second, smaller line under the title on the card")
    parser.add_argument("--no-card", action="store_true",
                        help="leave the count-in blank instead of showing the title")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rambass",
        description="Backing-track tooling for Ramba S.S. live shows.",
        epilog=EPILOGUE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"rambass {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p = sub.add_parser("doctor", help="check ffmpeg / librosa / demucs are usable")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("list", help="list songs")
    p.add_argument("--album")
    p.add_argument("--all-songs", action="store_true",
                   help="include songs cut from the set")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show", help="show one song's tempo, sections and patch changes")
    _add_song_args(p)
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("status", help="progress board across both albums")
    p.add_argument("--album")
    p.add_argument("--markdown", action="store_true", help="emit a markdown table")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser(
        "console",
        help="open the project console in a browser (= review serve)")
    _add_serve_args(p)

    p = sub.add_parser("check", help="validate every song.yaml")
    p.add_argument("--album")
    p.add_argument("--no-audio-check", action="store_true",
                   help="skip the 'is the source audio present' check")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser(
        "stale",
        help="which derived files are out of date, and why (input, song.yaml, "
             "or the code that made them)",
    )
    _add_song_args(p)
    p.add_argument("--quiet", action="store_true",
                   help="only show what is not current")
    p.set_defaults(func=cmd_stale)

    p = sub.add_parser("new", help="scaffold a new song folder")
    p.add_argument("title")
    p.add_argument("--album", required=True)
    p.add_argument("--slug")
    p.add_argument("--track", type=int, default=0, help="track number (default: next free)")
    p.add_argument("--bpm", type=float, default=120.0)
    p.add_argument("--time-signature", default="4/4")
    p.add_argument("--count-in", type=int, default=2, help="count-in length in bars")
    p.add_argument("--bars", type=int, default=0, help="song length in bars, if known")
    p.add_argument("--drums", default="extracted",
                   choices=("backing-track", "recorded", "extracted", "programmed"))
    p.add_argument("--create-album", action="store_true")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("analyze", help="detect tempo, drift and the first downbeat")
    _add_song_args(p)
    p.add_argument("--file", help="analyse this audio file instead of source/")
    p.add_argument("--write", action="store_true", help="write the tempo into song.yaml")
    p.add_argument("--force", action="store_true",
                   help="overwrite a tempo the manifest already calls settled")
    # Rounding to the nearest half-BPM used to be harmless, because the tempo was
    # only ever a starting point. It is not any more: transcription places every
    # hit against this number, and 0.25 BPM out is a second of slip across a
    # five-minute song. Keep the measured value; round it at the end if you want
    # a tidy click, because everything downstream is anchored to bars.
    p.add_argument("--round-to", type=float, default=0.01,
                   help="BPM rounding (default 0.01; 0 keeps the measured value)")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("stems", help="separate a mix into stems with demucs")
    _add_song_args(p)
    p.add_argument("--model", default="htdemucs_ft")
    p.add_argument("--drums-only", action="store_true",
                   help="two-stem mode: drums + everything else (much faster)")
    p.add_argument("--device", help="cpu, cuda or mps")
    p.add_argument("--shifts", type=int, default=1, help="more shifts = cleaner, slower")
    p.add_argument("--jobs", type=int, default=1)
    p.set_defaults(func=cmd_stems)

    drums = sub.add_parser("drums", help="drum MIDI: transcribe, import, clean, remap")
    drums_sub = drums.add_subparsers(dest="drums_command", metavar="<subcommand>")

    p = drums_sub.add_parser("transcribe", help="drum stem -> MIDI (first pass)")
    _add_song_args(p)
    p.add_argument("--file", help="transcribe this file instead of stems/drums.*")
    p.add_argument("--offset", type=float, default=None,
                   help="seconds to bar 1 beat 1 (default: detect)")
    p.add_argument("--no-cymbals", action="store_true",
                   help="treat every high-band hit as a closed hat")
    p.add_argument("--no-parts", action="store_true",
                   help="ignore stems/parts/ and read the whole drum mix")
    p.add_argument("--no-follow", action="store_true",
                   help="do not correct for how far the take drifted from the "
                        "grid before placing hits (the output is metronomic "
                        "either way — see transcribe.dewander)")
    p.add_argument("--hat-delta", type=float, default=None,
                   help="hi-hat picker sensitivity; lower finds the subtle "
                        "strokes. 0.12 is the default, 0.07 is about as low as "
                        "pays on Tutti in Fila and below that the extra hits "
                        "are noise (see transcribe.bands_with_hat_delta)")
    placing = p.add_mutually_exclusive_group()
    placing.add_argument("--map", action="store_true",
                         help="place the hits through practice/align.yaml for this run, even "
                              "when song.yaml says drums.placement: own")
    placing.add_argument("--no-map", action="store_true",
                         help="place the hits the transcription's own way (bar 1, the wander, "
                              "the nudge) for this run, as drums.placement: own does always")
    p.set_defaults(func=cmd_drums_transcribe)

    p = drums_sub.add_parser(
        "place", help="put what the last transcription heard on the grid again, through "
                      "practice/align.yaml (no listening, no librosa)")
    _add_song_args(p)
    p.set_defaults(func=cmd_drums_place)

    p = drums_sub.add_parser("import", help="import an existing drum MIDI performance")
    p.add_argument("song")
    p.add_argument("file")
    p.add_argument("--channel", type=int, help="only read this MIDI channel (1-16)")
    p.add_argument("--map", help="drum map the file was written with")
    p.add_argument("--retempo", action="store_true",
                   help="re-time onto the manifest's grid instead of the file's")
    p.set_defaults(func=cmd_drums_import)

    p = drums_sub.add_parser("clean", help="de-flam, quantise and shape a drum MIDI")
    _add_song_args(p)
    p.add_argument("--file")
    p.add_argument("--input", default="raw", help="input variant (default: raw)")
    p.add_argument("--output", default="quantized", help="output variant")
    p.add_argument("--subdivision", type=int, default=None,
                   help="grid per beat: 4 = 16ths, 3 = triplet 8ths (shuffle "
                        "feel). Default: drums.subdivision from song.yaml")
    p.add_argument("--cymbal-subdivision", type=int, default=None,
                   help="grid per beat for the crash family, which is never "
                        "snapped as tight as the rest of the kit. Default: "
                        "drums.cymbal_subdivision from song.yaml")
    p.add_argument("--strength", type=float, default=1.0, help="0..1")
    p.add_argument("--swing", type=float, default=0.0, help="0 straight, 0.33 shuffle")
    p.add_argument("--deflam-ms", type=float, default=25.0, help="0 disables de-flam")
    p.add_argument("--tolerance", type=float, default=0.35,
                   help="snap only within this fraction of a grid step "
                        "(0.5 = always snap, default 0.35)")
    p.add_argument("--keep-off-grid", action="store_true",
                   help="leave hits further than --tolerance from the grid where they were "
                        "played (by default every hit is snapped, and the far ones named)")
    p.add_argument("--force-grid", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--humanize", type=float, default=0.0, help="± timing jitter in ms")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--accent-kick", type=int, default=0,
                    help="fixed kick velocity. Once settled by ear, put it in "
                         "song.yaml as drums.accents.kick so a re-run keeps "
                         "it; without either, kick keeps its measured contour")
    p.add_argument("--accent-snare", type=int, default=0,
                    help="fixed snare velocity, same precedence as "
                         "--accent-kick via drums.accents.snare")
    p.add_argument("--downbeat-boost", type=int, default=0,
                    help="velocity added to every hit on beat 1. Default: "
                         "drums.downbeat_boost from song.yaml")
    p.add_argument("--no-voicing", action="store_true",
                   help="ignore the sections' declared backbeat articulation")
    p.add_argument("--backbeat-velocity", type=int, default=None,
                   help="velocity for a declared backbeat articulation. Once "
                        "you have settled it by ear, put it in song.yaml as "
                        "drums.backbeat_velocity so a re-run keeps it; without "
                        "either, the default is the median of what the detector "
                        "already named, which is the only measurement on the "
                        "right instrument (see restore.voice_backbeats)")
    p.set_defaults(func=cmd_drums_clean)

    p = drums_sub.add_parser(
        "consolidate",
        help="Stage 6: replace each section with the pattern its bars agree on",
    )
    _add_song_args(p)
    p.add_argument("--input", default="quantized",
                   help="input variant (default: quantized — vote on the grid)")
    p.add_argument("--output", default="consolidated", help="output variant")
    p.add_argument("--threshold", type=float, default=0.55,
                   help="keep a hit where this share of the repetitions played "
                        "it (default 0.55; docs/drums-rebuild.md argues 0.5-0.6)")
    p.add_argument("--subdivision", type=int, default=None,
                   help="slot grid to vote on; default drums.subdivision")
    p.add_argument("--phantom-snare-velocity", type=int, default=50,
                   help="in a section too short to vote on, drop snares at or "
                        "below this velocity (default 50; 0 keeps them — see "
                        "quantize.PHANTOM_FLOOR_INSTRUMENTS for why it is the "
                        "snare and nothing else)")
    p.add_argument("--stop-beats", type=float, default=1.25,
                   help="do not stamp the pattern over a bar whose own playing "
                        "stops this many beats before its slots run out "
                        "(default 1.25; 0 disables it — see "
                        "ConsolidateSettings.stop_beats for the sweep)")
    p.add_argument("--unit-bars", type=int, default=0,
                   help="repeat length in bars; 0 works out 1 or 2 per section")
    p.add_argument("--dry-run", action="store_true",
                   help="report what it would do and write nothing")
    p.set_defaults(func=cmd_drums_consolidate)

    p = sub.add_parser(
        "align",
        help="map bars to seconds in the original recording, and warp a "
             "reference onto the grid (practice only)",
    )
    _add_song_args(p)
    p.add_argument("--fit", action="store_true",
                   help="find the beats again from the stems (numpy; the drum stem, "
                        "and the band's where the drums are silent)")
    p.add_argument("--warp", action="store_true",
                   help="render practice/no_drums-aligned.wav and "
                        "practice/drums-aligned.wav on the fixed grid, and check the "
                        "drums against the part")
    p.add_argument("--stem", default="",
                   help="warp only this stem (default: the band without drums and "
                        "the original drums, as the site does)")
    p.add_argument("--every-beats", type=int, default=1,
                   help="keep an anchor every N beats when fitting. 1 is per beat and "
                        "is the default because it measurably wins: on Manlio "
                        "the warped backbeats land within 38 ms at p90 against "
                        "58 ms per bar and 107 ms for a single offset")
    p.add_argument("--lam", type=float, default=_DEFAULT_LAM,
                   help="how hard to smooth the warp path (default: "
                        f"{_DEFAULT_LAM:g}). The path no longer runs through "
                        "every anchor, which is what stops the rate stepping "
                        "once a beat: on Manlio the swing falls from "
                        "0.905-1.142 to 0.948-1.095 and the worst step from "
                        "14%% to under 5%%. Higher is smoother and slower to "
                        "follow a real section change; 0 restores the old "
                        "interpolation")
    p.add_argument("--keep-bar-one", action="store_true", default=True,
                   help="keep an existing bar-1 anchor, which may have been "
                        "corrected by ear")
    p.add_argument("--refit-bar-one", dest="keep_bar_one", action="store_false",
                   help="let the fit guess bar 1 as well, at the first strong hit")
    p.add_argument("--force", action="store_true",
                   help="write a fitted map even if it cannot be warped")
    p.add_argument("--unless-edited", action="store_true",
                   help="refuse to re-fit a map that was changed by hand after it "
                        "was measured (what the site's job asks for)")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_align)

    p = drums_sub.add_parser(
        "missing",
        help="Stage 7: list every hit the pipeline removed or never named",
    )
    _add_song_args(p)
    p.add_argument("--before", default="quantized",
                   help="the fuller variant (default: quantized)")
    p.add_argument("--after", default="consolidated",
                   help="the variant to check against it (default: consolidated)")
    p.add_argument("--no-crashes", action="store_true",
                   help="skip the section-boundary crash candidates")
    p.add_argument("--everything", action="store_true",
                   help="include the groove too (hats, kick, snare, side-stick), "
                        "which the vote is supposed to regularise")
    p.add_argument("--propose", action="store_true",
                   help="write the confident crash candidates into "
                        "drums.additions for you to review in the diff")
    p.set_defaults(func=cmd_drums_missing)

    p = drums_sub.add_parser(
        "restore",
        help="Stage 7: reapply drums.additions and drums.removals from song.yaml",
    )
    _add_song_args(p)
    p.add_argument("--input", default="consolidated",
                   help="input variant (default: consolidated)")
    p.add_argument("--output", default="restored", help="output variant")
    p.add_argument("--dry-run", action="store_true",
                   help="report what it would do and write nothing")
    p.set_defaults(func=cmd_drums_restore)

    p = drums_sub.add_parser("remap", help="move a drum MIDI onto another kit's mapping")
    p.add_argument("song")
    p.add_argument("to_map", metavar="to-map")
    p.add_argument("--from-map", dest="from_map")
    p.add_argument("--input", default="quantized")
    p.add_argument("--file")
    p.add_argument("--set-default", action="store_true")
    p.set_defaults(func=cmd_drums_remap)

    review = sub.add_parser(
        "review", help="the project console: rebuilds, notes, A/B review")
    review_sub = review.add_subparsers(dest="review_command")

    p = review_sub.add_parser(
        "rebuild",
        help="run every stale/missing pipeline step for a song, in order",
    )
    p.add_argument("song", nargs="*", help="song reference (slug, album/slug or path)")
    p.add_argument("--album", help="operate on every song in this album")
    p.add_argument("--step", help="run only the step with this name")
    p.add_argument("--force", metavar="ARTIFACT",
                   help="rebuild one edited/unknown artifact anyway "
                        "(a .bak of the file is kept)")
    p.add_argument("--dry-run", action="store_true",
                   help="print the commands and run nothing")
    p.set_defaults(func=cmd_review_rebuild)

    p = review_sub.add_parser(
        "serve", help="start the console (dashboard, stage screens, A/B review)")
    _add_serve_args(p)

    p = review_sub.add_parser(
        "clips", help="cut per-section A/B clips (candidate vs original "
                      "drums, plus the band bed under each when it exists)")
    _add_song_args(p)
    p.add_argument("--candidate",
                   help="the rendered-MIDI wav (default: qa/candidate.wav, "
                        "then render/<slug>.wav)")
    p.set_defaults(func=cmd_review_clips)

    p = review_sub.add_parser(
        "render",
        help="render the drum MIDI through a VST3 instrument (qa/candidate.wav)")
    _add_song_args(p)
    p.add_argument("--plugin",
                   help="the .vst3 bundle, or the folder holding it "
                        "(default: the usual plug-in folders, or RAMBASS_VST3)")
    p.add_argument("--preset",
                   help="a .vstpreset or saved kit state to load instead of the "
                        "one `review kit` saved")
    p.add_argument("--out", help="explicit output path (default qa/candidate.wav)")
    p.add_argument("--sample-rate", type=float, default=44100.0)
    p.add_argument("--tail", type=float, default=4.0,
                   help="seconds to keep rendering after the last hit, so a "
                        "closing crash can ring")
    p.set_defaults(func=cmd_review_render)

    p = review_sub.add_parser(
        "kit",
        help="choose the kit review renders play on, in the plug-in's window")
    p.add_argument("--plugin",
                   help="the .vst3 bundle, or the folder holding it "
                        "(default: the usual plug-in folders, or RAMBASS_VST3)")
    p.set_defaults(func=cmd_review_kit)

    p = review_sub.add_parser(
        "samples",
        help="record each drum of the saved kit for the drum grid on the site")
    p.add_argument("--plugin",
                   help="the .vst3 bundle, or the folder holding it "
                        "(default: the usual plug-in folders, or RAMBASS_VST3)")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--push", action="store_true", help="send them to the site too")
    how.add_argument("--push-only", action="store_true",
                     help="send what was recorded before, recording nothing")
    p.set_defaults(func=cmd_review_samples)

    p = review_sub.add_parser(
        "note", help="log one review note against a bar (qa/review.yaml)")
    p.add_argument("song")
    p.add_argument("bar", help="musical bar.beat (22.3); --reaper-bar converts")
    p.add_argument("comment")
    p.add_argument("--kind", default="other",
                   help="missing-hit | extra-hit | swap-hit | wrong-instrument "
                        "| timing | velocity | other")
    p.add_argument("--instrument", default="",
                   help="canonical name (crash, kick, ...) when the note is "
                        "about one hit; on a swap this is the drum that is "
                        "playing now")
    p.add_argument("--swap-to", default="",
                   help="on --kind swap-hit, the drum it should be. Promotes "
                        "to a removal and an addition at the one position — "
                        "the open hat that should have been a crash")
    p.add_argument("--velocity", type=int, default=0)
    p.add_argument("--reaper-bar", action="store_true",
                   help="the bar is a ruler reading; subtract the count-in")
    p.set_defaults(func=cmd_review_note)

    p = review_sub.add_parser(
        "promote",
        help="turn confident open notes into drums.additions / removals")
    _add_song_args(p)
    p.set_defaults(func=cmd_review_promote)

    p = review_sub.add_parser(
        "demote",
        help="undo a promotion: take the edit back out of song.yaml and "
             "reopen the note")
    p.add_argument("song")
    p.add_argument("bar", help="musical bar.beat (9.3); --reaper-bar converts")
    p.add_argument("--instrument", default="",
                   help="only the note about this drum, when two share a bar")
    p.add_argument("--beat-any", action="store_true",
                   help="every promoted note in the bar, whatever the beat")
    p.add_argument("--reaper-bar", action="store_true",
                   help="the bar is a ruler reading; subtract the count-in")
    p.set_defaults(func=cmd_review_demote)

    p = review_sub.add_parser(
        "status", help="open-note counts per song")
    _add_song_args(p)
    p.set_defaults(func=cmd_review_status)

    p = sub.add_parser(
        "click",
        help="render the rehearsal/overdub click (song only, its own stem)",
    )
    _add_song_args(p)
    p.add_argument("--bars", type=int, default=0, help="override the song length")
    p.add_argument("--out", help="explicit output path")
    p.add_argument("--sample-rate", type=int, default=48000)
    p.add_argument("--level", type=float, default=-9.0, help="click level in dBFS")
    p.set_defaults(func=cmd_click)

    p = sub.add_parser(
        "countin",
        help="render the drumstick count-in as its own stem",
    )
    _add_song_args(p)
    p.add_argument("--out", help="explicit output path")
    p.add_argument("--bars", type=int, default=0, help="override count_in.bars")
    p.add_argument("--level", type=float, default=-8.0, help="stick level in dBFS")
    p.add_argument("--sample",
                   help="use a real recorded stick hit instead of the synth — "
                        "a phone recording of the drummer's own sticks beats any "
                        "synthesised one")
    p.add_argument("--sample-rate", type=int, default=48000)
    p.set_defaults(func=cmd_countin)

    reaper = sub.add_parser("reaper", help="generate Reaper build scripts")
    reaper_sub = reaper.add_subparsers(dest="reaper_command", metavar="<subcommand>")

    p = reaper_sub.add_parser("build", help="one project per song")
    _add_song_args(p)
    p.add_argument("--midi", default=None,
                   help="drum MIDI variant to place; the default is the most "
                        "finished one that exists (restored, else consolidated, "
                        "else quantized)")
    p.add_argument("--no-reference", action="store_true",
                   help="leave out the reference stems and mix")
    p.set_defaults(func=cmd_reaper_build)

    p = reaper_sub.add_parser("import", help="read tempo/markers/patches from an existing .RPP")
    p.add_argument("song")
    p.add_argument("file")
    p.add_argument("--offset", type=float, default=None,
                   help="project time of musical bar 1 (default: first audio item)")
    p.add_argument("--write", action="store_true", help="apply it to song.yaml")
    p.add_argument("--keep-patches", action="store_true",
                   help="do not overwrite existing gx100 changes")
    p.set_defaults(func=cmd_reaper_import)

    p = reaper_sub.add_parser("setlist", help="one project for the whole show")
    p.add_argument("setlist")
    p.add_argument("--gap", type=float, default=4.0, help="seconds between songs")
    p.add_argument("--no-video", action="store_true",
                   help="leave the video track out (e.g. video runs from another machine)")
    p.set_defaults(func=cmd_reaper_setlist)

    gx = sub.add_parser("gx100", help="BOSS GX-100 pedalboard MIDI")
    gx_sub = gx.add_subparsers(dest="gx100_command", metavar="<subcommand>")

    p = gx_sub.add_parser("midi", help="write the patch-change MIDI for a song")
    _add_song_args(p)
    p.add_argument("--lead-ms", type=float, default=120.0,
                   help="send each change this early (default 120)")
    p.set_defaults(func=cmd_gx100_midi)

    p = gx_sub.add_parser("map", help="print the bank/PC -> memory table")
    p.add_argument("--limit", type=int, default=32, help="0 for the full table")
    p.set_defaults(func=cmd_gx100_map)

    p = gx_sub.add_parser("sheet", help="printable patch sheet for the pedalboard")
    p.add_argument("--setlist")
    p.add_argument("--album")
    p.add_argument("--out")
    p.set_defaults(func=cmd_gx100_sheet)

    video = sub.add_parser("video", help="lyric and visual video")
    video_sub = video.add_subparsers(dest="video_command", metavar="<subcommand>")

    p = video_sub.add_parser("ass", help="write the subtitle file only")
    _add_song_args(p)
    _add_card_args(p)
    p.set_defaults(func=cmd_video_ass)

    p = video_sub.add_parser("render", help="render the MP4")
    _add_song_args(p)
    p.add_argument("--plain", action="store_true",
                   help="white words on black (no browser needed), not the song's look")
    p.add_argument("--draft", action="store_true",
                   help="with no lyrics.srt yet, use lyrics.draft.srt; writes <slug>-draft.mp4")
    p.add_argument("--with-audio", action="store_true", help="mux the backing track in")
    p.add_argument("--crf", type=int, default=20)
    p.add_argument("--duration", type=float, default=0.0,
                   help="override the length in seconds")
    p.add_argument("--width", type=int, default=0, help="output width (with --height)")
    p.add_argument("--height", type=int, default=0)
    _add_card_args(p)
    p.set_defaults(func=cmd_video_render)

    p = video_sub.add_parser(
        "card", help="render a still title card for a song with no lyric video")
    _add_song_args(p)
    p.add_argument("--subtitle", default="",
                   help="second, smaller line under the title")
    p.add_argument("--background", help="image behind the text")
    p.add_argument("--duration", type=float, default=0.0,
                   help="seconds (only matters with --mp4)")
    p.add_argument("--mp4", action="store_true",
                   help="a still video instead of a PNG, for a screen that "
                        "will not take an image")
    p.add_argument("--ass-only", action="store_true",
                   help="write the subtitle file and stop — no ffmpeg needed")
    p.add_argument("--crf", type=int, default=20)
    p.add_argument("--width", type=int, default=0, help="output width (with --height)")
    p.add_argument("--height", type=int, default=0)
    p.set_defaults(func=cmd_video_card)

    p = video_sub.add_parser("probe", help="report which software wrote a video file")
    p.add_argument("file")
    p.set_defaults(func=cmd_video_probe)

    lyrics = sub.add_parser("lyrics", help="timed lyric cues: import, transcribe, export")
    lyrics_sub = lyrics.add_subparsers(dest="lyrics_command", metavar="<subcommand>")

    p = lyrics_sub.add_parser("import", help="bring an existing .srt/.vtt/.lrc into a song")
    p.add_argument("song")
    p.add_argument("file")
    p.add_argument("--shift", type=float, default=0.0,
                   help="move every cue by this many seconds on the way in")
    p.add_argument("--as-srt", action="store_true",
                   help="store as lyrics.srt even if the input was another format")
    p.set_defaults(func=cmd_lyrics_import)

    p = lyrics_sub.add_parser("transcribe", help="draft cues from audio with Whisper")
    _add_song_args(p)
    p.add_argument("--file", help="transcribe this file instead of stems/vocals.*")
    p.add_argument("--model", default="medium",
                   help="whisper model: tiny/base/small/medium/large-v3 (default medium)")
    p.add_argument("--language", default="it")
    p.add_argument("--device", default="auto", help="auto, cpu, cuda")
    p.add_argument("--max-chars", type=int, default=42, help="characters per rendered line")
    p.add_argument("--words", metavar="FILE",
                   help="the real words, kept as they are written and only timed "
                        "(default: the song's lyrics.txt when there is one)")
    p.add_argument("--no-words", action="store_true",
                   help="write down what is heard even when there is a lyrics.txt")
    p.add_argument("--prompt", default="",
                   help="a hint for the spelling; it only reaches the first half minute")
    p.add_argument("--prompt-file", help="read the hint from a file")
    p.add_argument("--output", default="lyrics.draft.srt",
                   help="where to write the draft (default lyrics.draft.srt, so it "
                        "cannot clobber a hand-timed lyrics.srt)")
    p.set_defaults(func=cmd_lyrics_transcribe)

    p = lyrics_sub.add_parser("export", help="write cues out as srt/vtt/lrc/ass/txt")
    _add_song_args(p)
    p.add_argument("--format", nargs="+", default=["srt"],
                   help="one or more of: srt vtt lrc ass txt")
    p.add_argument("--out", help="explicit output path (single song, single format)")
    p.add_argument("--offset", type=float, default=0.0, help="shift every cue")
    p.add_argument("--count-in", action="store_true",
                   help="shift by the song's count-in, for cues timed to the album master")
    p.set_defaults(func=cmd_lyrics_export)

    p = lyrics_sub.add_parser("check", help="validate cue timings and line lengths")
    _add_song_args(p)
    p.add_argument("--quiet", action="store_true", help="skip songs with no lyrics yet")
    p.set_defaults(func=cmd_lyrics_check)

    p = lyrics_sub.add_parser("shift", help="move or rescale a song's cues in place")
    p.add_argument("song")
    p.add_argument("seconds", type=float, nargs="?", default=0.0)
    p.add_argument("--from-bpm", type=float, help="rescale from this tempo")
    p.add_argument("--to-bpm", type=float, help="rescale to this tempo")
    p.add_argument("--out", help="write here instead of over the source file")
    p.set_defaults(func=cmd_lyrics_shift)

    p = lyrics_sub.add_parser("bars", help="convert cues to the bar-anchored md format")
    p.add_argument("song")
    p.add_argument("--out")
    p.set_defaults(func=cmd_lyrics_bars)

    p = sub.add_parser("setlist", help="show a setlist running order")
    p.add_argument("setlist")
    p.add_argument("--gap", type=float, default=30.0, help="seconds of talking between songs")
    p.add_argument("--out")
    p.set_defaults(func=cmd_setlist_show)

    p = sub.add_parser(
        "arc",
        help="show a setlist's energy shape and check the order against how set "
             "lists are actually built",
    )
    p.add_argument("setlist")
    p.set_defaults(func=cmd_setlist_arc)

    p = sub.add_parser("pull", help="get what is newer on the band site")
    _add_sync_args(p)
    p.add_argument("--theirs", action="append", default=[], metavar="NAME",
                   help="a file in conflict: take the site's version (a copy of yours is kept "
                        "in .rambass/replaced)")
    p.set_defaults(func=cmd_pull)

    p = sub.add_parser("push", help="send what is newer here to the band site")
    _add_sync_args(p)
    p.add_argument("--mine", action="append", default=[], metavar="NAME",
                   help="a file in conflict: send your version over the site's")
    p.set_defaults(func=cmd_push)

    group = sub.add_parser("remote", help="the band site's address and token")
    group_sub = group.add_subparsers(dest="remote_command", metavar="<subcommand>")
    p = group_sub.add_parser("login", help="store a token made on the site")
    p.add_argument("--url", default="https://live.rambass.com")
    p.add_argument("--token-stdin", action="store_true",
                   help="read the token from standard input instead of asking")
    p.set_defaults(func=cmd_remote_login)

    p = sub.add_parser("worker", help="do the heavy work the band site asks this PC for")
    p.add_argument("--folder", type=Path, default=None,
                   help="where to work (default: a folder of its own, outside the repo)")
    p.add_argument("--check", action="store_true",
                   help="say what this PC can do, and stop")
    p.add_argument("--once", action="store_true", help="do what is waiting now, and stop")
    p.add_argument("--only", nargs="+", metavar="KIND",
                   help="take only this kind of work, like lyrics_draft (docs/worker.md)")
    p.set_defaults(func=cmd_worker)

    p = sub.add_parser("mark", help="set a pipeline stage's status")
    _add_song_args(p)
    p.add_argument("stage", choices=STAGES)
    p.add_argument("state", choices=STATUS_VALUES)
    p.set_defaults(func=cmd_set_status)

    p = sub.add_parser("scope", help="cut a song from the show, or put it back")
    _add_song_args(p)
    p.add_argument("state", choices=("in", "out"))
    p.add_argument("--reason", default="", help="why it was cut")
    p.set_defaults(func=cmd_scope)

    p = sub.add_parser(
        "accompaniment",
        help="set where a song's accompaniment comes from (a-cappella, "
             "backing-track, recorded, extracted, programmed)",
    )
    _add_song_args(p)
    p.add_argument("origin", choices=DRUM_ORIGINS)
    p.add_argument("--reason", default="", help="note to record on the song")
    p.set_defaults(func=cmd_accompaniment)

    p = sub.add_parser("patch", help="add or replace a GX-100 patch change")
    p.add_argument("song")
    p.add_argument("bar", type=int)
    p.add_argument("memory")
    p.add_argument("--name", default="")
    p.set_defaults(func=cmd_patch_add)

    p = sub.add_parser("section", help="add or replace a section marker")
    p.add_argument("song")
    p.add_argument("bar", metavar="POSITION",
                   help="bar, or bar.beat as Reaper writes it (e.g. 22.3)")
    p.add_argument("name")
    p.add_argument("--reaper-bar", action="store_true",
                   help="the bar number as Reaper shows it, which counts the "
                        "count-in bars; this subtracts them")
    p.add_argument("--backbeat", default=None,
                   help="how this section's backbeat is played when no detector "
                        "can settle it (e.g. sidestick); replacing a section "
                        "keeps the existing value unless this is given, and "
                        "--backbeat '' clears it")
    p.set_defaults(func=cmd_section_add)

    p = sub.add_parser("section-rm", help="remove a section marker")
    p.add_argument("song")
    p.add_argument("bar", metavar="POSITION",
                   help="bar, or bar.beat as Reaper writes it (e.g. 22.3)")
    p.add_argument("--reaper-bar", action="store_true",
                   help="the bar number as Reaper shows it, which counts the "
                        "count-in bars; this subtracts them")
    p.set_defaults(func=cmd_section_remove)

    p = sub.add_parser("sections", help="list a song's sections and review them")
    _add_song_args(p)
    p.add_argument("--midi", default="quantized",
                   help="drum variant to review the sections against; the "
                        "pattern checks are skipped if it is missing")
    p.add_argument("--hats", action="store_true",
                   help="also propose a `hats:` pattern per section from the "
                        "part's own hi-hat occupancy (suggests only — it never "
                        "writes to song.yaml)")
    p.set_defaults(func=cmd_sections)

    _remember_group_parsers(parser)
    return parser


def _add_sync_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("song", nargs="*", help="only these songs (default: everything)")
    p.add_argument("--media", action="store_true",
                   help="audio, video and pictures too (off by default: they are big)")
    p.add_argument("--dry-run", action="store_true", help="say what would happen, change nothing")


def _remember_group_parsers(parser: argparse.ArgumentParser) -> None:
    """Let a bare command group print *its own* help instead of the root's.

    `rambass review` used to print the top-level usage, which lists every
    command except the six under `review` -- so the console read as something
    that had not been built. Each group parser records itself, and `main` prints
    the help for the deepest one the arguments actually reached.
    """
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        for group in action.choices.values():
            if any(isinstance(inner, argparse._SubParsersAction)
                   for inner in group._actions):
                group.set_defaults(_group_parser=group)
                _remember_group_parsers(group)


def console_main(argv: list[str] | None = None) -> int:
    """The `rambass-console` executable: `rambass console` with no subcommand.

    The console is what you open at the start of a session, before you know
    which song you are working on -- so it gets a name you can type without
    remembering that it is filed under `review`.
    """
    return main(["console", *(sys.argv[1:] if argv is None else argv)])


def main(argv: list[str] | None = None) -> int:
    # First, before anything can try to print a box-drawing character.
    use_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        getattr(args, "_group_parser", parser).print_help()
        return 1
    try:
        return args.func(args)
    except ProjectError as exc:
        print(f"rambass: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    except BrokenPipeError:
        # Something downstream closed the pipe — `rambass list | head` is the
        # usual case. Point stdout at /dev/null so the interpreter's own flush
        # on exit does not raise a second time, and exit quietly.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except Exception as exc:  # noqa: BLE001 - the CLI must not dump a traceback
        from .audio import AudioError

        if isinstance(exc, (AudioError, FileNotFoundError, ValueError)):
            print(f"rambass: {exc}", file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":
    raise SystemExit(main())
