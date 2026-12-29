"""The project console's data layer: rebuilds, step tables, notes, clips.

Paolo reviews a rebuilt drum part by ear, against the original, section by
section — and everything he needs for that lives in modules that already
exist: :mod:`~rambass.provenance` knows what is out of date and which command
fixes it, :mod:`~rambass.timeline` knows where a bar is, :mod:`~rambass.align`
knows where the same bar is in the breathing original recording, and
:mod:`~rambass.restore` knows how a machine-proposed edit becomes a reviewed
one. This module is the thin layer that turns those into the console's
building blocks; :mod:`~rambass.console` serves them over HTTP.

Everything here is pure or nearly so — plain data in, plain data out — for the
same reason ``quantize.py`` is: it is what makes the console testable without
a browser, ffmpeg or an audio file. See docs/review-ui.md for the scope.
"""

from __future__ import annotations

from dataclasses import dataclass

from .project import ProjectError

# ── rebuilding: what a one-key rebuild may touch ─────────────────────────────
#
# `rambass stale` never rebuilds on its own, and the console does not change
# that judgement — it only packages it. The split below is provenance.py's own
# rule kept intact: `stale` and `missing` are safe to rebuild because nothing
# of a human's is lost; `edited` is a hand edit whose risk runs the OPPOSITE
# way (re-running the step throws the edit away); `unknown` carries no
# provenance at all, so nothing can say whether it is safe. The held set is
# reported, never touched — forcing one through is a separate, per-artifact,
# explicitly confirmed act that writes a .bak first.


def rebuild_selection(entries) -> tuple[list, list]:
    """Split a :func:`~rambass.provenance.stale_report` into (auto, held).

    *auto* is what a rebuild may run, in the report's own pipeline order.
    *held* is what it must only report: hand-edited or unstamped artifacts.
    """
    auto = [e for e in entries if e.state in ("stale", "missing")]
    held = [e for e in entries if e.state in ("edited", "unknown")]
    return auto, held


def run_rebuild(entries, *, runner) -> dict:
    """Run each entry's command via *runner*, stopping at the first failure.

    *runner* takes the command string and returns ``(exit_code, output)``. The
    CLI and the console inject a subprocess runner (the real ``rambass`` CLI, so
    this can never produce a result a human typing the same command would not);
    tests inject a recorder. Trusting the input is deliberate — the selection
    above is the only gate, and callers pass its *auto* side.

    ``outputs`` maps each command to what it printed. The runner used to return
    a bare exit code, which sent every reason a command had to the terminal
    ``rambass console`` was started from — so the browser could say "FAIL" and
    nothing else, and a refusal nobody could read is a refusal nobody can act
    on.
    """
    report: dict = {"ran": 0, "failed": "", "log": [], "outputs": {}}
    for entry in entries:
        report["log"].append(entry.command)
        code, output = runner(entry.command)
        report["outputs"][entry.command] = output
        if code != 0:
            report["failed"] = entry.command
            break
        report["ran"] += 1
    return report


def subprocess_runner(cwd):
    """A runner that executes ``rambass ...`` command lines for real.

    ``sys.executable -m rambass`` rather than a bare ``rambass`` from PATH, so
    the rebuild uses exactly the interpreter and checkout the console runs
    from — a venv mismatch here would rebuild with different code than the
    staleness report reasoned about.

    Output is **teed**, not captured: every line is printed as it arrives *and*
    accumulated for the caller. A plain ``capture_output=True`` would have
    silenced the terminal and held a three-minute separation's progress until it
    finished, so the fix for an unreadable browser would have broken the one
    place that already worked.
    """
    import shlex
    import subprocess
    import sys

    def run(command: str) -> tuple[int, str]:
        words = shlex.split(command)
        if words and words[0] == "rambass":
            words = [sys.executable, "-m", "rambass"] + words[1:]
        lines: list[str] = []
        # stderr onto stdout: a ProjectError is printed to stderr and is exactly
        # the sentence the reader needs, so the two must not be interleaved by
        # separate pipes or read in an order that can deadlock.
        process = subprocess.Popen(
            words, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1)
        assert process.stdout is not None
        with process.stdout as stream:
            for line in stream:
                print(line, end="")
                lines.append(line)
        return process.wait(), "".join(lines)

    return run


# ── the step tables: what each stage screen lists ────────────────────────────
#
# The content is docs/workflow.md's per-song sequence held as data, so the
# console reads the same list the docs describe and the two cannot drift the
# way a hand-copied checklist would. The per-album fork is Paolo's own table
# in workflow.md: Diversamente Giovani collapses to "import the project, fix
# the count-in, do the lyrics", an a-cappella song needs a title card and
# nothing else (CLAUDE.md: that is a finished state, not a to-do), and only
# an extracted song runs the drum pipeline.


@dataclass(frozen=True)
class StepRow:
    """One line of a stage screen.

    *kind* is what the button does: ``run`` is one deterministic command with
    nothing to inspect but its report; ``open`` needs a screen of its own
    (ears, not a report); ``manual`` is a human act the console can only
    describe. *artifact* names the provenance artifact the step produces, so
    the screen can show done-but-stale, or ``""`` when there is none.

    *state* is for the rows :mod:`~rambass.provenance` cannot track, which it
    would otherwise report as ``""`` -- and the console draws ``""`` as the
    same grey dot it uses for a stage that does not apply. So a mix that is
    sitting in ``source/`` looked identical to a stage that will never happen,
    and the analyze row showed a todo dot beside a Run button however settled
    its tempo was, which is what invited the click that overwrote Manlio's
    60.0. A row that can establish its own state says so here, in the
    vocabulary :func:`~rambass.provenance.stale_report` uses (``ok`` /
    ``missing``); ``""`` still means genuinely untracked.
    """

    label: str
    command: str = ""
    kind: str = "run"
    artifact: str = ""
    note: str = ""
    state: str = ""
    #: For ``kind="open"``: the hash route this row opens, and the button's
    #: words. There are two openers now -- the drum review tool and the sections
    #: editor -- so neither the route nor the label can stay written into the one
    #: branch of the page that draws them.
    target: str = ""
    open_label: str = ""


#: The dashboard's drum columns collapse onto one screen: on Tutti in Fila
#: these are not three sit-down sessions but one pass that loops on itself —
#: clean, listen, consolidate, listen, restore, listen again.
DRUM_CLUSTER = ("drums_midi", "quantize", "kit")


def steps_for(song, stage: str) -> list[StepRow]:
    """The checklist for one song's one stage, resolved per album and origin.

    *stage* is a :data:`~rambass.manifest.STAGES` name, or ``"drums"`` for the
    :data:`DRUM_CLUSTER`. An empty list means the stage does not apply — the
    grey ``n/a`` cell, not an empty to-do list.
    """
    origin = song.drums_origin
    slug = song.slug
    if stage in DRUM_CLUSTER:
        stage = "drums"

    if origin == "a-cappella":
        # `reaper.required_artifacts` returns ("screen",) for these: the card
        # is the whole job. Do not add backing-track steps back.
        if stage == "video":
            return [StepRow("Title card", f"rambass video card {slug}",
                            note="the a-cappella songs need a card and nothing else")]
        if stage == "source":
            # No state: optional means optional, and a todo dot here would nag
            # about something CLAUDE.md calls a finished state already.
            return [StepRow("Reference recording in source/", kind="manual",
                            note="optional — for rehearsal only")]
        if stage == "rehearsed":
            return [StepRow("Play it through with the band", kind="manual")]
        return []

    if stage == "source":
        # The file being there *is* the completion test for this step, so it is
        # read off disk rather than from `song.status` -- `rambass mark` is a
        # human's tick, and this one thing the console can check itself.
        return [StepRow("Original mix in source/", kind="manual",
                        state="ok" if song.source_path() else "missing",
                        note="the WAV, not the MP3 — separation quality sets "
                             "the ceiling (drums-rebuild.md Stage 0)")]
    if stage == "analyze":
        # There is no artifact to hash -- the tempo lands in `song.yaml` -- so
        # the manifest's own status is the only record that it is settled.
        return [StepRow("Find the tempo", f"rambass analyze {slug} --write",
                        state=("ok" if song.status.get("analyze") == "done"
                               else "missing"),
                        note="refined against the recording; a bin centre is "
                             "not a measurement")]
    if stage == "stems":
        if origin != "extracted":
            return []
        return [StepRow("Separate drum stem", f"rambass stems {slug} --drums-only",
                        artifact="stems/drums.wav")]
    if stage == "drums":
        if origin != "extracted":
            return []
        return [
            StepRow("Transcribe to MIDI", f"rambass drums transcribe {slug}",
                    artifact="midi/drums-raw.mid"),
            StepRow("Clean: de-flam, quantise, velocities",
                    f"rambass drums clean {slug}",
                    artifact="midi/drums-quantized.mid"),
            # Two jobs, and they were one row: marking a section is a hand
            # edit to song.yaml, consolidating is a derived rebuild off it.
            StepRow("Sections", kind="open", target="sections",
                    open_label="Edit sections",
                    state="ok" if song.sections else "missing",
                    note="the named parts, on Reaper's ruler — identical names "
                         "are pooled into one part by consolidate, so give two "
                         "sections the same name only when you mean that"),
            StepRow("Consolidate", f"rambass drums consolidate {slug}",
                    artifact="midi/drums-consolidated.mid",
                    note="one pattern per section, voted across its "
                         "repetitions — goes stale when the section list "
                         "changes"),
            StepRow("Render a candidate to review",
                    f"rambass review render {slug}",
                    artifact="qa/candidate.wav",
                    note="the drum MIDI through the kit, headless — this is "
                         "what the A/B plays, and it has to be re-run after "
                         "every rebuild"),
            StepRow("Missing hits & restore", f"rambass drums restore {slug}",
                    kind="open", target="review",
                    open_label="Open review tool",
                    artifact="midi/drums-restored.mid",
                    note="needs ears, not a report — opens the review tool"),
            StepRow("Choose kit & drum map", kind="manual",
                    note="audition against the song's character block, then "
                         f"rambass drums remap {slug} <map> --set-default"),
        ]
    if stage == "render":
        if origin == "backing-track":
            return [
                StepRow("Import the band's base", kind="manual",
                        note="the mixed BASE from the album sessions — see "
                             "existing-work.yaml for where it lives"),
                StepRow("Fix the count-in", f"rambass countin {slug}",
                        artifact="render/sticks.wav"),
            ]
        return [
            StepRow("Render the click", f"rambass click {slug}",
                    artifact="render/click.wav"),
            StepRow("Render the count-in sticks", f"rambass countin {slug}",
                    artifact="render/sticks.wav"),
            StepRow("Bounce the base", kind="manual",
                    note="DRUMS MIDI alone, from the BAR 1 marker, never with "
                         "the click (drums-rebuild.md Stage 9)"),
        ]
    if stage == "lyrics":
        # Neither of the first two rows produces a PIPELINE artifact, so
        # provenance has no verdict for either and both read as the same dot
        # for ever -- the Whisper row still showing todo straight after a
        # three-minute run that printed 25 cues and wrote the file. They read
        # their own state off disk, the way `source` does.
        #
        # They are alternatives ("import a hand-timed file ... or draft one
        # below"), so an imported SRT makes the draft row n/a rather than
        # done: it was never run. Only the subtitle formats count as timed
        # cues -- `rambass new` leaves a `lyrics.md` stub in every song
        # directory, so `lyrics_path()` is non-None for a song with no words
        # at all, and trusting it would tick the row for the whole repo.
        hand_timed = any(song.path(name).is_file()
                         for name in ("lyrics.srt", "lyrics.vtt", "lyrics.lrc"))
        drafted = song.path("lyrics.draft.srt").is_file()
        return [
            StepRow("Timed cues in lyrics.srt", kind="manual",
                    state="ok" if hand_timed else "missing",
                    note=f"import a hand-timed file (rambass lyrics import "
                         f"{slug} <file>) or draft one below"),
            StepRow("Draft cues with Whisper",
                    f"rambass lyrics transcribe {slug}",
                    state="ok" if drafted else "" if hand_timed else "missing",
                    note="a draft to correct, not a result"),
            StepRow("Check the cues", f"rambass lyrics check {slug}"),
        ]
    if stage == "video":
        return [
            StepRow("Subtitles", f"rambass video ass {slug}",
                    artifact="video/{slug}.ass",
                    note="proof-read this before rendering"),
            StepRow("Render the MP4", f"rambass video render {slug}",
                    artifact="video/{slug}.mp4"),
        ]
    if stage == "gx100":
        return [StepRow("Patch-change MIDI", f"rambass gx100 midi {slug}",
                        artifact="midi/gx100.mid")]
    if stage == "rehearsed":
        return [StepRow("Play it through on the gig rig", kind="manual")]
    return []


# ── clip spans: where a section is, on both clocks ───────────────────────────
#
# The A/B tool plays the same section from two files that run on different
# clocks. The candidate is the Stage 9 bounce: rendered from the BAR 1 marker,
# so its first sample IS musical zero and a position in it is
# `Timeline.bar_beat_to_seconds` — using `audio_time` here would shift every
# clip by the count-in, CLAUDE.md's two-clocks mistake through a new door. The
# reference is the original recording, which breathes; where a bar sits in it
# is `practice/align.yaml`'s job (`AlignMap.source_at`), the same map the
# practice warp uses, and nothing here re-derives it.
#
# The warp *renders* that map through `align.smooth_anchors` and this does not,
# so the two differ by a few tens of milliseconds at a section start. Left that
# way deliberately: smoothing is numpy, this module is duck-typed precisely to
# stay out of the numpy tier, and a clip cue is a section boundary seconds long
# rather than a hit position. If that ever stops being true, the fix is to pass
# in an already-smoothed map, not to import align here.


@dataclass(frozen=True)
class ClipSpan:
    """One section, addressed on both clocks. Bars are musical, as always."""

    name: str
    start_bar: int
    start_beat: float
    end_bar: int
    end_beat: float
    candidate_start: float      #: seconds into the bar-1-anchored candidate wav
    duration: float             #: seconds of the span on the fixed grid
    reference_start: float      #: seconds into the original recording
    reference_duration: float
    approximate: bool           #: True when the map is a bare offset


def clip_spans(song, align_map) -> list[ClipSpan]:
    """A :class:`ClipSpan` per section (one for the whole part when none).

    *align_map* is anything with ``mode`` and ``source_at`` — normally
    :class:`~rambass.align.AlignMap` from :func:`~rambass.align.load_align`,
    duck-typed so this module stays out of the numpy tier.
    """
    mode = getattr(align_map, "mode", "none")
    if mode == "none":
        raise ProjectError(
            f"{song.slug}: no usable practice/align.yaml, so the reference "
            f"clips cannot be placed in the original recording.\n"
            f"  fit one with:  rambass align {song.slug} --fit")

    timeline = song.timeline()
    end_of_part = ((song.bars or song.total_bars()) + 1, 1.0)
    ordered = sorted(song.sections, key=lambda s: (s.bar, s.beat))
    if not ordered:
        boundaries = [("song", 1, 1.0, *end_of_part)]
    else:
        boundaries = []
        for index, section in enumerate(ordered):
            if index + 1 < len(ordered):
                stop = (ordered[index + 1].bar, ordered[index + 1].beat)
            else:
                stop = end_of_part
            boundaries.append((section.name, section.bar, section.beat, *stop))

    out: list[ClipSpan] = []
    for name, bar, beat, end_bar, end_beat in boundaries:
        start = timeline.bar_beat_to_seconds(bar, beat)
        stop = timeline.bar_beat_to_seconds(end_bar, end_beat)
        source_start = align_map.source_at(start, timeline)
        source_stop = align_map.source_at(stop, timeline)
        out.append(ClipSpan(
            name=name, start_bar=bar, start_beat=beat,
            end_bar=end_bar, end_beat=end_beat,
            candidate_start=start, duration=stop - start,
            reference_start=source_start,
            reference_duration=source_stop - source_start,
            approximate=(mode == "offset"),
        ))
    return out


# ── the notes ledger: qa/review.yaml ─────────────────────────────────────────
#
# A review note is a raw "something might be wrong here" — most turn out to be
# nothing, some become an addition or a removal, a few just get written down.
# It is a sidecar and not a `song.yaml` field on purpose: `drums.additions`
# holds vetted edits that `drums restore` applies blindly, and unreviewed
# chatter does not belong next to those. Musical bars, never Reaper's, for the
# reason CLAUDE.md gives everywhere: a stored ruler number slides the day
# `count_in.bars` changes.

#: `swap-hit` is the pair `wrong-instrument` could never be: right place,
#: wrong drum, *and here is the drum it should be*. Paolo asked for it because
#: it is the commonest correction there is on this material -- an open hat that
#: should be a crash, a crash that should be crash_2 -- and
#: :func:`rambass.restore.apply_edits` already runs removals before additions
#: precisely so that replacement is one edit. `wrong-instrument` stays for the
#: half of it a listener can hear without deciding: this is not that drum, and
#: I do not yet know which one it is.
NOTE_KINDS = ("missing-hit", "extra-hit", "swap-hit", "wrong-instrument",
              "timing", "velocity", "other")
NOTE_STATUSES = ("open", "promoted", "dismissed")


@dataclass
class Note:
    """One thing heard during a review pass, anchored to a musical bar."""

    bar: int
    beat: float = 1.0
    phase: str = "drums"
    section: str = ""
    kind: str = "other"
    instrument: str = ""
    #: On a ``swap-hit``, the drum it should be — ``instrument`` stays the one
    #: that is playing, so the note reads the same way the removal does.
    swap_to: str = ""
    velocity: int = 0
    comment: str = ""
    status: str = "open"
    created: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> Note:
        return cls(
            bar=int(data["bar"]),
            beat=float(data.get("beat", 1.0)),
            phase=str(data.get("phase", "drums")),
            section=str(data.get("section", "")),
            kind=str(data.get("kind", "other")),
            instrument=str(data.get("instrument", "")),
            swap_to=str(data.get("swap_to", "")),
            velocity=int(data.get("velocity", 0) or 0),
            comment=str(data.get("comment", "")),
            status=str(data.get("status", "open")),
            created=str(data.get("created", "")),
        )

    def to_dict(self) -> dict:
        out: dict = {"bar": self.bar}
        if self.beat != 1.0:
            out["beat"] = round(self.beat, 3)
        if self.phase != "drums":
            out["phase"] = self.phase
        if self.section:
            out["section"] = self.section
        out["kind"] = self.kind
        if self.instrument:
            out["instrument"] = self.instrument
        if self.swap_to:
            out["swap_to"] = self.swap_to
        if self.velocity:
            out["velocity"] = self.velocity
        if self.comment:
            out["comment"] = self.comment
        out["status"] = self.status
        if self.created:
            out["created"] = self.created
        return out


def load_review(path) -> tuple[str, list[Note]]:
    """``(version, notes)`` from ``qa/review.yaml``. Missing file: empty ledger."""
    from pathlib import Path

    import yaml

    path = Path(path)
    if not path.is_file():
        return "", []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return (str(data.get("version", "")),
            [Note.from_dict(item) for item in data.get("notes") or []])


def load_done(path) -> list[dict]:
    """Which sections have been listened to, as ``{bar, beat, section, at}``.

    Paolo: *"mark a section as Done so that when I reopen the project I know I
    can skip it"*. It lives here rather than in ``song.yaml`` for the reason the
    notes do: it is a record of what a human did during a review pass, not a
    musical fact about the song, and nothing `drums restore` reads should have
    to step over it.

    Keyed by **position**, never by name. Two sections may share a name
    (CLAUDE.md: identical names are one part), so a name would tick both from
    one listen; and a section that moves is a section whose clips were re-cut,
    which is exactly when the mark should stop following it.
    """
    from pathlib import Path

    import yaml

    path = Path(path)
    if not path.is_file():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = []
    for item in data.get("done") or []:
        out.append({"bar": int(item["bar"]),
                    "beat": float(item.get("beat", 1.0)),
                    "section": str(item.get("section", "")),
                    "at": str(item.get("at", ""))})
    return sorted(out, key=lambda item: (item["bar"], item["beat"]))


def is_done(done, bar: int, beat: float) -> bool:
    """Whether the section starting at *bar*.*beat* is ticked off."""
    return any(item["bar"] == bar and abs(item["beat"] - beat) < 1e-6
               for item in done)


def save_review(path, notes, *, version: str, done=()) -> None:
    from pathlib import Path

    import yaml

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# What a review pass heard, bar by bar. Musical bars (no count-in).\n"
        "# Promote a note into drums.additions / drums.removals with\n"
        "# `rambass review promote` (and back out again with `review\n"
        "# demote`); qa/review.md is this file for reading next to the\n"
        "# Reaper ruler. `done:` is which sections have been listened to,\n"
        "# by position -- two sections can share a name.\n"
    )
    payload = {
        "version": version,
        "notes": [note.to_dict() for note in
                  sorted(notes, key=lambda n: (n.bar, n.beat))],
    }
    # Only when there are any, so a song nobody has stepped through does not
    # carry an empty key explaining itself.
    if done:
        payload["done"] = [dict(item) for item in
                           sorted(done, key=lambda d: (d["bar"], d["beat"]))]
    path.write_text(
        header + yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8")


def review_markdown(title: str, notes, *, count_in_bars: int, done=()) -> str:
    """The ledger for reading next to the ruler — Reaper numbers, made once here.

    Same split as :func:`rambass.restore.checklist`: the stored data is
    musical, the document a human reads beside the ruler adds the count-in at
    the edge and nowhere else.
    """
    lines = [f"# {title} — review notes", ""]
    if done:
        lines += ["**Reviewed** (Reaper bars): " + ", ".join(
            f"{item['section'] or 'section'} "
            f"`{item['bar'] + count_in_bars}.{item['beat']:g}`"
            for item in sorted(done, key=lambda d: (d["bar"], d["beat"]))), ""]
    if not notes:
        lines += ["No notes. Either the part is right, or nobody has listened "
                  "yet — the ledger cannot tell those apart.", ""]
        return "\n".join(lines)
    lines += [f"Bar numbers are **Reaper's** ruler, with the {count_in_bars}-bar "
              f"count-in included.", ""]
    section = None
    marks = {"open": " ", "promoted": "x", "dismissed": "-"}
    for note in sorted(notes, key=lambda n: (n.bar, n.beat)):
        if note.section != section:
            section = note.section
            lines += ["", f"## {section or '(outside every section)'}", ""]
        what = note.instrument or note.kind
        if note.swap_to:
            # Both ends, in the order the edit happens: this one comes out,
            # that one goes in.
            what = f"{note.instrument or '?'} → {note.swap_to}"
        lines.append(
            f"- [{marks.get(note.status, ' ')}] "
            f"`{note.bar + count_in_bars}.{note.beat:g}` **{what}** "
            f"({note.kind}) — {note.comment or 'no comment'}")
    lines.append("")
    return "\n".join(lines)


#: What `promote` will turn into a real edit on its own. The same division as
#: :data:`rambass.restore.PROPOSABLE`: a named hit at a named position is one
#: decision already made; a timing or velocity complaint is a judgement still
#: to make, and stays a human's.
PROMOTABLE = ("missing-hit", "extra-hit", "swap-hit")


def _declared_hit(song, bar: int, beat: float, instrument: str):
    """The ``drums.additions`` entry that puts *instrument* at this position.

    The difference between a hit the transcription found and one this repo
    declares, which is the difference between an edit a removal can make and
    one it cannot. ``None`` when the hit is not ours.
    """
    for addition in song.drum_additions:
        if (addition.bar == bar and abs(addition.beat - beat) < 1e-6
                and addition.instrument == instrument):
            return addition
    return None


def promote_notes(song, notes) -> tuple[int, int]:
    """Turn confident open notes into ``drums.additions`` / ``drums.removals``.

    Machine proposes, ``git diff`` reviews, ``drums restore`` applies —
    :func:`rambass.restore.propose_additions`'s split, applied to the ledger.
    Mutates *song* and the notes' ``status``; the caller saves both. Returns
    ``(promoted, skipped)``.

    A ``swap-hit`` becomes **both**: the drum that is there comes out and the
    drum that should be there goes in, at the one position. That is the shape
    :func:`rambass.restore.apply_edits` was built for — removals run first, so
    the swapped-in hit cannot be deleted by its own swap — and writing it as
    one note rather than two is what lets `promote` tell that it is one
    decision, and `git diff` show it as one.

    **Unless the hit it is about is a declared one.** A removal cannot delete
    a hit that ``drums.additions`` puts there: `apply_edits` applies removals
    to the performance it was handed, and the addition goes in afterwards. So
    a swap of a proposed crash wrote a removal that matched nothing and an
    addition beside it, and the part came out with *both* — which is what Paolo
    hit on Manlio bar 9 beat 4.667, where `drums missing --propose` had put the
    crash in the first place. When an addition already declares the hit, the
    swap **rewrites that declaration** and the removal is not written at all,
    and an ``extra-hit`` **retracts** it. One line moves in the diff instead of
    a removal contradicting an addition three screens up the file.
    """
    from .drummap import CANONICAL

    additions = {(a.bar, round(a.beat, 3), a.instrument)
                 for a in song.drum_additions}
    removals = {(r.bar, round(r.beat, 3), r.instrument)
                for r in song.drum_removals}
    promoted = skipped = 0
    for note in notes:
        key = (note.bar, round(note.beat, 3), note.instrument)
        target = (note.bar, round(note.beat, 3), note.swap_to)
        if (note.status != "open" or note.kind not in PROMOTABLE
                or note.instrument not in CANONICAL):
            skipped += 1
            continue
        if note.kind == "swap-hit":
            # Both ends named, both ends real, and actually a change. Without
            # the target it is a `wrong-instrument` observation and promoting
            # it would mean guessing which drum the listener meant.
            if (note.swap_to not in CANONICAL or note.swap_to == note.instrument
                    or key in removals or target in additions):
                skipped += 1
                continue
            from .manifest import Addition, Removal

            why = note.comment or "promoted from qa/review.yaml"
            declared = _declared_hit(song, note.bar, note.beat, note.instrument)
            if declared is not None:
                # The hit is ours, so move it rather than fighting it: a
                # removal here could never match (see the docstring). The
                # entries are frozen, so this is a replacement in place -- the
                # position and the velocity ride along unchanged.
                from dataclasses import replace

                song.drum_additions = [
                    replace(a, instrument=note.swap_to,
                            note=f"{why} (was {note.instrument})")
                    if a is declared else a
                    for a in song.drum_additions]
                additions.discard(key)
                additions.add(target)
            else:
                song.drum_removals = list(song.drum_removals) + [Removal(
                    bar=note.bar, beat=note.beat, instrument=note.instrument,
                    note=f"{why} (swapped for {note.swap_to})")]
                song.drum_additions = list(song.drum_additions) + [Addition(
                    bar=note.bar, beat=note.beat, instrument=note.swap_to,
                    velocity=note.velocity,
                    note=f"{why} (swapped in for {note.instrument})")]
                removals.add(key)
                additions.add(target)
        elif note.kind == "missing-hit":
            if key in additions:
                skipped += 1
                continue
            from .manifest import Addition

            song.drum_additions = list(song.drum_additions) + [Addition(
                bar=note.bar, beat=note.beat, instrument=note.instrument,
                velocity=note.velocity,
                note=note.comment or "promoted from qa/review.yaml")]
            additions.add(key)
        else:
            if key in removals:
                skipped += 1
                continue
            declared = _declared_hit(song, note.bar, note.beat, note.instrument)
            if declared is not None:
                # You cannot remove a hit you declared -- you retract it.
                song.drum_additions = [a for a in song.drum_additions
                                       if a is not declared]
                additions.discard(key)
            else:
                from .manifest import Removal

                song.drum_removals = list(song.drum_removals) + [Removal(
                    bar=note.bar, beat=note.beat, instrument=note.instrument,
                    note=note.comment or "promoted from qa/review.yaml")]
                removals.add(key)
        note.status = "promoted"
        promoted += 1
    return promoted, skipped


# ── the four sides of one section ────────────────────────────────────────────
#
# Two takes, and under each of them the rest of the band. Paolo: "a switch that
# layers all the other instruments on top ... using the most appropriate version
# (ref aligned or original)". Which bed is appropriate is not a preference, it is
# the clock: a bed under drums on another clock drifts away from them by up to a
# quarter second on Manlio, and a reviewer hearing that flam would file it
# against the programmed part, which is the one thing this screen exists to judge.
#
# **Everything on the grid's clock when the song is warped.** The site stretches
# the original drums with the same map and plan as the band
# (`align.warp_song`), so when `warp_state` says both are current the original
# is `practice/drums-aligned.wav` over `practice/no_drums-aligned.wav`, cut at
# exactly the grid times the new part is cut at. All four sides then start and
# last the same, and switching sides is a pure mute that lands on the same beat.
# On its own clock it did not: within verse-1 of Tutti In Fila the original sat
# up to 380 ms from the same beat of the new part (200 ms on Manlio).
#
# **The unwarped pairing only as the fallback**, for a song with no current warp:
# the original take on the recording's clock with `stems/no_drums.wav`, the
# album mix minus its drums, under it -- never a bed from the other clock.

#: Every side of one section, and the bed that belongs to each take.
SIDES = ("cand", "ref", "cand-band", "ref-band")
BAND_OF = {"cand": "cand-band", "ref": "ref-band"}
#: Whose clock a side is cut on when the song has no current warp: the fallback. A band layer
#: never gets a clock of its own.
CLOCK_OF = {"cand": "cand", "ref": "ref", "cand-band": "cand", "ref-band": "ref"}
#: ... and when it has one: every side on the grid's.
GRID_CLOCK = {side: "cand" for side in SIDES}


def clip_name(span: ClipSpan, side: str, *, warped: bool = False) -> str:
    """A filename for one cut clip: position-sorted, readable, ascii-safe.

    A side that is cut on another clock when the song is warped gets :data:`GRID_MARK` in its
    name, so a cached cut from one clock is never served for the other. A tilde, because a
    section slug cannot contain one and "grid" is a fine name for a section."""
    from .project import slugify

    clock = GRID_MARK if warped and CLOCK_OF.get(side) != "cand" else ""
    return (f"{span.start_bar:03d}-{int(span.start_beat)}-"
            f"{slugify(span.name) or 'span'}{clock}-{side}.wav")


#: In a clip's name: cut on the grid's clock though its side has a clock of its own.
GRID_MARK = "~grid"


def side_of_clip(name: str) -> str | None:
    """Which of :data:`SIDES` cut *name*, or ``None`` if it is not a clip.

    Longest suffix first, or ``-cand-band.wav`` reads as ``-band.wav`` on a
    section called "cand" and the clip gets cut on the wrong clock. The side is
    the file name's last word by construction; the section slug in front of it
    is free to contain any of these words and must not be able to change the
    answer.
    """
    for side in sorted(SIDES, key=len, reverse=True):
        if name.endswith(f"-{side}.wav"):
            return side
    return None


def clip_offsets(span: ClipSpan, side: str, *, warped: bool = False) -> tuple[float, float]:
    """``(start, duration)`` for one side of *span*, on that side's clock: the grid's for every
    side when *warped* (:data:`GRID_CLOCK`), else :data:`CLOCK_OF`'s."""
    if (GRID_CLOCK if warped else CLOCK_OF).get(side, "cand") == "cand":
        return (span.candidate_start, span.duration)
    return (span.reference_start, span.reference_duration)


def cut_clip(source, target, *, start: float, duration: float) -> None:
    """One ffmpeg invocation: *duration* seconds of *source* from *start*.

    Decode-and-trim only — no resampling tricks, no fades. The clip exists to
    be listened to against its twin, and any processing here would be one more
    thing the ear has to discount.
    """
    from pathlib import Path

    from .audio import SOUND_INPUT, ffmpeg_path, run

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    run([ffmpeg_path(), "-v", "error", "-nostdin", "-y",
         "-ss", f"{max(start, 0.0):.3f}", "-t", f"{max(duration, 0.05):.3f}",
         *SOUND_INPUT, "-i", str(source), str(target)])


def candidate_path(song, override=None):
    """Where the rendered-MIDI wav to review lives.

    ``qa/candidate.wav`` first — a review-pass bounce, deliberately not
    ``render/``, which docs/practice-tracks.md reserves for the gig deliverable
    — then the real base if one exists. Raises with instructions otherwise.
    """
    from pathlib import Path

    if override:
        path = Path(override)
        if not path.is_file():
            raise ProjectError(f"--candidate {override}: no such file")
        return path
    for candidate in (song.path("qa", "candidate.wav"),
                      song.path("render", f"{song.slug}.wav")):
        if candidate.is_file():
            return candidate
    raise ProjectError(
        f"{song.slug}: nothing to review — bounce the drum MIDI through the "
        f"kit (EZdrummer, from the BAR 1 marker, no click) to "
        f"qa/candidate.wav, or pass --candidate <wav>")


@dataclass(frozen=True)
class ClipSource:
    """One side's audio source, and what to do when it is not there yet.

    The two sides fail for unrelated reasons: the reference stem is one
    command away, and the candidate is a bounce through the kit in a DAW that
    nothing here can produce. Reporting them together -- one message naming
    both, one error that kills both requests -- is how the reference canvas
    went blank for a `stems/drums.wav` that was already on disk. So each side
    answers for itself, and only the side a command can make carries one.
    """

    side: str
    label: str
    path: object = None
    hint: str = ""
    command: str = ""

    @property
    def available(self) -> bool:
        return self.path is not None

    def to_dict(self) -> dict:
        return {"side": self.side, "label": self.label,
                "available": self.available, "hint": self.hint,
                "command": self.command}


def clip_sources(song, candidate_override=None, *,
                 warped: bool = False) -> dict[str, ClipSource]:
    """Every clip source, resolved independently and without raising.

    *warped* (the song's warp is current, :func:`on_the_grid`): the original is the stretched
    drum stem, with the stretched band under it -- both on the grid's clock.

    The hints are :func:`candidate_path`/:func:`reference_path`/
    :func:`aligned_bed_path`/:func:`recorded_bed_path`'s own messages rather
    than a second wording, so the console and the CLI cannot drift on what to
    do next.
    """
    def resolve(side, label, finder, command=""):
        try:
            return ClipSource(side, label, finder(song), command=command)
        except ProjectError as exc:
            return ClipSource(side, label, hint=str(exc), command=command)

    try:
        candidate = ClipSource("cand", "candidate",
                               candidate_path(song, candidate_override))
    except ProjectError as exc:
        candidate = ClipSource("cand", "candidate", hint=str(exc))
    if warped:
        return {
            "cand": candidate,
            "ref": resolve("ref", "reference, stretched onto the grid", warped_drums_path),
            "cand-band": resolve("cand-band", "band, warped onto the grid", aligned_bed_path),
            "ref-band": resolve("ref-band", "band, warped onto the grid", aligned_bed_path),
        }
    # The original is played on the grid or not at all (Paolo, 2026-12-29, "no fallback
    # anywhere"): on the recording's own clock it sat up to 380 ms from the same beat of the
    # new part, under a button that said "reference".
    off = (f"{song.slug}: the original is not lined up with the grid -- "
           f"rambass align {song.slug} --fit --warp")
    # A stem that is not there is still the thing to say first, with the command that makes it.
    stems = f"rambass stems {song.slug} --drums-only"

    def recorded(side, label, name, finder):
        if song.path("stems", name).is_file():
            return ClipSource(side, label, hint=off)
        return resolve(side, label, finder, stems)

    return {
        "cand": candidate,
        "ref": recorded("ref", "reference", "drums.wav", reference_path),
        # No command on the warped bed, and that is deliberate: the warp is a
        # practice step and practice is kept off the stage screens
        # (`STAGE_OF_STEP`), so the console has nothing whitelisted to run.
        # The hint names the two commands that make it.
        "cand-band": resolve("cand-band", "band, warped onto the grid",
                             aligned_bed_path),
        "ref-band": recorded("ref-band", "band", "no_drums.wav", recorded_bed_path),
    }


def reference_path(song):
    """The original drums to review against: the separated stem."""
    path = song.path("stems", "drums.wav")
    if not path.is_file():
        raise ProjectError(
            f"{song.slug}: no stems/drums.wav to compare against — run "
            f"`rambass stems {song.slug} --drums-only` first")
    return path


def aligned_bed_path(song):
    """The band under the **candidate**: the bed time-warped onto the grid.

    Never ``stems/no_drums.wav`` as a fallback, however tempting a file that is
    already on disk looks. That one is the take as played, and the candidate is
    on the fixed grid: Manlio's own map has the band -88 to +258 ms away from
    it, so the unwarped bed under programmed drums flams by a quarter second by
    the end of the song. Missing is the honest answer; the hint makes it.
    """
    path = song.path("practice", "no_drums-aligned.wav")
    if not path.is_file():
        raise ProjectError(
            f"{song.slug}: no practice/no_drums-aligned.wav to lay under the "
            f"candidate — the album bed has to be warped onto the grid first, "
            f"or it drifts against the click.\n"
            f"  make it with:  rambass align {song.slug} --fit --warp")
    return path


ALIGNED_BED = "practice/no_drums-aligned.wav"
#: The original drums, stretched onto the grid with the same map as the band.
WARPED_DRUMS = "practice/drums-aligned.wav"


def warped_drums_path(song):
    """The **original** drums on the grid's clock: ``stems/drums.wav`` stretched like the bed."""
    path = song.path(*WARPED_DRUMS.split("/"))
    if not path.is_file():
        raise ProjectError(
            f"{song.slug}: no {WARPED_DRUMS} -- the original drums have to be stretched onto "
            f"the grid with the band.\n"
            f"  make it with:  rambass align {song.slug} --warp")
    return path


@dataclass(frozen=True)
class WarpState:
    """Is what plays on the grid's clock the one the song says now?

    ``current``, ``behind`` (it exists but rests on something that moved), ``missing``, or
    ``n/a`` for a song that is never warped.
    """

    state: str
    reasons: tuple[str, ...] = ()


def warp_state(song, artifact: str | None = None) -> WarpState:
    """The warps' own provenance, without the cascade (:func:`provenance.verdict` says why).

    Both of them by default -- the band, and the original drums when there is a drum stem to
    stretch -- since the drums page plays them together on one clock: missing when either is,
    else behind when either is. *artifact* asks about one of them alone.

    Unstamped and changed-since-made both count as behind. A warp holds no hand work -- it is
    a reference, made the same way every time -- so making it again risks nothing, while
    playing one that drifts makes a reviewer file the band's lag against the new drums.
    """
    from .provenance import verdict

    if song.drums_origin in ("a-cappella", "backing-track"):
        return WarpState("n/a")
    if artifact is None:
        wanted = [ALIGNED_BED] + ([WARPED_DRUMS] if song.stem_path("drums") else [])
    else:
        wanted = [artifact]
    states = []
    for name in wanted:
        entry = verdict(song, name)
        if entry is None:
            return WarpState("n/a")
        if entry.state == "missing":
            states.append(("missing", ()))
        elif entry.state == "ok":
            states.append(("current", ()))
        else:
            reasons = tuple(f"{name}: {reason}" if len(wanted) > 1 else reason
                            for reason in entry.reasons)
            states.append(("behind", reasons))
    for state in ("missing", "behind"):
        if any(found == state for found, _ in states):
            return WarpState(state, tuple(r for found, rs in states if found == state
                                          for r in rs))
    return WarpState("current")


def on_the_grid(song) -> bool:
    """Does the original play on the grid's clock? Only with both warps current."""
    return song.stem_path("drums") is not None and warp_state(song).state == "current"


def recorded_bed_path(song):
    """The band under the **reference**: the album mix minus its drums.

    No warping here and none wanted — this bed plays under the original take,
    on the original take's clock, which is the clock it was recorded on.
    """
    path = song.path("stems", "no_drums.wav")
    if not path.is_file():
        raise ProjectError(
            f"{song.slug}: no stems/no_drums.wav to lay under the reference — "
            f"run `rambass stems {song.slug} --drums-only` first (it writes "
            f"the band-minus-drums bed as well as the drum stem)")
    return path


def write_ledger(song, notes, *, version: str = "", done=None) -> None:
    """Persist the ledger both ways: YAML source of truth, markdown for eyes.

    *done* defaults to whatever is already on disk, and that default is the
    important half: this rewrites the whole file, so a note saved after a
    section was ticked would otherwise wipe every tick. One file, two halves,
    and a write to either has to keep the other.
    """
    path = song.path("qa", "review.yaml")
    if done is None:
        done = load_done(path)
    save_review(path, notes,
                version=version or song.drum_midi_path().name, done=done)
    song.path("qa", "review.md").write_text(
        review_markdown(song.title, notes, count_in_bars=song.count_in_bars,
                        done=done),
        encoding="utf-8")


def set_section_done(song, bar: int, beat: float, done: bool) -> list[dict]:
    """Tick a section off, or reopen it. Returns the whole list.

    The section name is looked up from the manifest and stored beside the
    position for readability only -- :func:`is_done` matches on the position,
    so a rename does not lose the mark and a repeated name cannot tick a
    section nobody listened to.
    """
    from datetime import date

    path = song.path("qa", "review.yaml")
    version, notes = load_review(path)
    marks = [item for item in load_done(path)
             if not (item["bar"] == bar and abs(item["beat"] - beat) < 1e-6)]
    if done:
        name = next((section.name for section in song.sections
                     if section.bar == bar and abs(section.beat - beat) < 1e-6),
                    "song" if not song.sections else "")
        marks.append({"bar": bar, "beat": beat, "section": name,
                      "at": date.today().isoformat()})
    marks.sort(key=lambda item: (item["bar"], item["beat"]))
    write_ledger(song, notes, version=version, done=marks)
    return marks


def observation_of(note: Note) -> tuple:
    """What makes two notes the *same* observation: position, kind, drums.

    Deliberately not the comment. Paolo: *"trying to remove the same hit twice
    should not yield a duplication"* -- and two passes over one missing crash
    write two different sentences about it, which is still one missing crash.
    Deliberately not the status either: the ledger holds one entry per thing
    heard, whatever has since been decided about it.
    """
    return (note.bar, round(note.beat, 3), note.phase, note.kind,
            note.instrument, note.swap_to)


def merge_notes(notes) -> tuple[list[Note], int]:
    """Collapse a note that only corrects an earlier one. ``(kept, merged)``.

    Paolo: *"First I have added a tom_mid, then swapped with tom_high, those two
    notes can be replaced with missing-hit tom_high"*. Right — that pair is not
    two observations, it is one observation and a correction to it, and the
    ledger should say what the part needs: one hit, of the drum it ended up
    being. A chain of swaps folds the same way, and swaps of a *transcribed*
    hit fold into a single swap naming where it ended up.

    Order in the file is not the signal: the ledger is sorted by position, so
    two notes at one position keep whatever order they were written in — on
    Manlio the swap came out first. It folds by matching instruments instead.

    **Only when both halves are in the same state.** A promoted ``missing-hit``
    whose swap is still open describes a manifest that says the *old* drum;
    merging then would have the ledger claim the new one was promoted. Once the
    swap is promoted too, :func:`promote_notes` has rewritten that declaration
    in place, so the merged note is exactly what ``song.yaml`` says.

    An ``extra-hit`` is never merged away: "there is a hit here that should not
    be" is its own observation, and folding it would silently drop a decision.
    """
    kept = list(notes)
    merged = 0
    folding = True
    while folding:
        folding = False
        for base in kept:
            if base.kind not in ("missing-hit", "swap-hit"):
                continue
            ends_as = base.swap_to if base.kind == "swap-hit" else base.instrument
            correction = next(
                (one for one in kept
                 if one is not base and one.kind == "swap-hit"
                 and one.bar == base.bar and abs(one.beat - base.beat) < 1e-6
                 and one.phase == base.phase and one.status == base.status
                 and one.instrument == ends_as), None)
            if correction is None:
                continue
            if base.kind == "swap-hit":
                base.swap_to = correction.swap_to
            else:
                base.instrument = correction.swap_to
            if correction.comment and not base.comment:
                base.comment = correction.comment
            kept.remove(correction)
            merged += 1
            folding = True
            break
    return kept, merged


def add_note(song, note: Note) -> list[Note]:
    """Add one note to the song's ledger and rewrite both files.

    The CLI and the console both land here, so a note typed over SSH and a
    note clicked in the browser are indistinguishable on disk. Fills in the
    covering section when the caller left it blank.

    **One observation, one note.** Filing the same thing again is not an
    error and does not add a second entry — it is two clicks in the grid, and
    `promote` would skip the copy as already done while the ledger read as two
    problems. Two things do carry over from the second filing, because both
    are information the ledger did not have: a **dismissed** note comes back
    open (filing it again is asserting it again, and swallowing that leaves a
    chip the eye reads as struck out), and a **comment** fills in where there
    was none. A promoted note stays promoted: its edit is in `song.yaml`
    already, so re-filing it is genuinely a no-op.
    """
    if not note.section:
        from .restore import _section_at

        note.section = _section_at(song.sections, note.bar, note.beat)
    version, notes = load_review(song.path("qa", "review.yaml"))
    same = next((one for one in notes
                 if observation_of(one) == observation_of(note)), None)
    if same is None:
        notes.append(note)
    else:
        if same.status == "dismissed":
            same.status = "open"
        if note.comment and not same.comment:
            same.comment = note.comment
    # And a note that only corrects one already here is folded into it: add a
    # tom_mid, hear it, swap it for a tom_high -- that is one missing hit.
    notes, _ = merge_notes(notes)
    write_ledger(song, notes, version=version)
    return notes


def candidate_state(song) -> dict:
    """Whether ``qa/candidate.wav`` still matches the MIDI it was rendered from.

    The one fact the review screen needs in order not to lie. Promoting a note
    makes ``midi/drums-restored.mid`` stale, and `rambass drums restore` --
    which the Rebuild button runs -- regenerates it; but the candidate is a
    **QA** artifact and deliberately not in :data:`~rambass.provenance.
    PIPELINE`, so nothing rebuilds it. Without this the loop reads as closed
    and is not: promote, rebuild, hear the audio from before the edit, conclude
    the note did nothing.

    Not added to PIPELINE on purpose. It needs the VST3 plugin, so on a machine
    without one every extracted song would report a missing artifact and the
    Rebuild button would fail on a step that is not part of the show -- the same
    argument that keeps the practice pair out of it.
    """
    from .ezrender import kit_path

    candidate = song.path("qa", "candidate.wav")
    midi = song.best_drum_midi()
    state = {"exists": candidate.is_file(), "fresh": False, "why": "",
             "action": "render",
             "command": f"rambass review render {song.slug}"}
    if not state["exists"] or not midi.exists():
        return state
    if candidate.stat().st_mtime < midi.stat().st_mtime:
        state["why"] = (f"{midi.name} is newer than the rendered candidate, so "
                        f"the A/B is playing the part from before it was "
                        f"rebuilt")
        return state
    behind = midi_behind_manifest(song, midi)
    if behind:
        # Rendering again would produce the same audio from the same stale part,
        # so the button has to run the rebuild rather than the render.
        state["why"] = behind.why
        state["action"] = "rebuild"
        state["command"] = behind.command
        return state
    kit = kit_path(song)
    if kit.is_file() and candidate.stat().st_mtime < kit.stat().st_mtime:
        state["why"] = ("the saved kit is newer than the rendered candidate, so "
                        "the A/B is playing another kit")
        return state
    state["fresh"] = True
    return state


def midi_behind_manifest(song, midi):
    """The staleness of the drum MIDI this screen draws and renders from.

    The second half of the same lie, and the one that is invisible: a candidate
    newer than its MIDI is not current if the *MIDI* is behind ``song.yaml``.
    Paolo, on Manlio: *"I have added hihat_open at 58.4.5 and I can see it in
    the instrument grid, however, when I play the candidate that hit is not
    played. There are no warnings about stale content"*. Promote a note and
    re-render without rebuilding and every mtime is in the right order while
    neither file has the addition in it — the grid draws the old part, the
    audio plays the old part, and the screen says the loop is closed.

    ``rambass stale`` has always known (the restore step watches
    ``drums/additions``); this asks it the same question, for the one artifact
    the review screen is about. Only ``stale`` counts — including a cascade,
    which is the point. **Not** ``edited``: a hand-drawn MIDI is intentional and
    a candidate rendered from it is exactly right, so telling somebody to
    rebuild would offer to discard the edit. Not ``missing`` or ``unknown``
    either, for the reason :func:`~rambass.provenance.stale_report` does not
    cascade those: they are not evidence that this audio is out of date.
    """
    from pathlib import Path

    from .provenance import stale_report

    for entry in stale_report(song):
        if Path(entry.artifact).name != midi.name or entry.state != "stale":
            continue
        return _Behind(
            why=(f"{entry.artifact} is stale ({'; '.join(entry.reasons)}), so "
                 f"the grid and the candidate are both the part from before "
                 f"that — rebuild first, then re-render"),
            command=entry.command)
    return None


@dataclass
class _Behind:
    """Why the MIDI is behind, and the command that catches it up."""

    why: str
    command: str


def note_key(note: Note) -> str:
    """A stable identity for one ledger entry, for a client to hand back.

    ``qa/review.yaml`` has no ids and should not grow any: it is a
    hand-editable file, and an id is a thing a human editing it has to
    maintain for no benefit of their own. So identity is the fields somebody
    filed -- two notes at the same bar about different things are two notes --
    and a caller names one by handing this back rather than by an index into a
    list that re-sorts on every write.
    """
    return "|".join([str(note.bar), f"{note.beat:g}", note.kind,
                     note.instrument, note.swap_to, note.comment])


def _one_note(notes, key: str) -> int:
    """The index of the note *key* names, or raise saying it is not there."""
    for index, note in enumerate(notes):
        if note_key(note) == key:
            return index
    raise ProjectError(
        f"no such note in the ledger: {key!r}. It may have been removed "
        f"already, or qa/review.yaml edited by hand since this was read — "
        f"reload the page.")


def remove_note(song, key: str) -> list[Note]:
    """Drop the note *key* names from the ledger. For an entry that should
    never have existed -- the wrong bar, the wrong instrument -- as opposed to
    one that turned out to be nothing, which is what ``dismissed`` is for.

    Refuses a **promoted** note: its edit is in ``song.yaml`` now and
    ``drums restore`` applies that blindly, so dropping the ledger entry would
    leave the addition in place with nothing on record saying where it came
    from. The message names the entry to remove instead.
    """
    version, notes = load_review(song.path("qa", "review.yaml"))
    index = _one_note(notes, key)
    note = notes[index]
    if note.status == "promoted":
        # A swap went to *both* lists, and naming one of them sends the reader
        # off to delete half an edit -- which leaves the part with neither the
        # old drum nor a note saying where the new one came from.
        where = {"extra-hit": "drums.removals",
                 "swap-hit": "drums.removals and drums.additions",
                 }.get(note.kind, "drums.additions")
        raise ProjectError(
            f"{song.slug}: the note at {note.bar}.{note.beat:g} is promoted, so "
            f"its edit is in song.yaml. Removing the note would leave the edit "
            f"behind.\n"
            f"  demote it first:  rambass review demote {song.slug} "
            f"{note.bar}.{note.beat:g}\n"
            f"  or take it out of {where} by hand (bar {note.bar}"
            f"{f', beat {note.beat:g}' if note.beat != 1.0 else ''}"
            f"{f', {note.instrument}' if note.instrument else ''}"
            f"{f' → {note.swap_to}' if note.swap_to else ''}), then "
            f"rebuild.")
    del notes[index]
    write_ledger(song, notes, version=version)
    return notes


def demote_note(song, notes, key: str) -> tuple[Note, int]:
    """Undo one promotion: take the edit back out and reopen the note.

    Paolo: *"ability to demote promoted notes in case I have by mistake
    promoted a wrong one"*. Until this existed, `promote` was a one-way door
    from inside the tool — the chip lost its controls and `remove_note` told
    you to go and edit `song.yaml` by hand, which is the one thing the console
    is for avoiding.

    Matches an edit on **(bar, beat, instrument)**, the same triple `promote`
    keyed on, so a crash somebody added by hand at the same bar is not swept
    up with it. A swap takes both of its edits. An edit that has already gone
    is not an error: it can be gone for a good reason, and refusing then would
    leave the note stuck in `promoted` with nothing behind it, which is the
    state that is actually wrong. Mutates *song* and the note; the caller
    saves both. Returns ``(note, edits_removed)``.
    """
    note = notes[_one_note(notes, key)]
    if note.status != "promoted":
        raise ProjectError(
            f"{song.slug}: the note at {note.bar}.{note.beat:g} is not "
            f"promoted, so there is no edit in song.yaml to take back. "
            f"Dismiss it, or remove it from the ledger.")

    def without(edits, instrument):
        """*edits* minus the one this note put there, and how many went."""
        if not instrument:
            return list(edits), 0
        kept, dropped = [], 0
        for edit in edits:
            if (not dropped and edit.bar == note.bar
                    and abs(edit.beat - note.beat) < 1e-6
                    and edit.instrument == instrument):
                dropped += 1
                continue
            kept.append(edit)
        return kept, dropped

    removed = 0
    if note.kind == "missing-hit":
        song.drum_additions, removed = without(song.drum_additions,
                                               note.instrument)
    elif note.kind == "extra-hit":
        song.drum_removals, removed = without(song.drum_removals,
                                              note.instrument)
        if not removed:
            # Nothing to un-remove, so the promotion retracted a declared hit
            # instead (see promote_notes): put the declaration back, with what
            # the note knows about it.
            from .manifest import Addition

            song.drum_additions = list(song.drum_additions) + [Addition(
                bar=note.bar, beat=note.beat, instrument=note.instrument,
                velocity=note.velocity,
                note="restored by review demote")]
            removed = 1
    elif note.kind == "swap-hit":
        declared = _declared_hit(song, note.bar, note.beat, note.swap_to)
        matching_removal = any(
            r.bar == note.bar and abs(r.beat - note.beat) < 1e-6
            and r.instrument == note.instrument for r in song.drum_removals)
        if declared is not None and not matching_removal:
            # The swap moved one field of one addition; move it back.
            from dataclasses import replace

            song.drum_additions = [
                replace(a, instrument=note.instrument,
                        note="restored by review demote")
                if a is declared else a
                for a in song.drum_additions]
            removed = 1
        else:
            song.drum_removals, took = without(song.drum_removals,
                                               note.instrument)
            removed += took
            song.drum_additions, took = without(song.drum_additions,
                                                note.swap_to)
            removed += took
    note.status = "open"
    return note, removed


def set_note_status(song, key: str, status: str) -> list[Note]:
    """Move one note between :data:`NOTE_STATUSES`. Dismissing is the
    "I listened and it was nothing" record, which :func:`promote_notes` then
    skips because it only ever touches an open note."""
    if status not in NOTE_STATUSES:
        raise ProjectError(
            f"status {status!r}: expected one of {', '.join(NOTE_STATUSES)}")
    version, notes = load_review(song.path("qa", "review.yaml"))
    notes[_one_note(notes, key)].status = status
    write_ledger(song, notes, version=version)
    return notes


def notes_payload(notes) -> list[dict]:
    """The ledger as a client sees it: each note plus the key that names it.

    Not in :meth:`Note.to_dict`, which is the on-disk shape -- the key is
    derived from the fields around it, so writing it into the YAML would be a
    second copy of them to fall out of step.
    """
    return [{**note.to_dict(), "key": note_key(note)} for note in notes]


def rebuild_song(song, *, project_root, dry_run: bool = False,
                 force: str | None = None, step: str | None = None) -> dict:
    """The rebuild, as one code path for the CLI command and the console.

    Runs the auto side of :func:`rebuild_selection` in pipeline order via the
    real ``rambass`` CLI; reports the held side untouched. *force* names one
    held artifact to rebuild anyway — its file is copied to ``.bak`` first,
    because a one-click rebuild must not make overwriting a hand edit easier
    than the terminal already does.
    """
    import shutil

    from .provenance import stale_report

    auto, held = rebuild_selection(stale_report(song))
    if step:
        auto = [e for e in auto if e.step == step]
        # The held side is filtered too. A button that asked for one step and
        # got back the song's whole held list reads as "this is what your click
        # left alone" -- and the one artifact it is *about* is buried in it.
        held = [e for e in held if e.step == step]

    forced = []
    backup_name = ""
    if force:
        match = [e for e in held if e.artifact == force]
        if not match:
            held_names = ", ".join(e.artifact for e in held) or "none"
            raise ProjectError(
                f"--force {force}: not a held (edited/unknown) artifact of "
                f"{song.slug}. Held right now: {held_names}. A stale artifact "
                f"rebuilds without --force.")
        path = song.path(*force.split("/"))
        # Not on a dry run: asking what a force *would* do must not write
        # anything, and the copy used to happen before the run/no-run fork.
        if path.exists() and not dry_run:
            backup = path.with_suffix(path.suffix + ".bak")
            shutil.copy2(path, backup)
            backup_name = backup.name
        forced = match

    todo = auto + forced
    result: dict = {
        "song": song.slug,
        "dry_run": dry_run,
        "commands": [entry.command for entry in todo],
        "ran": 0,
        "failed": "",
        "outputs": {},
        "backup": backup_name,
        "held": [{"artifact": entry.artifact, "state": entry.state,
                  "reasons": entry.reasons}
                 for entry in held if entry not in forced],
    }
    if todo and not dry_run:
        report = run_rebuild(todo, runner=subprocess_runner(project_root))
        result["ran"] = report["ran"]
        result["failed"] = report["failed"]
        result["outputs"] = report["outputs"]
    return result


def promote_rebuild_render(song, *, project_root) -> dict:
    """Promote, rebuild, re-render — the three steps that are always one act.

    Paolo: *"when I make changes in the review tool I generally add/remove/swap
    hits. Then I need to promote them, rebuild and re-render. It's three
    actions that are always in sequence."* They stay available separately,
    because each is the right thing on its own sometimes — promote alone is how
    you read the `git diff` before anything touches the MIDI, rebuild alone is
    for a change that came from somewhere else (a section edit, a
    re-transcription), and re-render alone is for a candidate stale against a
    MIDI nobody needs to rebuild. What was missing is the sequence, which is
    what a review pass runs every single time.

    Order matters in both directions. The promotion is **saved to disk first**,
    because the rebuild runs `rambass drums restore` as a subprocess and that
    reads `song.yaml`: an addition still only in memory would be rebuilt away.
    And the render is **last**, or it renders the part from before the rebuild
    — the exact failure `candidate_state` exists to report.

    Two ways it stops early, both deliberate. A failed rebuild does not go on
    to render: audio that looks current and is not is worse than no audio. And
    a run where nothing was rebuilt and the candidate is already fresh renders
    nothing at all — a quarter of an hour of VST time for a click that changed
    nothing is not a no-op. The report says which happened.
    """
    from .manifest import save_song
    from .provenance import stale_report

    path = song.path("qa", "review.yaml")
    version, notes = load_review(path)
    promoted, skipped = promote_notes(song, notes)
    if promoted:
        notes, _ = merge_notes(notes)
        song.validate()
        save_song(song)
        write_ledger(song, notes, version=version)

    result = dict(rebuild_song(song, project_root=project_root))
    result.update({"promoted": promoted, "skipped": skipped,
                   "notes": notes_payload(notes), "rendered": False, "why": ""})
    if result["failed"]:
        result["why"] = ("the rebuild failed, so nothing was rendered — the "
                         "candidate is still the part from before this")
        return result

    state = candidate_state(song)
    if not result["ran"] and state["fresh"]:
        result["why"] = ("nothing to rebuild and the candidate is already "
                         "current, so there was nothing to render")
        return result

    render = run_step_command(song, state["command"],
                              project_root=project_root,
                              report=stale_report(song))
    result["commands"] = list(result["commands"]) + [state["command"]]
    result["ran"] += render["ran"]
    result["failed"] = render["failed"]
    result["outputs"] = {**result["outputs"], **render["outputs"]}
    result["rendered"] = not render["failed"]
    return result


def runnable_commands(song, report) -> set[str]:
    """Every command this song's own stage screens put a button on.

    The whitelist for :func:`run_step_command`, and it is the screens
    themselves rather than a second list -- so the browser can ask for exactly
    what the console offered it and nothing else, and the two cannot drift.
    """
    return {step["command"]
            for screen in song_screen(song, report)["screens"]
            for step in screen["steps"]
            if step["kind"] == "run" and step["command"]}


def run_step_command(song, command: str, *, project_root, report) -> dict:
    """Run one screen row's command, for the rows staleness does not track.

    `rambass analyze --write`, `lyrics transcribe`, `lyrics check`,
    `video card` and `countin` produce nothing in :data:`~rambass.provenance.
    PIPELINE`, so there is no step for :func:`rebuild_song` to filter on --
    and a button that posts an empty rebuild instead means *the whole chain*,
    which is how clicking "Find the tempo" started a demucs separation.

    There is nothing to gate here (no provenance, so no hand edit to protect);
    the gate is the whitelist, and the report shape matches
    :func:`rebuild_song` so one log renders both.
    """
    if command not in runnable_commands(song, report):
        raise ProjectError(
            f"{command!r} is not a step {song.slug} offers. The console can "
            f"only run what it put a button on.")
    code, output = subprocess_runner(project_root)(command)
    return {"song": song.slug, "dry_run": False, "commands": [command],
            "ran": 0 if code else 1, "failed": command if code else "",
            "outputs": {command: output}, "backup": "", "held": []}


# ── what the console's screens are made of ───────────────────────────────────

#: Which dashboard column each pipeline step reports into. The drum chain's
#: later variants all land on `quantize` — to a viewer they are one fact,
#: "the cleaned MIDI is out of date". The practice pair reports nowhere:
#: practice must never gate the gig, and a stale warp ringing a show column
#: would do exactly that.
STAGE_OF_STEP = {
    "stems": "stems",
    "drums transcribe": "drums_midi",
    "drums clean": "quantize",
    "drums consolidate": "quantize",
    "drums restore": "quantize",
    "click": "render",
    "gx100 midi": "gx100",
    "video ass": "video",
    "video render": "video",
}


def dashboard_row(song, report) -> dict:
    """One dashboard row: the manifest's own status, plus provenance flags.

    Two separate facts per cell on purpose — "is this stage considered
    finished" (`song.status`, what `rambass mark` sets) and "is what's on disk
    provably out of date" (`rambass stale`). Collapsing them into one colour
    would make the dashboard lie in one direction or the other.
    """
    from .manifest import STAGES

    flags: dict = {}
    for entry in report:
        stage = STAGE_OF_STEP.get(entry.step)
        if not stage:
            continue
        cell = flags.setdefault(stage, {"stale": False, "edited": False})
        if entry.state == "stale":
            cell["stale"] = True
        if entry.state == "edited":
            cell["edited"] = True
    done, total = song.progress()
    return {
        "slug": song.slug,
        "album": song.album,
        "title": song.title,
        "origin": song.drums_origin,
        "done": done,
        "total": total,
        "cells": {
            stage: {"status": song.status.get(stage, "todo"),
                    **flags.get(stage, {"stale": False, "edited": False})}
            for stage in STAGES
        },
    }


def song_screen(song, report) -> dict:
    """Everything one song's stage screens need, in display order.

    The drum cluster is one screen (see :data:`DRUM_CLUSTER`); every other
    stage stands alone. Steps that produce a provenance artifact carry its
    current state, so a Run button can read "done, but stale".
    """
    from .manifest import STAGES

    by_artifact = {entry.artifact: entry for entry in report}
    screens = []
    seen_cluster = False
    for stage in STAGES:
        if stage in DRUM_CLUSTER:
            if seen_cluster:
                continue
            seen_cluster = True
            key, title = "drums", "Drums (transcribe, clean, kit)"
        else:
            key, title = stage, stage
        steps = []
        for row in steps_for(song, key):
            artifact = row.artifact.format(slug=song.slug)
            entry = by_artifact.get(artifact)
            # A row can name an artifact that no PIPELINE step produces --
            # `render/sticks.wav` is the one -- so it never gets an entry and
            # used to read as the grey n/a dot for a file sitting on disk next
            # to the click track. Existence is the only fact available for it.
            # Only as a fallback: a tracked artifact's verdict always wins, or
            # a present-but-unprovenanced click would report a confident `ok`.
            state = row.state
            if entry is None and not state and artifact:
                state = "ok" if song.path(*artifact.split("/")).exists() else "missing"
            steps.append({
                "label": row.label, "command": row.command, "kind": row.kind,
                "note": row.note, "artifact": artifact,
                "target": row.target, "open_label": row.open_label,
                # The provenance step name, which is the key `rebuild_song`
                # filters on. Without it a Run button can only say "rebuild",
                # meaning the whole chain -- which is how clicking Run on the
                # click track started a demucs separation.
                "step": entry.step if entry else "",
                "state": entry.state if entry else state,
                "reasons": entry.reasons if entry else [],
            })
        status = (song.status.get(stage, "todo") if key != "drums" else
                  song.status.get("drums_midi", "todo"))
        screens.append({"stage": key, "title": title, "status": status,
                        "steps": steps})

    counts = {"stale": 0, "edited": 0, "missing": 0}
    for entry in report:
        if entry.state in counts:
            counts[entry.state] += 1
    _, notes = load_review(song.path("qa", "review.yaml"))
    return {
        "slug": song.slug,
        "title": song.title,
        "album": song.album,
        "origin": song.drums_origin,
        "screens": screens,
        "counts": counts,
        "open_notes": sum(1 for n in notes if n.status == "open"),
    }


def grid_rows(performance, span: ClipSpan) -> list[dict]:
    """The instrument grid for one span: a row per canonical name with hits.

    This is the toms-and-cymbals visibility Reaper's default drum view does
    not give — one row per *instrument name*, in kit order, straight off the
    MIDI. It shows what the MIDI says, mislabels included: the grid surfaces
    problems, it does not independently verify instrument identity.
    """
    from .drummap import CANONICAL

    timeline = performance.timeline
    lo = span.candidate_start - 1e-9
    hi = span.candidate_start + span.duration - 1e-9
    by_instrument: dict[str, list[dict]] = {}
    for hit in performance.sorted_hits():
        if not lo <= hit.time < hi:
            continue
        bar, beat = timeline.seconds_to_bar_beat(hit.time)
        by_instrument.setdefault(hit.instrument, []).append(
            {"bar": bar, "beat": round(beat, 3), "velocity": hit.velocity})
    order = {name: index for index, name in enumerate(CANONICAL)}
    return [{"instrument": name, "ticks": ticks}
            for name, ticks in sorted(by_instrument.items(),
                                      key=lambda kv: order.get(kv[0], 999))]


def section_performance(performance, span: ClipSpan):
    """The hits inside *span*, shifted so the span starts at zero.

    EZdrummer's browser plays a groove from its own zero; a slice keeping
    absolute song time would import with the whole preceding song as silence.
    """
    from .midiio import DrumPerformance

    lo = span.candidate_start - 1e-9
    hi = span.candidate_start + span.duration - 1e-9
    hits = [hit.moved_to(hit.time - span.candidate_start)
            for hit in performance.hits if lo <= hit.time < hi]
    return DrumPerformance(hits, performance.timeline,
                           f"{performance.name} - {span.name}")
