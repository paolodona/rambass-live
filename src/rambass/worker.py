"""`rambass worker`: this PC does the heavy work live.rambass.com asks for (docs/worker.md).

The site is a small server. Separating a recording, writing out drums, listening for words,
playing a drum part through a plug-in and making a video happen here. This program asks the site
over https whether there is something to do; nothing ever connects in to this PC. It works in a
folder of its own, never in the repo's `songs/`.

`WORKER_KINDS` below is the whole list of what can be asked for. The site names a kind and
parameters out of a fixed set of values, and both ends check them against this table: what runs
is built here, so nothing the site says can become a command.

Core tier: stdlib and the core modules. The heavy packages are only ever loaded by the `rambass`
commands this starts.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar
from uuid import uuid4

from . import remote
from .audio import SOUND_INPUT, AudioError, ffmpeg_path, ffprobe_path, load_audio, run
from .manifest import MANIFEST_NAME, Song, load_song, save_song
from .project import ProjectError
from .provenance import read_stamps
from .remote import Client, RemoteError
from .songfiles import AUDIO, TEXT, path_problem, suffix, valid_ref

T = TypeVar("T")


# ── what can be asked for ────────────────────────────────────────────────
@dataclass(frozen=True)
class Output:
    path: str
    required: bool = True


@dataclass(frozen=True)
class WorkerKind:
    title: str
    #: Said while it runs.
    doing: str
    #: Why this song cannot have it, as a sentence, or "".
    needs: Callable[[Song], str]
    #: The files it is made from, relative to the song folder. Only those that exist.
    inputs: Callable[[Song], list[str]]
    outputs: Callable[[Song, dict], list[Output]]
    #: What comes after `rambass`. Gets the song in the work folder, checked parameters and its ref.
    argv: Callable[[Song, dict, str], list[str]]
    #: The parts of `song.yaml` the result depends on, as `provenance.manifest_hashes` names them.
    fields: tuple[str, ...] = ()
    #: The values each parameter may have; the first is what it is when nobody says.
    params: dict[str, tuple] = field(default_factory=dict)
    #: How many times the tool counts to 100%.
    passes: int = 1


def check_params(kind: str, params: dict[str, Any] | None) -> dict[str, Any]:
    """Every parameter of `kind` with a value out of its list. ValueError for anything else."""
    allowed = WORKER_KINDS[kind].params
    given = dict(params or {})
    if unknown := sorted(set(given) - set(allowed)):
        raise ValueError(f"there is no setting called {unknown[0]}")
    out = {}
    for name, values in allowed.items():
        value = given.get(name, values[0])
        if not any(type(value) is type(v) and value == v for v in values):
            raise ValueError(f"{name} cannot be that")
        out[name] = value
    return out


def _there(song: Song, *paths: Path | None) -> list[str]:
    """Those of `paths` that are files of this song, as the site names them."""
    out = []
    for path in paths:
        if path is None or not path.is_file():
            continue
        if not path.resolve().is_relative_to(song.dir.resolve()):
            continue
        name = path.relative_to(song.dir).as_posix()
        if path_problem("a/b", name) is None:
            out.append(name)
    return list(dict.fromkeys(out))


def own_drums(song: Song) -> str:
    if song.drums_origin in ("backing-track", "a-cappella"):
        return "This song's drums are finished already, so there is nothing to work out."
    return ""


def _stems_needs(song: Song) -> str:
    return "" if song.source_path() else "Upload a recording of the song first."


def _stems_outputs(_song: Song, params: dict) -> list[Output]:
    names = (("drums", "no_drums") if params["only_drums"]
             else ("drums", "bass", "other", "vocals"))
    return [Output(f"stems/{name}.wav") for name in names]


def _transcribe_needs(song: Song) -> str:
    return own_drums(song) or ("" if song.stem_path("drums") else
                                "Split the recording into instruments first.")


def _fit_needs(song: Song) -> str:
    """Finding the beats listens to the drums on their own; `align --fit` falls back to the whole
    recording, but a beat tracker on the mix is what the stem exists to avoid."""
    return own_drums(song) or ("" if song.stem_path("drums") else
                                "Split the recording into instruments first.")


def _part_stems(song: Song) -> list[Path]:
    return sorted(p for p in song.path("stems", "parts").glob("*")
                  if p.suffix.lower() in (".wav", ".flac", ".mp3"))


def _render_needs(song: Song) -> str:
    if song.drums_origin in ("backing-track", "a-cappella"):
        return own_drums(song)
    return "" if song.best_drum_midi().is_file() else "There is no drum part to play yet."


def _draft_needs(song: Song) -> str:
    return "" if song.stem_path("vocals") or song.source_path() else \
        "Upload a recording of the song first."


def _words(song: Song) -> Path:
    return song.path("lyrics.txt")


def _draft_argv(song: Song, params: dict, ref: str) -> list[str]:
    # The real words, when somebody typed them, make the draft spell them the band's way.
    words = ["--prompt-file", str(_words(song))] if _words(song).is_file() else []
    return ["lyrics", "transcribe", ref, "--model", params["model"], *words]


def _video_needs(song: Song) -> str:
    if song.drums_origin == "a-cappella":
        return "This song only needs a title card."
    from .pieces import LEFTOVERS, _cues, wordless

    if wordless(song):
        return "This song only needs a title card."
    path = song.lyrics_path()
    cues, broken = _cues(song, path) if path else ([], "")
    if broken:
        return "The lyrics cannot be read. Open them and fix them first."
    if not cues:
        return "Write and time the lyrics first."
    if any(line.strip().lower() in LEFTOVERS for cue in cues for line in cue.lines):
        return "The lyrics still have example lines in them. Put in the real words first."
    return ""


def _pictures(song: Song) -> list[Path]:
    from .video import parse_lyrics

    path = song.path("lyrics.md")
    try:
        cues = parse_lyrics(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    return [song.path(cue.image) for cue in cues if cue.image]


WORKER_KINDS: dict[str, WorkerKind] = {
    "stems": WorkerKind(
        title="Split the recording into instruments",
        doing="Splitting the recording into instruments",
        needs=_stems_needs,
        inputs=lambda song: _there(song, song.source_path()),
        outputs=_stems_outputs,
        argv=lambda _song, params, ref: ["stems", ref,
                                         *(["--drums-only"] if params["only_drums"] else [])],
        fields=("source/audio",),
        params={"only_drums": (False, True)},
        passes=4,  # htdemucs_ft is four models, one after the other
    ),
    "drums_transcribe": WorkerKind(
        title="Write out the drums from the recording",
        doing="Writing out the drums from the recording",
        needs=_transcribe_needs,
        inputs=lambda song: _there(song, song.stem_path("drums"), *_part_stems(song),
                                   song.path("practice", "align.yaml")),
        outputs=lambda _song, _params: [Output("midi/drums-raw.mid"),
                                        Output("practice/align.yaml", required=False)],
        argv=lambda _song, _params, ref: ["drums", "transcribe", ref],
        fields=("tempo", "count_in", "bars", "drums/origin", "drums/map", "drums/subdivision"),
    ),
    # The beats of the recording, so the site can line the band up with the click (it does that
    # part itself: hosted/align_jobs.py). Bar 1 is kept, so the drum transcription, which reads
    # only that anchor, is not moved by it; a map moved by hand is left alone unless asked.
    "align_fit": WorkerKind(
        title="Find the beats in the recording",
        doing="Finding the beats in the recording",
        needs=_fit_needs,
        inputs=lambda song: _there(song, song.stem_path("drums"),
                                   song.path("practice", "align.yaml")),
        outputs=lambda _song, _params: [Output("practice/align.yaml")],
        argv=lambda _song, params, ref: ["align", ref, "--fit",
                                         *([] if params["replace"] else ["--unless-edited"])],
        fields=("tempo", "bars"),
        params={"replace": (False, True)},
    ),
    "drums_render": WorkerKind(
        title="Play the drum part so it can be heard",
        doing="Playing the drum part through the drum kit",
        needs=_render_needs,
        inputs=lambda song: _there(song, song.best_drum_midi()),
        outputs=lambda _song, _params: [Output("qa/candidate.wav")],
        argv=lambda _song, _params, ref: ["review", "render", ref],
    ),
    "lyrics_draft": WorkerKind(
        title="Write a first draft of the words",
        doing="Listening for the words",
        needs=_draft_needs,
        inputs=lambda song: _there(song, song.stem_path("vocals") or song.source_path(),
                                   _words(song)),
        outputs=lambda _song, _params: [Output("lyrics.draft.srt")],
        argv=_draft_argv,
        params={"model": ("medium", "small", "large-v3")},
    ),
    "video": WorkerKind(
        title="Make the video",
        doing="Making the video from the lyrics",
        needs=_video_needs,
        inputs=lambda song: _there(song, song.lyrics_path(), song.path("lyrics.md"),
                                   *_pictures(song)),
        outputs=lambda song, _params: [Output(f"video/{song.slug}.mp4"),
                                       Output(f"video/{song.slug}.ass")],
        argv=lambda _song, _params, ref: ["video", "render", ref],
        fields=("title", "slug", "bars", "sections", "video", "tempo", "count_in"),
    ),
}


# ── what this PC can do ──────────────────────────────────────────────────
NO_FFMPEG = "The program that reads recordings (ffmpeg) is missing on Paolo's computer."
SILENT = ("The drum kit program on Paolo's computer plays nothing. Its licence has probably run "
          "out.")
#: Under this peak a render is silence: -60 dB, where a real drum hit is over -20.
SILENCE = 0.001
PROBE_S = 180


def _has(*modules: str) -> bool:
    return any(importlib.util.find_spec(m) is not None for m in modules)


def abilities(folder: Path, config: Path | None = None,
              probe: Callable[[Path, Path | None], str] | None = None) -> dict[str, str]:
    """`{kind: ""}` for what works here and `{kind: "why not"}` for the rest, in words for the
    band. The drum plug-in is asked to play a bar: it loads happily with its licence expired."""
    try:
        ffmpeg_path()
        ffmpeg = ""
    except AudioError:
        ffmpeg = NO_FFMPEG
    missing = "The {} is not installed on Paolo's computer."
    return {
        "stems": ffmpeg or ("" if _has("demucs") else missing.format("program that splits "
                                                                     "recordings")),
        "drums_transcribe": ffmpeg or ("" if _has("librosa") else missing.format(
            "program that writes out drums")),
        "align_fit": ffmpeg or ("" if _has("librosa") else missing.format(
            "program that finds the beats")),
        "drums_render": (probe or play_a_bar)(folder, config),
        "lyrics_draft": ffmpeg or ("" if _has("faster_whisper", "whisper") else missing.format(
            "program that listens for words")),
        "video": ffmpeg,
    }


def play_a_bar(folder: Path, config: Path | None = None) -> str:
    """Render one bar through the plug-in, the way a job would: "" or why it cannot."""
    from .drummap import load_drum_map
    from .ezrender import locate_plugin
    from .midiio import DrumPerformance, Hit, write_drum_midi

    if not _has("pedalboard"):
        return "The program that plays the drum kit is not installed on Paolo's computer."
    try:
        locate_plugin()
    except AudioError:
        return "There is no drum kit program on Paolo's computer."
    root = _fresh(folder / "check", config)
    song = Song(directory=root / "songs" / "a" / "01-check", slug="check", title="Check",
                album="a", bars=1)
    save_song(song, song.dir)
    hits = [Hit(time=n * 0.5, instrument=name, velocity=110)
            for n, name in enumerate(("kick", "snare", "kick", "snare"))]
    write_drum_midi(song.path("midi", "drums-quantized.mid"),
                    DrumPerformance(hits, song.timeline()), load_drum_map(song.drum_map))
    try:
        done = subprocess.run(_command(["review", "render", "a/01-check"]), cwd=root,
                              capture_output=True, timeout=PROBE_S, env=_env())
        if done.returncode != 0:
            return "The drum kit program on Paolo's computer does not start."
        return SILENT if is_silent(song.path("qa", "candidate.wav")) else ""
    except (OSError, subprocess.TimeoutExpired, AudioError):
        return "The drum kit program on Paolo's computer does not answer."
    finally:
        shutil.rmtree(root, ignore_errors=True)


def is_silent(path: Path) -> bool:
    samples, _rate = load_audio(path)
    return not samples.size or float(max(samples.max(), -samples.min())) < SILENCE


# ── the program ──────────────────────────────────────────────────────────
ASK_EVERY_S = 10
BEAT_EVERY_S = 15
#: How long the end of a job waits for a sign of life that is on its way to the site.
BEAT_JOIN_S = 5
#: How long to wait before trying the site again, longer each time.
WAITS = (2, 5, 10, 30, 60)
GOOD_BYE = "Paolo's computer was switched off. This starts again when it is back."
BROKE = "This did not work on Paolo's computer. Paolo can see there why."


class Gone(Exception):
    """Nobody waits for this job any more: it was stopped, or somebody else has it."""


class Failed(Exception):
    """The job cannot be done; the message is for the band. `again`: it may work next time."""

    def __init__(self, message: str, *, again: bool = False) -> None:
        super().__init__(message)
        self.again = again


def default_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_CACHE_HOME")
    return Path(base or Path.home() / ".cache") / "rambass-worker"


def _command(argv: list[str]) -> list[str]:
    return [sys.executable, "-m", "rambass", *argv]


def _env() -> dict[str, str]:
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def _fresh(root: Path, config: Path | None) -> Path:
    """An empty project of its own, so a command started in it finds no other."""
    shutil.rmtree(root, ignore_errors=True)
    _project_in(root, config)
    return root


def _project_in(root: Path, config: Path | None) -> None:
    (root / "songs").mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text("[project]\nname = 'work'\n", encoding="utf-8")
    shutil.rmtree(root / "config", ignore_errors=True)
    if config and config.is_dir():
        shutil.copytree(config, root / "config")


@contextlib.contextmanager
def _only_one(folder: Path):
    """Two workers in one folder would tread on each other's files. The lock goes with the
    process, however it ends."""
    folder.mkdir(parents=True, exist_ok=True)
    handle = (folder / "lock").open("a+b")
    try:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ProjectError(f"a worker is running already in {folder}") from None
        yield
    finally:
        handle.close()


class Worker:
    def __init__(self, client: Client, folder: Path, config: Path | None,
                 say: Callable[[str], None], kinds: dict[str, str],
                 command: Callable[[list[str]], list[str]] = _command) -> None:
        self.client, self.folder, self.config = client, folder, config
        self.say, self.kinds, self.command = say, kinds, command
        self.root = folder / "job"
        self.memory = folder / "worker.json"
        try:
            known = json.loads(self.memory.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        found = str(known.get("id", ""))
        self.id = found if re.fullmatch(r"[0-9a-f]{32}", found) else uuid4().hex
        #: The job whose results are ready to be sent, and what they were made from.
        self.made: dict = known.get("made") or {}
        self.stop = threading.Event()  # this program is ending
        #: This job is ending. Each job has its own: a late answer about the last one is still
        #: on its way when the next begins.
        self.over = threading.Event()
        self._progress = (0.0, "")
        self._remember()

    def _remember(self) -> None:
        tmp = self.memory.with_suffix(".tmp")
        tmp.write_text(json.dumps({"id": self.id, "made": self.made}), encoding="utf-8")
        os.replace(tmp, self.memory)

    # asking for work ----------------------------------------------------------------------

    def loop(self, once: bool = False) -> None:
        silent = 0
        while not self.stop.is_set():
            try:
                job = self._claim()
                if silent:
                    self.say("Connected again.")
                silent = 0
            except RemoteError as exc:
                if exc.status == 401 or 400 <= exc.status < 500 and exc.status != 429:
                    raise
                if not silent:
                    self.say(f"The site does not answer: {exc}. Trying again.")
                if once:
                    raise
                self.stop.wait(WAITS[min(silent, len(WAITS) - 1)])
                silent += 1
                continue
            if job is None:
                if once:
                    return
                self.stop.wait(ASK_EVERY_S)
            else:
                self.do(job)

    def _claim(self) -> dict | None:
        # Once, not `call`'s three tries: the loop does the waiting.
        return self.client.call("POST", "/worker/claim", json_body={
            "worker": self.id, "kinds": self.kinds})["job"]

    # one job ------------------------------------------------------------------------------

    def do(self, job: dict) -> None:
        title = WORKER_KINDS[job["kind"]].title if job.get("kind") in WORKER_KINDS else "?"
        self.say(f"{time.strftime('%H:%M')}  {title}: {job.get('ref')}")
        over = self.over = threading.Event()
        self._progress = (0.0, "Getting the files.")
        beat = threading.Thread(target=self._beats, args=(job["id"], over), daemon=True)
        beat.start()
        try:
            self._do(job)
            self.say("       ready, and sent to the site")
        except Gone:
            self.say("       stopped: nobody is waiting for it any more")
        except Failed as exc:
            self.say(f"       {exc}")
            self._fail(job["id"], str(exc), exc.again)
        except KeyboardInterrupt:
            self._fail(job["id"], GOOD_BYE, True, closing=True)
            raise
        except RemoteError as exc:
            if exc.status == 401:
                raise
            self.say(f"       the site refused: {exc}")
            self._fail(job["id"], BROKE, False)
        except Exception as exc:  # noqa: BLE001 -- one bad job must not end the program
            self.say(f"       did not work: {type(exc).__name__}: {exc}")
            self._fail(job["id"], BROKE, False)
        finally:
            over.set()
            beat.join(BEAT_JOIN_S)

    def _do(self, job: dict) -> None:
        kind, params = _checked(job)
        ref = job["ref"]
        song_dir = self.root / "songs" / ref
        basis = {"id": job["id"], "files": {f["path"]: f["sha256"] for f in job["files"]}}
        if self.made != basis:
            self.made = {}
            self._remember()
            self._fetch(job, song_dir)
            song = _safe(load_song(song_dir))
            for file in job["files"]:
                if suffix(file["path"]) in AUDIO:
                    only_sound(song_dir / file["path"])
            self._run(kind, song, params, ref)
            if job["kind"] == "drums_render" and is_silent(song.path("qa", "candidate.wav")):
                self.kinds["drums_render"] = SILENT
                raise Failed(SILENT)
            if job["kind"] == "lyrics_draft" and not song.path("lyrics.draft.srt").read_text(
                    encoding="utf-8-sig").strip():
                raise Failed("No words were heard in the recording.")  # and an old draft stays
            self.made = basis
            self._remember()
        song = _safe(load_song(song_dir))
        self._send(job["id"], kind, song, params)
        self.made = {}
        self._remember()

    def _fetch(self, job: dict, song_dir: Path) -> None:
        """The files of this job, keeping those that are here from the last try."""
        wanted = {f["path"]: f for f in job["files"]}
        if song_dir.is_dir():
            have = {p.relative_to(song_dir).as_posix(): p for p in song_dir.rglob("*")
                    if p.is_file()}
        else:
            have = {}
        keep = self.folder / "kept"
        shutil.rmtree(keep, ignore_errors=True)
        for path, file in have.items():
            name = path.removesuffix(".part")
            if name in wanted and (path.endswith(".part")
                                   or _sha(file) == wanted[name]["sha256"]):
                (keep / path).parent.mkdir(parents=True, exist_ok=True)
                os.replace(file, keep / path)
        _fresh(self.root, self.config)
        song_dir.mkdir(parents=True)
        if keep.is_dir():
            shutil.copytree(keep, song_dir, dirs_exist_ok=True, copy_function=shutil.move)
            shutil.rmtree(keep, ignore_errors=True)
        size = sum(int(f["size"]) for f in wanted.values()) or 1
        if shutil.disk_usage(self.folder).free < 3 * size + 2 * 1024**3:
            raise Failed("The disk of Paolo's computer is full.")
        for path, info in wanted.items():
            target = song_dir / path
            if not target.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                self._until(lambda p=path, i=info, t=target: self._download(
                    job["ref"], p, i["sha256"], t))

    def _download(self, ref: str, path: str, sha: str, target: Path) -> None:
        """Into `<name>.part`, going on where a dropped connection left it."""
        part = target.with_name(target.name + ".part")
        there = part.stat().st_size if part.is_file() else 0
        extra = {"Range": f"bytes={there}-"} if there else None
        try:
            response = self.client._open("GET", "/file", query={"ref": ref, "path": path,
                                                                "v": sha}, extra=extra)
        except RemoteError as exc:
            if exc.status == 416:  # all of it was there, or it was never this file
                if _sha(part) != sha:
                    part.unlink()
                    raise RemoteError("it did not arrive whole") from None
                os.replace(part, target)
                return
            if exc.status in (404, 409):
                raise Failed("The song was changed while this was being made.",
                             again=True) from None
            raise
        with response, part.open("ab" if response.status == 206 else "wb") as out:
            try:
                while block := response.read(remote.CHUNK):
                    out.write(block)
                    self._check()
            except OSError as exc:
                raise RemoteError(f"{path}: the connection dropped ({exc})") from None
        if _sha(part) == sha:
            os.replace(part, target)
            return
        whole = response.headers.get("Content-Length")
        begun = there if response.status == 206 else 0
        if whole and part.stat().st_size >= begun + int(whole):  # all there and not the same
            part.unlink()
            raise Failed("The song was changed while this was being made.", again=True)
        raise RemoteError(f"{path}: the connection dropped")

    def _run(self, kind: WorkerKind, song: Song, params: dict, ref: str) -> None:
        started, seen, passes, last = time.monotonic(), 0.0, 0, ""
        self._progress = (0.0, f"{kind.doing}.")
        log = self.folder / "last-job.txt"
        process = subprocess.Popen(
            self.command(kind.argv(song, params, ref)), cwd=self.root, env=_env(),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            **({"start_new_session": True} if os.name != "nt" else {}))
        assert process.stdout is not None
        watch = threading.Thread(target=self._watch, args=(process,), daemon=True)
        watch.start()
        try:
            with log.open("wb") as out:
                while block := process.stdout.read1(4096):
                    out.write(block)
                    text = (last + block.decode("utf-8", "replace"))[-8000:]
                    for match in re.finditer(r"(?<!\d)(\d{1,3})%", text[len(last):]):
                        now = min(100, int(match[1])) / 100
                        if now < 0.1 and seen > 0.9:
                            passes += 1
                        seen = now
                    last = text
                    minutes = int((time.monotonic() - started) / 60)
                    so_far = f", {minutes} minute{'' if minutes == 1 else 's'} so far"
                    part = min(1.0, (min(passes, kind.passes - 1) + seen) / kind.passes)
                    self._progress = (part * 0.95, f"{kind.doing}{so_far if minutes else ''}.")
            code = process.wait()
        finally:
            _kill(process)
        self._check()
        if code != 0:
            self.say(f"       it ended with an error; all of it is in {log}")
            raise Failed(_in_words(last))
        for output in kind.outputs(song, params):
            if output.required and not song.path(output.path).is_file():
                self.say(f"       it made no {output.path}; all of it is in {log}")
                raise Failed(BROKE)

    def _watch(self, process: subprocess.Popen) -> None:
        while process.poll() is None:
            if self.over.wait(0.5) or self.stop.is_set():
                _kill(process)
                return

    def _send(self, job_id: str, kind: WorkerKind, song: Song, params: dict) -> None:
        self._progress = (0.96, "Sending the result.")
        stamps, outputs = read_stamps(song), []
        for output in kind.outputs(song, params):
            file = song.path(output.path)
            if not file.is_file():
                continue
            if suffix(output.path) in TEXT and b"\r\n" in (data := file.read_bytes()):
                file.write_bytes(data.replace(b"\r\n", b"\n"))
                stamps.pop(output.path, None)  # it describes the other bytes
            outputs.append({"path": output.path, "sha256": _sha(file),
                            "upload": self._upload(job_id, output.path, file)})
        body = {"worker": self.id, "outputs": outputs, "stamps": {
            o["path"]: stamps[o["path"]] for o in outputs if o["path"] in stamps}}
        done = self._until(lambda: self._mine("POST", f"/worker/jobs/{job_id}/finish", body))
        if done["state"] != "done":
            self.say(f"       {done['message']}")

    def _upload(self, job_id: str, path: str, file: Path) -> str:
        size = file.stat().st_size
        while True:
            upload = self._until(lambda: self._mine(
                "POST", f"/worker/jobs/{job_id}/uploads",
                {"worker": self.id, "path": path, "size": size}))
            here, step = f"/worker/uploads/{upload['id']}", int(upload["chunk_size"])
            try:
                with file.open("rb") as handle:
                    for number in range(-(-size // step)):
                        handle.seek(number * step)
                        block = handle.read(step)
                        self._until(lambda n=number, b=block, h=here: self.client.call(
                            "PUT", f"{h}/chunks/{n}", body=b,
                            kind="application/octet-stream"))
                return str(upload["id"])
            except RemoteError as exc:
                if exc.status != 404:  # the site forgot it: start this file over
                    raise

    def _mine(self, method: str, path: str, body: dict) -> dict:
        """A call about this job. Gone when somebody stopped it."""
        try:
            return self.client.call(method, path, json_body=body)
        except RemoteError as exc:
            if exc.code == "gone":
                raise Gone from None
            if exc.code == "conflict":
                raise Failed("Somebody saved a newer version while this was being made, so this "
                             "one was not used.") from None
            raise

    def _until(self, once: Callable[[], T]) -> T:
        """Until it works: a lost connection is waited out, however long it lasts."""
        tries = 0
        while True:
            self._check()
            try:
                return once()
            except RemoteError as exc:
                if exc.status and exc.status < 500 and exc.status != 429:
                    raise
                if not tries:
                    self.say(f"       waiting for the site: {exc}")
                self.over.wait(WAITS[min(tries, len(WAITS) - 1)])
                tries += 1

    def _check(self) -> None:
        if self.over.is_set():
            raise Gone

    def _beats(self, job_id: str, over: threading.Event) -> None:
        while not over.wait(BEAT_EVERY_S):
            part, message = self._progress
            try:
                self._mine("POST", f"/worker/jobs/{job_id}/heartbeat",
                           {"worker": self.id, "progress": part, "message": message})
            except Gone:
                over.set()
            except (RemoteError, Failed):
                pass  # offline: keep working, and say so when the connection is back

    def _fail(self, job_id: str, message: str, again: bool, *, closing: bool = False) -> None:
        try:
            self.client.call("POST", f"/worker/jobs/{job_id}/fail", json_body={
                "worker": self.id, "message": message, "again": again,
                "closing": closing})
        except RemoteError:
            pass  # the site notices by itself that nobody is working on it


def _checked(job: dict) -> tuple[WorkerKind, dict]:
    """The site is ours, and still everything it sends is checked before it touches this disk."""
    kind = WORKER_KINDS.get(str(job.get("kind")))
    if kind is None or not valid_ref(str(job["ref"])) or "/" not in job["ref"]:
        raise Failed("Paolo's computer needs a newer version of the program for this.")
    try:
        params = check_params(job["kind"], job.get("params"))
    except ValueError:
        raise Failed("Paolo's computer needs a newer version of the program for this.") from None
    paths = [f["path"] for f in job["files"]]
    if MANIFEST_NAME not in paths or any(path_problem(job["ref"], p) for p in paths):
        raise Failed(BROKE)
    return kind, params


def _safe(song: Song) -> Song:
    """Names in `song.yaml` and in the lyrics must not lead out of the work folder."""
    names = [song.source_audio, song.lyrics_file, song.drum_map, song.slug]
    names += [str(p.relative_to(song.dir)) if p.is_relative_to(song.dir) else ".."
              for p in _pictures(song)]
    for name in filter(None, names):
        if re.search(r"^[/\\]|\.\.|:", str(name)):
            raise Failed("The song names a file outside its own folder.")
    return song


def only_sound(path: Path) -> None:
    """Refuse a file ffmpeg would read as a list of other files, whatever its name. The programs
    this starts bring their own ffmpeg calls, so it is settled before any of them runs."""
    try:
        run([ffprobe_path(), "-v", "error", *SOUND_INPUT, "-show_entries", "format=format_name",
             str(path)])
    except AudioError as exc:
        raise Failed(f"{path.name} is not a recording that can be read. Upload it again."
                     ) from exc


def _in_words(output: str) -> str:
    """The command's last sentence when it is one for people; the rest stays on this PC."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    last = re.sub(r"^(rambass|error)\s*:\s*(error\s*:\s*)?", "", lines[-1]) if lines else ""
    if not last or len(last) > 200 or re.search(r"[/\\`<>{}\[\]_]|[A-Za-z]Error|--", last):
        return BROKE
    return last[0].upper() + last[1:] + ("" if last.endswith((".", "!", "?")) else ".")


def _kill(process: subprocess.Popen) -> None:
    """With everything it started: the separation is a program started by a program."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(remote.CHUNK):
            digest.update(block)
    return digest.hexdigest()


def run_worker(login: Callable[[], tuple[str, str]], *, folder: Path | None = None,
               config: Path | None = None, say: Callable[[str], None] = print,
               once: bool = False, check: bool = False) -> int:
    folder = Path(folder or default_folder()).expanduser().resolve()
    if any((parent / "songs").is_dir() and parent.name != "job"
           for parent in (folder, *folder.parents)):
        raise ProjectError(f"{folder} is inside a project with songs in it; the worker needs a "
                           "folder of its own")
    client = None if check else Client(*login())
    with _only_one(folder):
        say("Looking at what this PC can do...")
        kinds = abilities(folder, config)
        for name, why in kinds.items():
            say(f"  {'yes' if not why else 'no ':<4} {WORKER_KINDS[name].title}"
                f"{f': {why}' if why else ''}")
        if client is None:
            return 0
        worker = Worker(client, folder, config, say, kinds)
        say(f"Waiting for work from {client.url}. Leave this window open; Ctrl+C stops it.")
        try:
            worker.loop(once)
        except KeyboardInterrupt:
            say("Stopped.")
    return 0
