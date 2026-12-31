"""Things the site makes for a song when somebody presses a button (docs/hosted.md, "Jobs").

Light ones run here, one at a time, in one thread. Heavy ones wait in the same table until
`rambass worker` on the PC asks for work (`routers/worker.py`). What a job was made from is noted
when it starts, and nothing is saved when that has changed since or somebody saved a newer result.

A light kind is a function:

    def make(run: JobRun) -> str | None:       # what to say when it is done
        song = run.work("midi/drums-raw.mid")  # a Song in a throwaway folder with those files
        write_something(song.path("midi", "x.mid"), song)
        provenance.stamp(song, song.path("midi", "x.mid"), step="...")   # goes along with save
        run.save(song, "midi/x.mid")           # checks, then Store.write for each file

    register("my_kind", make, title="Make the thing", needs=lambda song: "" or "A sentence.")

`run.song`, `run.params`, `run.author` and `run.progress(0..1, "sentence")` are there too. Raise
`JobFailed("A plain sentence.")` for something a person can act on.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import logging
import shutil
import tempfile
import threading
import time
import wave
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import yaml
from fastapi import FastAPI
from sqlalchemy import Engine, text
from sqlmodel import Session, col, select

from .. import provenance
from ..audio import AudioError
from ..click import render_click, render_sticks
from ..manifest import DRUM_VARIANT_ORDER, MANIFEST_NAME, Song, load_song
from ..project import ProjectError
from ..reaper import project_length_seconds
from ..songfiles import TEXT, suffix
from ..video import card_ass, render_card
from ..worker import WORKER_KINDS, check_params, own_drums
from .db.models import FileVersion, Job, User, Worker, now_iso
from .errors import ApiError
from .store import Conflict, NotFound, Store, StoreError
from .uploads import Uploads

log = logging.getLogger("live.jobs")

OPEN = ("waiting", "running")
STAMPS = provenance.PROVENANCE_NAME
DRUM_PARTS = tuple(f"midi/drums-{variant}.mid" for variant in DRUM_VARIANT_ORDER)
#: A worker that has said nothing for this long is gone, and what it was doing waits again.
LEASE_S = 150
#: One that asked for work this recently is there.
ONLINE_S = 90
MAX_ATTEMPTS = 3
#: How often a light job starts over when what it is made from changes under it.
MAX_TRIES = 3

ODD = "This did not work. Try again, and tell Paolo if it happens twice."
MOVED = "The song was changed while this was being made. Start it again to use the changes."
AWAY = "Paolo's computer stopped answering. This starts again when it is back."


class JobFailed(Exception):
    """Something a person can act on; the message is shown as it is."""


class Moved(Exception):
    """What the job is made from changed while it ran."""


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Kind:
    title: str
    place: str  # server | worker
    needs: Callable[[Song], str]
    run: Callable[[JobRun], str | None] | None = None
    #: The parts of `song.yaml` that matter; None is all of it.
    fields: tuple[str, ...] | None = None


KINDS: dict[str, Kind] = {
    name: Kind(title=kind.title, place="worker", needs=kind.needs, fields=kind.fields)
    for name, kind in WORKER_KINDS.items()
}
#: `fn(jobs, row)` for every file the store writes: a kind that keeps itself current.
WATCHERS: list[Callable[[Jobs, FileVersion], None]] = []
#: `fn(jobs)` when the site starts: what fell behind while it was away, or under new code.
AT_START: list[Callable[[Jobs], None]] = []


def register(kind: str, fn: Callable[[JobRun], str | None], title: str = "", *,
             needs: Callable[[Song], str] = lambda _song: "",
             fields: tuple[str, ...] | None = None) -> None:
    """A light kind, run on the server. `needs(song)` is "" or a sentence saying what is missing;
    `fields` are the parts of `song.yaml` whose change makes a running job start over (all)."""
    KINDS[kind] = Kind(title=title or kind.replace("_", " ").capitalize(), place="server",
                       needs=needs, run=fn, fields=fields)


def _say_what(song: Song, kind: Kind) -> str:
    try:
        return kind.needs(song)
    except Exception:  # noqa: BLE001 -- a file nobody can read is not there
        log.exception("%s: cannot tell what is missing", song.slug)
        return "The site cannot read what this is made from."


# ── what it was made from ────────────────────────────────────────────────
def _basis(store: Store, ref: str, song: Song, kind: Kind, files: list[str],
           outputs: list[str]) -> dict:
    return {
        "song": None if kind.fields is not None else store.version(ref, MANIFEST_NAME),
        "fields": provenance.manifest_hashes(song, kind.fields or ()),
        "files": {path: store.version(ref, path) for path in files},
        "outputs": {path: store.version(ref, path) for path in outputs},
    }


def _check_basis(store: Store, ref: str, basis: dict) -> None:
    """Raises Moved. Ask with the song's lock held, right before writing."""
    if basis["song"] and store.version(ref, MANIFEST_NAME) != basis["song"]:
        raise Moved
    if basis["fields"]:
        now = provenance.manifest_hashes(load_song(store.path(ref, MANIFEST_NAME).parent),
                                         basis["fields"])
        if now != basis["fields"]:
            raise Moved
    for path, version in basis["files"].items():
        if store.version(ref, path) != version:
            raise Moved


def _merge_stamps(store: Store, ref: str, stamps: dict, author: str) -> None:
    """Add how these files were made to `provenance.yaml`. Lock held. Never fails a job."""
    if not stamps:
        return
    try:
        path = store.path(ref, STAMPS)
        old = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
        with tempfile.TemporaryDirectory() as tmp:
            stand_in = SimpleNamespace(directory=Path(tmp))
            provenance.write_stamps(stand_in, {**(old or {}), **stamps})
            data = _unix((Path(tmp) / STAMPS).read_bytes())
        store.write(ref, STAMPS, data, author=author, source="job",
                    base_version=store.version(ref, STAMPS), note="How the new files were made")
    except (OSError, ValueError, TypeError, yaml.YAMLError, StoreError):
        log.exception("%s: how the files were made was not noted", ref)


def _unix(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


class JobRun:
    """One try at one light job."""

    def __init__(self, jobs: Jobs, row: Job, folder: Path) -> None:
        self.ref, self.kind, self.author = row.ref, row.kind, row.author
        self.params: dict[str, Any] = json.loads(row.params)
        self.store, self.engine = jobs.store, jobs.engine
        self._jobs, self._id, self._folder = jobs, row.id, folder
        base = self.store.path(self.ref, MANIFEST_NAME).parent
        self.song = load_song(base)
        self._basis = _basis(self.store, self.ref, self.song, KINDS[self.kind], [], [])
        # What was there at the start, cheaply: hashing every stem to draw a card would be silly.
        self._before = {path: _stat(base / path) for path in self.store.files(self.ref)}

    def progress(self, fraction: float, message: str = "") -> None:
        self._jobs.note(self._id, fraction, message)

    def work(self, *paths: str) -> Song:
        """This song in a throwaway folder, with its `song.yaml`, how its files were made, and
        those of `paths` that exist. They count as what the job is made from."""
        root = self._folder / f"{len(list(self._folder.iterdir()))}"
        target = root / "songs" / self.ref
        target.mkdir(parents=True)
        (root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
        config = self.store.root / "config"
        if config.is_dir():
            shutil.copytree(config, root / "config")
        for path in (MANIFEST_NAME, STAMPS, *paths):
            version = self.store.version(self.ref, path)
            if path in paths:
                self._basis["files"][path] = version
            if version is not None:
                (target / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.store.path(self.ref, path), target / path)
        return load_song(target)

    def save(self, song: Song | None = None, *paths: str,
             data: dict[str, bytes] | None = None, note: str = "") -> None:
        """Put `paths` of the working copy `song`, and `data` ({path: bytes}), into the song.
        All or nothing as far as other people's changes go."""
        contents: dict[str, bytes | Path] = dict(data or {})
        stamps = {}
        if song is not None:
            made = provenance.read_stamps(song)
            for path in paths:
                file = song.dir / path
                contents[path] = _unix(file.read_bytes()) if suffix(path) in TEXT else file
                if path in made:
                    stamps[path] = made[path]
        with self.store.lock(self.ref):
            if self._jobs.state(self._id) != "running":
                raise Cancelled
            _check_basis(self.store, self.ref, self._basis)
            base = self.store.path(self.ref, MANIFEST_NAME).parent
            for path in contents:
                if _stat(base / path) != self._before.get(path):
                    raise Conflict(self.store.version(self.ref, path), _author(self.store,
                                                                               self.ref, path))
            for path, content in contents.items():
                row = self.store.write(self.ref, path, content, author=self.author, source="job",
                                       base_version=self.store.version(self.ref, path),
                                       note=note or KINDS[self.kind].title)
                self._before[row.path] = _stat(base / path)
            _merge_stamps(self.store, self.ref, stamps, self.author)
            self._before[STAMPS] = _stat(base / STAMPS)


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
        return stat.st_size, stat.st_mtime_ns
    except OSError:
        return None


def _author(store: Store, ref: str, path: str) -> str | None:
    rows = store.history(ref, path, limit=1)
    return (rows[0].author or None) if rows else None


# ── the table and the thread ─────────────────────────────────────────────
class Jobs:
    def __init__(self, engine: Engine, store: Store, uploads: Uploads, *,
                 kit: Path | None = None) -> None:
        #: The list of the kit's own drum sounds (`kitsamples`), there once they have been sent.
        self.kit = kit
        self.engine = engine
        self.store = store
        self.uploads = uploads
        self._lock = threading.RLock()  # one change to the table at a time
        self._wake = threading.Condition()
        self._thread: threading.Thread | None = None
        self._busy = False
        self._stopping = False
        self._noted = 0.0
        _load_the_others()

    # asking -------------------------------------------------------------------------------

    def enqueue(self, ref: str, kind: str, params: dict | None, author: str, *,
                wait: bool = False, changed: bool = False) -> Job:
        """Start one, or return the one that is open. ApiError 400 says what is missing.
        `wait`: queue it even while the PC says it cannot; it is taken once it can.
        `changed`: a file it is made from has just changed, so one that is running runs again."""
        known = KINDS.get(kind)
        if known is None:
            raise ApiError(400, "unknown_kind", "The site does not know how to make that.")
        song = self.store.song(*ref.split("/"))
        if why := _say_what(song, known) or ("" if wait else self.cannot(kind)):
            raise ApiError(400, "cannot", why)
        try:
            checked = check_params(kind, params) if known.place == "worker" else dict(params or {})
        except ValueError as exc:
            raise ApiError(400, "bad_params", f"This cannot be started like that: {exc}.") from exc
        wanted = json.dumps(checked, sort_keys=True)
        with self._change() as db:
            row = db.exec(select(Job).where(Job.ref == ref, Job.kind == kind,
                                            col(Job.state).in_(OPEN))).first()
            if row is None:
                row = Job(ref=ref, kind=kind, place=known.place, params=wanted, author=author)
            elif row.state == "waiting":
                row.params, row.author = _both(row.params, checked), author
            elif row.place == "server" and (changed or row.params != wanted
                                            or self._behind(row)):
                # It is being made from what the song was before this change.
                if row.again:
                    wanted = _both(row.params, checked)
                row.params, row.author, row.again = wanted, author, True
            elif row.place == "worker" and self._stale(row, song):
                row.author, row.again = author, True  # once more, when this one is over
            db.add(row)
        if known.place == "server":
            self._start()
        return row

    def _behind(self, row: Job) -> bool:
        return json.loads(row.basis).get("song") != self.store.version(row.ref, MANIFEST_NAME)

    def _stale(self, row: Job, song: Song) -> bool:
        """Is the PC working from files that are not the song's any more?"""
        files = json.loads(row.basis).get("files", {})
        inputs = WORKER_KINDS[row.kind].inputs(song)
        return any(files.get(path) != self.store.version(row.ref, path) for path in inputs
                   if path != MANIFEST_NAME)

    def on_change(self, row: FileVersion) -> None:
        """Store listener: a new drum part is played on the studio kit without being asked, and
        the kinds in WATCHERS look at every change. With the kit's own sounds on the site the grid
        plays every change at once, so the whole part is recorded only when somebody asks."""
        for watcher in WATCHERS:
            try:
                watcher(self, row)
            except Exception:  # noqa: BLE001 -- one kind must not stop the others
                log.exception("%s did not look at %s %s", watcher, row.ref, row.path)
        if row.removed or row.path not in DRUM_PARTS or row.ref not in self.store.refs():
            return
        if self.kit and self.kit.is_file():
            return
        song = self.store.song(*row.ref.split("/"))
        if song.best_drum_midi() != self.store.path(row.ref, row.path):
            return
        with contextlib.suppress(ApiError):  # a song that has no part of its own
            self.enqueue(row.ref, "drums_render", {}, row.author, wait=True)

    def get(self, job_id: str) -> Job:
        with self._change() as db:
            row = db.get(Job, job_id)
        if row is None:
            raise ApiError(404, "not_found", "This is gone. Load the page again.")
        return row

    def state(self, job_id: str) -> str:
        with Session(self.engine) as db:
            return db.exec(select(Job.state).where(Job.id == job_id)).first() or "cancelled"

    def of_song(self, ref: str) -> list[Job]:
        """The newest job of each kind, newest first."""
        with self._change() as db:
            rows = db.exec(select(Job).where(Job.ref == ref).order_by(text("rowid DESC"))).all()
        newest: dict[str, Job] = {}
        for row in rows:
            newest.setdefault(row.kind, row)
        return list(newest.values())

    def offers(self, song: Song) -> dict[str, dict]:
        """`{kind: {title, where, can, why}}`: what can be started for this song right now."""
        out = {}
        for name, kind in KINDS.items():
            why = _say_what(song, kind) or self.cannot(name)
            out[name] = {"title": kind.title, "where": kind.place, "can": not why, "why": why}
            if kind.place == "worker":
                out[name]["worker"] = self.worker(name)
        return out

    def cancel(self, job_id: str) -> Job:
        with self._change() as db:
            row = db.get(Job, job_id)
            if row is None:
                raise ApiError(404, "not_found", "This is gone. Load the page again.")
            if row.state in OPEN:
                row.state, row.message, row.finished_at = "cancelled", "Stopped.", now_iso()
                db.add(row)
        return row

    # the light ones -----------------------------------------------------------------------

    def start(self) -> None:
        """At the start of the site: what a restart cut off is made again."""
        with self._change() as db:
            # A kind that moved from the PC to the site (`align_fit`, 2026-12-23): the PC no
            # longer asks for it, so a row left open for it would wait for ever and stand in
            # the way of the site's own.
            for row in db.exec(select(Job).where(Job.place == "worker",
                                                 col(Job.state).in_(OPEN))).all():
                if row.kind not in WORKER_KINDS and row.kind in KINDS:
                    row.place, row.state, row.worker, row.progress = "server", "waiting", None, 0
                    row.attempts = 0  # params kept: a `replace` asked of the PC still holds
                    db.add(row)
            for row in db.exec(select(Job).where(Job.place == "server", Job.state == "running")):
                if row.attempts >= MAX_ATTEMPTS:
                    _end(row, "failed", ODD)
                else:
                    row.state, row.progress = "waiting", 0
                db.add(row)
            left = db.exec(select(Job.id).where(Job.place == "server",
                                                Job.state == "waiting")).first()
        for look in AT_START:
            try:
                look(self)
            except Exception:  # noqa: BLE001 -- the site starts whatever one kind thinks
                log.exception("%s did not look at the songs", look)
        if left:
            self._start()

    def stop(self) -> None:
        with self._wake:
            self._stopping = True
            self._wake.notify_all()

    def wait_idle(self, timeout: float = 20) -> bool:
        def idle() -> bool:
            with Session(self.engine) as db:
                return not self._busy and db.exec(select(Job.id).where(
                    Job.place == "server", col(Job.state).in_(OPEN))).first() is None
        with self._wake:
            return self._wake.wait_for(idle, timeout)

    def note(self, job_id: str, fraction: float, message: str) -> None:
        """How far a light job is. Raises Cancelled when somebody stopped it."""
        now = time.monotonic()
        if now - self._noted < 0.5 and not message:
            return
        self._noted = now
        with self._change() as db:
            row = db.get(Job, job_id)
            if row is None or row.state != "running":
                raise Cancelled
            row.progress = min(1.0, max(row.progress, float(fraction)))
            row.message = message or row.message
            db.add(row)

    def _start(self) -> None:
        with self._wake:
            if self._thread is None and not self._stopping:
                self._thread = threading.Thread(target=self._loop, name="jobs", daemon=True)
                self._thread.start()
            self._wake.notify_all()

    def _loop(self) -> None:
        while True:
            with self._wake:
                if self._stopping:
                    return
                self._busy = True
            try:
                row = self._next()
                if row is not None:
                    self._run(row)
            except Exception:  # noqa: BLE001 -- the thread has to outlive one bad job
                log.exception("the job thread stumbled")
                row = None
                time.sleep(1)
            with self._wake:
                self._busy = False
                self._wake.notify_all()
                if row is None:
                    self._wake.wait(30)

    def _next(self) -> Job | None:
        with self._change() as db:
            row = db.exec(select(Job).where(Job.place == "server", Job.state == "waiting")
                          .order_by(text("rowid"))).first()
            if row is not None:
                row.state, row.started_at, row.message = "running", now_iso(), "Making it now."
                row.attempts += 1
                row.again = False
                row.basis = json.dumps({"song": self.store.version(row.ref, MANIFEST_NAME)
                                        if row.ref in self.store.refs() else None})
                db.add(row)
        return row

    def _run(self, row: Job) -> None:
        kind = KINDS.get(row.kind)
        state, message = "failed", ODD
        try:
            if kind is None or kind.run is None:
                raise JobFailed("The site cannot make this any more.")
            for _try in range(MAX_TRIES):
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                    try:
                        message = kind.run(JobRun(self, row, Path(tmp))) or "Done."
                        state = "done"
                        break
                    except Moved:
                        message = MOVED
        except Cancelled:
            return
        except (JobFailed, StoreError) as exc:
            message = str(exc)
        except (ProjectError, AudioError, OSError, ValueError):
            log.exception("%s for %s did not work", row.kind, row.ref)
        except Exception:  # noqa: BLE001 -- whatever it is, the person gets an answer
            log.exception("%s for %s broke", row.kind, row.ref)
        with self._change() as db:
            now = db.get(Job, row.id)
            if now is None or now.state != "running":
                return
            if now.again:
                now.state, now.progress, now.attempts = "waiting", 0, 0
            else:
                _end(now, state, message)
            db.add(now)

    # the PC -------------------------------------------------------------------------------

    def _workers(self) -> list[tuple[Worker, dict[str, str]]]:
        """The programs that do heavy work, the one that does most kinds first: Paolo's PC, and
        perhaps a listener on the server that only writes lyrics (docs/worker.md). Of two that
        offer the same, the one seen last counts: a new PC in the place of an old one."""
        with Session(self.engine) as db:
            rows = db.exec(select(Worker).order_by(col(Worker.seen).desc())).all()
        found: dict[frozenset, tuple[Worker, dict[str, str]]] = {}
        for row in rows:
            kinds = json.loads(row.kinds)
            found.setdefault(frozenset(kinds), (row, kinds))
        return sorted(found.values(), key=lambda one: -len(one[1]))

    def worker(self, kind: str | None = None) -> dict:
        """`{online, last_seen}` of the PC, or of whoever would do `kind` first."""
        able = [row for row, kinds in self._workers() if kind is None or kinds.get(kind) == ""]
        if kind is not None:
            able.sort(key=lambda row: -row.seen)
        if not able:
            return {"online": False, "last_seen": None}
        return {"online": time.time() - able[0].seen < ONLINE_S,
                "last_seen": able[0].last_seen_at}

    def cannot(self, kind: str) -> str:
        """Why nobody can do this kind, when they said so. One nobody has seen yet may well."""
        said = [kinds[kind] for _row, kinds in self._workers() if kind in kinds]
        return "" if kind not in WORKER_KINDS or not said or "" in said else said[0]

    def hello(self, worker: str, kinds: dict[str, str]) -> None:
        with self._change() as db:
            db.merge(Worker(id=worker, seen=time.time(), last_seen_at=now_iso(), kinds=json.dumps(
                {k: str(v)[:300] for k, v in kinds.items() if k in WORKER_KINDS})))

    def claim(self, worker: str, kinds: dict[str, str]) -> dict | None:
        """The next job for this worker, with the files it needs. What it was doing when it was
        cut off comes first."""
        self.hello(worker, kinds)
        able = [k for k, why in kinds.items() if k in WORKER_KINDS and not why]
        while True:
            with self._change() as db:
                rows = db.exec(select(Job).where(
                    Job.place == "worker", col(Job.kind).in_(able), col(Job.state).in_(OPEN)
                ).order_by(text("rowid"))).all()
                splitting = set(db.exec(select(Job.ref).where(
                    Job.kind == "stems", col(Job.state).in_(OPEN))).all())
                # The words are heard best on the voice alone, so they wait for the split.
                rows = [r for r in rows if r.kind != "lyrics_draft" or r.ref not in splitting]
                row = next((r for r in rows if r.worker == worker), None) or next(
                    (r for r in rows if r.state == "waiting"), None)
                if row is None:
                    return None
                try:
                    if row.attempts >= MAX_ATTEMPTS:
                        raise JobFailed("Paolo's computer stopped three times while making this. "
                                        "Tell Paolo.")
                    task = self._task(row)
                except (JobFailed, StoreError, ProjectError) as exc:
                    _end(row, "failed", str(exc) if isinstance(exc, (JobFailed, NotFound)) else ODD)
                    db.add(row)
                    continue
                row.state, row.worker, row.beat = "running", worker, time.time()
                row.again = False
                row.attempts += 1
                row.progress = 0
                row.started_at = now_iso()
                row.message = f"{WORKER_KINDS[row.kind].doing}."
                row.basis = json.dumps(task.pop("basis"))
                db.add(row)
            return {"id": row.id, **task}

    def _task(self, row: Job) -> dict:
        song = self.store.song(*row.ref.split("/"))
        if why := _say_what(song, KINDS[row.kind]):
            raise JobFailed(why)
        kind, params = WORKER_KINDS[row.kind], json.loads(row.params)
        inputs = [MANIFEST_NAME, *kind.inputs(song)]
        outputs = [o.path for o in kind.outputs(song, params)]
        files = [{"path": path, "sha256": self.store.version(row.ref, path),
                  "size": self.store.path(row.ref, path).stat().st_size} for path in inputs]
        return {"ref": row.ref, "kind": row.kind, "params": params, "files": files,
                "basis": _basis(self.store, row.ref, song, KINDS[row.kind], inputs[1:], outputs)}

    def beat(self, job_id: str, worker: str, fraction: float, message: str = "") -> Job:
        """A sign of life. One that comes back after a lost connection takes its job up again, if
        nobody else has."""
        with self._change() as db:
            row = self._held(db, job_id, worker)
            row.state, row.beat = "running", time.time()
            row.progress = min(1.0, max(0.0, fraction))
            row.message = message[:300] or f"{WORKER_KINDS[row.kind].doing}."
            db.add(row)
            if known := db.get(Worker, worker):
                known.seen, known.last_seen_at = time.time(), now_iso()
                db.add(known)
        return row

    def _held(self, db: Session, job_id: str, worker: str) -> Job:
        row = db.get(Job, job_id)
        if row is None or row.worker != worker or row.state not in OPEN:
            raise ApiError(409, "gone", "Nobody is waiting for this any more.")
        return row

    def output_base(self, job_id: str, worker: str, path: str) -> tuple[Job, str | None]:
        """The version an upload of `path` replaces; only what this kind makes is taken."""
        with self._change() as db:
            row = self._held(db, job_id, worker)
        outputs = json.loads(row.basis)["outputs"]
        if path not in outputs:
            raise ApiError(422, "bad_path", "This job does not make that file.")
        return row, outputs[path]

    def finish(self, job_id: str, worker: str, outputs: list[dict], stamps: dict,
               user: User) -> Job:
        """Everything has arrived: check that it still counts, then put it in the song."""
        with self._change() as db:
            row = db.get(Job, job_id)
            if row is not None and row.worker == worker and row.state == "done":
                return row  # the answer to the first try got lost
            row = self._held(db, job_id, worker)
        basis = json.loads(row.basis)
        needed = [o.path for o in WORKER_KINDS[row.kind].outputs(
            self.store.song(*row.ref.split("/")), json.loads(row.params)) if o.required]
        given = {o["path"]: o for o in outputs}
        if set(given) - set(basis["outputs"]) or set(needed) - set(given):
            raise ApiError(422, "bad_outputs", "These are not the files this job makes.")
        author = SimpleNamespace(id=user.id, name=row.author)
        state, message = "done", "Done."
        there: set[str] = set()
        with self.store.lock(row.ref):
            try:
                # Already saved by an earlier try that was cut off before it could say so. One that
                # is also what the job was made from has "changed" by our own hand.
                there = {path for path, output in given.items()
                         if self.store.version(row.ref, path) == output["sha256"].lower()}
                _check_basis(self.store, row.ref, {**basis, "files": {
                    path: version for path, version in basis["files"].items()
                    if path not in there}})
                for path, version in basis["outputs"].items():
                    if path in given and path not in there and (
                            self.store.version(row.ref, path) != version):
                        raise Conflict(self.store.version(row.ref, path),
                                       _author(self.store, row.ref, path))
                for path, output in given.items():
                    if path not in there:
                        self.uploads.finish(output["upload"], output["sha256"], author, "job")
                _merge_stamps(self.store, row.ref,
                              {p: s for p, s in stamps.items() if p in given}, row.author)
            except Moved:
                state, message = "failed", MOVED
            except Conflict as exc:
                state = "failed"
                message = (f"{exc.author or 'Somebody'} saved a newer version while this was being "
                           "made, so this one was not used.")
        for path, output in given.items():
            if state == "failed" or path in there:
                with contextlib.suppress(ApiError):
                    self.uploads.cancel(output["upload"], user, "job")
        with self._change() as db:
            row = db.get(Job, job_id)
            assert row is not None
            if row.again:
                _once_more(row)
                db.add(row)
            elif row.state in OPEN or state == "done":
                _end(row, state, message)
                db.add(row)
        return row

    def fail(self, job_id: str, worker: str, message: str, *, again: bool = False,
             closing: bool = False) -> Job:
        """The worker gives up. `again`: through no fault of the job (a file it was to use was
        replaced), so it waits for its next turn. `closing`: the program was closed on purpose,
        which may happen every evening and is no failed try."""
        with self._change() as db:
            row = self._held(db, job_id, worker)
            if closing:
                row.attempts -= 1
            if row.again and not closing:
                _once_more(row)
            elif again and row.attempts < MAX_ATTEMPTS:
                row.state, row.worker, row.progress = "waiting", None, 0
                row.message = message[:300]
            else:
                _end(row, "failed", message[:300] or ODD)
            db.add(row)
        return row

    # inside -------------------------------------------------------------------------------

    @contextlib.contextmanager
    def _change(self) -> Iterator[Session]:
        """One change at a time, after jobs of a worker that went away were put back."""
        with self._lock, Session(self.engine, expire_on_commit=False) as db:
            late = time.time() - LEASE_S
            for row in db.exec(select(Job).where(Job.place == "worker", Job.state == "running",
                                                 Job.beat < late)).all():
                row.state, row.progress, row.message = "waiting", 0, AWAY
                db.add(row)
            yield db
            db.commit()


def _both(asked: str, now: dict) -> str:
    """What is asked now, with what the same waiting job was told to do besides: a save right after
    "Even out the sections" must not turn that into a plain rebuild. Of the PC's jobs each choice
    is one of several, so there the last one counts."""
    before = {k: v for k, v in json.loads(asked).items() if v is True and k not in now}
    return json.dumps({**before, **now}, sort_keys=True)


def _end(row: Job, state: str, message: str) -> None:
    row.state, row.message, row.finished_at = state, message, now_iso()
    if state == "done":
        row.progress = 1


def _once_more(row: Job) -> None:
    row.state, row.worker, row.progress = "waiting", None, 0
    row.attempts, row.again, row.message = 0, False, ""


def shape(row: Job) -> dict:
    kind = KINDS.get(row.kind)
    return {"id": row.id, "ref": row.ref, "kind": row.kind,
            "title": kind.title if kind else row.kind, "where": row.place, "state": row.state,
            "progress": round(row.progress, 3), "message": row.message, "author": row.author,
            "created_at": row.created_at, "started_at": row.started_at,
            "finished_at": row.finished_at}


def enqueue(app: FastAPI, ref: str, kind: str, params: dict | None, author: str) -> Job:
    return app.state.jobs.enqueue(ref, kind, params, author)


# ── the light kinds ──────────────────────────────────────────────────────
#: No song of the band lasts this long (the longest recording is just over ten minutes); twelve
#: minutes of click take 280 MB while they are made, and a typing mistake in the bars must not
#: take all there is.
MAX_SECONDS = 12 * 60
RATE = 48_000


def _length_needs(song: Song) -> str:
    if song.drums_origin == "a-cappella":
        return "This song is sung without a count-in."
    if project_length_seconds(song) > MAX_SECONDS:
        return "This song comes out longer than 10 minutes. Check the tempo and the bars."
    return "" if song.count_in_bars else "This song starts without a count-in."


def make_count_in(run: JobRun) -> str:
    """`render/sticks.wav`, and `render/click.wav` when the length of the song is known or its
    beat map says how far the recording goes: a click of a guessed length would stop in the
    middle of the song."""
    song = run.work("practice/align.yaml")
    timeline = song.timeline()
    made = []
    if run.params.get("only") != "click":
        made.append("render/sticks.wav")
        _write_wav(song.path(made[0]), render_sticks(timeline, sample_rate=RATE))
        run.progress(0.3, "The sticks are ready. Making the click for the rehearsal.")
    bars = song.bars or song.mapped_bars()
    if bars:
        click = song.path("render/click.wav")
        _write_wav(click, render_click(timeline, bars, sample_rate=RATE, accent_downbeat=bool(
            song.click.get("accent_downbeat", True))))
        provenance.stamp(song, click, step="click")
        made.append("render/click.wav")
    run.save(song, *made)
    return ("The count-in and the rehearsal click are ready." if bars else
            "The count-in is ready. For a rehearsal click, fill in how many bars the song has.")


def keep_click_current(jobs: Jobs, ref: str, author: str) -> None:
    """Make the click again when the tempo, the bars or the count-in moved under it: an old one
    starts right and drifts further off with every bar. Only one a command made and nobody has
    replaced since (`provenance`), and only the click: sticks somebody uploaded must stay, and the
    site's own are the Reaper project's to keep (`reaper_jobs._dummy`)."""
    try:
        entry = provenance.verdict(jobs.store.song(*ref.split("/")), "render/click.wav")
        if entry is None or entry.state != "stale":
            return
        if any(r.kind == "count_in" and r.state in OPEN for r in jobs.of_song(ref)):
            return  # it starts over by itself when the song changes under it
        with contextlib.suppress(ApiError):
            jobs.enqueue(ref, "count_in", {"only": "click"}, author or "The site")
    except (ApiError, ProjectError, OSError, ValueError):
        log.exception("%s: the click was not made again", ref)


def _click_follows(jobs: Jobs, row: FileVersion) -> None:
    if row.path == MANIFEST_NAME and row.ref in jobs.store.refs():
        keep_click_current(jobs, row.ref, row.author)


def _clicks_at_start(jobs: Jobs) -> None:
    for ref in jobs.store.refs():
        keep_click_current(jobs, ref, "The site")


WATCHERS.append(_click_follows)
AT_START.append(_clicks_at_start)


def _write_wav(path: Path, samples: np.ndarray) -> None:
    """16 bits, and a block at a time to need little memory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        for start in range(0, len(samples), RATE * 10):
            block = np.clip(samples[start:start + RATE * 10], -1, 1) * 32767
            out.writeframes(block.astype("<i2").tobytes())


def make_title_card(run: JobRun) -> str:
    """`video/<slug>-card.png`, as `rambass video card` makes it."""
    song = run.work()
    name = f"video/{song.slug}-card.png"
    words = song.path("video", "card.ass")
    words.parent.mkdir(parents=True, exist_ok=True)
    words.write_text(card_ass(_wrapped(song.title), duration=1.0), encoding="utf-8")
    render_card(song.path(name), words, duration=1.0)
    run.save(song, name)
    return "The title card is ready."


def _wrapped(title: str) -> str:
    return " ".join(title.split())


register("count_in", make_count_in, "Make the count-in", needs=_length_needs,
         fields=("tempo", "count_in", "bars", "click"))
register("title_card", make_title_card, "Make the title card", fields=("title", "slug"))


def _pedal(module: Any) -> None:
    register("pedal_midi", lambda run: module.make_pedal_midi(run.store, run.ref,
                                                              author=run.author),
             "Make the pedal changes file",
             needs=lambda song: "" if song.patch_changes else "List the pedal changes first.")


def _drums(module: Any) -> None:
    register("drums_rebuild", module.rebuild, "Rebuild the drum part", needs=own_drums)


def _align(module: Any) -> None:
    register(module.FIT, module.fit, "Find the beats in the recording", needs=module.fit_needs,
             fields=module.FIT_FIELDS)
    register(module.KIND, module.make, "Line the band up with the click", needs=module.needs,
             fields=module.FIELDS)
    if module.on_change not in WATCHERS:
        WATCHERS.append(module.on_change)
    if module.at_start not in AT_START:
        AT_START.append(module.at_start)


def _place(module: Any) -> None:
    register(module.KIND, module.place, "Put the drums on the click by the beats of the recording",
             needs=module.needs, fields=module.FIELDS)
    if module.on_change not in WATCHERS:
        WATCHERS.append(module.on_change)
    if module.at_start not in AT_START:
        AT_START.append(module.at_start)


def _lyrics(module: Any) -> None:
    register(module.KIND, module.make, "Make the lyrics files", needs=module.needs,
             fields=module.FIELDS)
    if module.on_change not in WATCHERS:
        WATCHERS.append(module.on_change)
    if module.at_start not in AT_START:
        AT_START.append(module.at_start)


def _reaper(module: Any) -> None:
    register(module.KIND, module.make, "Make the Reaper project", needs=module.needs)
    if module.on_change not in WATCHERS:
        WATCHERS.append(module.on_change)
    if module.at_start not in AT_START:
        AT_START.append(module.at_start)


#: Kinds other modules bring. A module may also call `register` itself when it is imported. One
#: that is not there is left out. The order is the order their watchers look at a change: the
#: map is fitted before the drums are placed by it.
OTHERS: dict[str, Callable[[Any], None]] = {"drum_jobs": _drums, "pedal_jobs": _pedal,
                                            "align_jobs": _align, "place_jobs": _place,
                                            "lyrics_jobs": _lyrics, "reaper_jobs": _reaper}


def _load_the_others() -> None:
    for module, add in OTHERS.items():
        name = f"{__package__}.{module}"
        before = set(KINDS)
        try:
            loaded = importlib.import_module(name)
            if set(KINDS) == before:
                add(loaded)
        except Exception as exc:  # noqa: BLE001 -- one broken kind must not stop the site
            if not (isinstance(exc, ModuleNotFoundError) and exc.name == name):
                log.exception("%s does not load", name)
