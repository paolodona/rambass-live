"""The only code that writes song files on the server (docs/hosted.md, "Store").

Every write names the version it replaces, happens under that song's lock, lands with an
atomic replace and leaves a row in `file_versions`. The bytes of files up to 5 MB are kept in
`blobs/` so an earlier version can be put back. Of a bigger file somebody sent (a base, a video, a
recording) the last two earlier versions stay, until the room is needed; what a job can make again
is only recorded.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import logging
import math
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

import yaml
from sqlalchemy import Engine, func
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, col, delete, select, update

from ..manifest import MANIFEST_NAME, Song, load_song, save_song
from ..project import Project, ProjectError
from ..reaper import project_length_seconds
from ..songfiles import (
    PROJECT_REF,
    SLUG,
    SUBFOLDERS,
    is_scratch,
    path_problem,
    size_problem,
    valid_ref,
)
from .db.models import FileHash, FileVersion

log = logging.getLogger("live.store")

BLOB_LIMIT = 5 * 1024 * 1024
#: Where the last `KEEP_BIG` earlier versions of files over the limit are kept too.
BIG_KEPT_IN = ("render/", "video/", "source/")
KEEP_BIG = 2
CHUNK = 1024 * 1024
SOURCES = ("site", "drive", "cli", "job")


class StoreError(Exception):
    """Base of what the store refuses; the message is a sentence for a person."""


class NotFound(StoreError):
    pass


class BadPath(StoreError):
    pass


class Invalid(StoreError):
    """The new content is not something the rest of the site could read."""


class TooBig(StoreError):
    pass


class NotRestorable(StoreError):
    pass


class Conflict(StoreError):
    def __init__(self, current: str | None, author: str | None) -> None:
        who = f" by {author}" if author else ""
        super().__init__(f"This was changed{who} in the meantime. Reload to see the newest version."
                         if current else "This file is no longer there. Reload the page.")
        self.current = current
        self.author = author


class Store:
    def __init__(self, root: Path, blobs: Path, engine: Engine) -> None:
        self.root = Path(root).resolve()
        self.blobs = Path(blobs)
        self.engine = engine
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()
        self._seq = threading.Lock()
        self._listeners: list[Callable[[FileVersion], None]] = []

    # looking ------------------------------------------------------------------------------

    @property
    def project(self) -> Project:
        return Project(self.root)

    def refs(self) -> list[str]:
        return [f"{d.parent.name}/{d.name}" for d in self.project.song_dirs()]

    def songs(self) -> list[Song]:
        """Every song that loads. One broken `song.yaml` must not take the whole set down."""
        found = []
        for directory in self.project.song_dirs():
            try:
                found.append(load_song(directory))
            except (*UNREADABLE, OSError):
                log.exception("%s/%s does not load", directory.parent.name, directory.name)
        return found

    def song(self, album: str, folder: str) -> Song:
        return load_song(self._dir(f"{album}/{folder}"))

    def _dir(self, ref: str) -> Path:
        """The folder of `ref`, which must exist. `valid_ref` allows only two plain slugs, so
        nothing a request can say leads outside `songs/`."""
        if ref == PROJECT_REF:
            return self.root
        if valid_ref(ref):
            directory = self.project.songs_dir.joinpath(*ref.split("/"))
            if (directory / MANIFEST_NAME).is_file():
                return directory
        raise NotFound("There is no such song.")

    def path(self, ref: str, path: str) -> Path:
        """Where `path` of `ref` is on disk (it may not exist yet). Raises BadPath."""
        base = self._dir(ref)
        problem = path_problem(ref, path)
        if problem:
            raise BadPath(problem)
        target = base.joinpath(*path.split("/"))
        if not target.resolve().is_relative_to(base.resolve()):  # a link that leads out
            raise BadPath(f"{path!r} is not a file that belongs to a song.")
        return target

    def files(self, ref: str) -> list[str]:
        """Every shareable file of `ref`, sorted."""
        base = self._dir(ref)
        if ref == PROJECT_REF:
            found = base.glob("setlists/*.yaml")
        else:
            found = (p for top in ("*", *(f"{s}/**/*" for s in SUBFOLDERS)) for p in base.glob(top))
        names = (p.relative_to(base).as_posix() for p in found if p.is_file())
        return sorted(n for n in names if not is_scratch(n) and path_problem(ref, n) is None)

    def listing(self) -> Iterator[tuple[str, str, str, int]]:
        """`(ref, path, sha256, size)` of every shareable file, setlists first."""
        with Session(self.engine) as db:
            known = {(r.ref, r.path): (r.size, r.mtime_ns, r.sha256)
                     for r in db.exec(select(FileHash))}
        for ref in (PROJECT_REF, *self.refs()):
            base = self._dir(ref)
            for path in self.files(ref):
                try:
                    stat = (base / path).stat()
                    size, mtime, sha = known.get((ref, path), (0, 0, ""))
                    if not sha or (size, mtime) != (stat.st_size, stat.st_mtime_ns):
                        sha = self.version(ref, path) or ""
                except FileNotFoundError:
                    continue
                if sha:
                    yield ref, path, sha, stat.st_size

    def open(self, ref: str, path: str) -> tuple[BinaryIO, str, os.stat_result]:
        """The file opened for reading, with the sha256 and stat of exactly those bytes."""
        target = self.path(ref, path)
        try:
            handle = target.open("rb")
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            raise NotFound("This file is not there.") from None
        try:
            stat = os.fstat(handle.fileno())
            sha = self._cached_hash(ref, path, stat)
            if sha is None:
                sha = _hash(handle)
                handle.seek(0)
                self._remember_hash(ref, path, stat, sha)
        except BaseException:
            handle.close()
            raise
        return handle, sha, stat

    def version(self, ref: str, path: str) -> str | None:
        target = self.path(ref, path)
        if not target.is_file():
            return None
        try:
            stat = target.stat()
            sha = self._cached_hash(ref, path, stat)
            if sha is None:
                handle, sha, _stat = self.open(ref, path)
                handle.close()
            return sha
        except (FileNotFoundError, NotFound):
            return None

    def _cached_hash(self, ref: str, path: str, stat: os.stat_result) -> str | None:
        with Session(self.engine) as db:
            row = db.get(FileHash, (ref, path))
            if row and (row.size, row.mtime_ns) == (stat.st_size, stat.st_mtime_ns):
                return row.sha256
        return None

    def _remember_hash(self, ref: str, path: str, stat: os.stat_result, sha: str) -> None:
        with Session(self.engine) as db:
            db.exec(_hash_row(ref, path, stat, sha))
            db.commit()

    # writing ------------------------------------------------------------------------------

    @contextlib.contextmanager
    def lock(self, ref: str) -> Iterator[None]:
        with self._guard:
            lock = self._locks.setdefault(ref, threading.RLock())
        with lock:
            yield

    def write(self, ref: str, path: str, data: bytes | Path, *, author: str,
              base_version: str | None, source: str = "site", note: str = "",
              move: bool = False) -> FileVersion:
        """Replace (or create) one file. `base_version` is the version the writer saw, None for
        "must not exist yet"; anything else on disk raises Conflict and changes nothing.
        Writing what is already there is not a change: it returns the version there is.
        `move=True` lets the store take a `Path` instead of copying it."""
        _check_source(source)
        with self.lock(ref):
            target = self.path(ref, path)
            row = self._replace(ref, path, target, data, author=author, base_version=base_version,
                                source=source, note=note, move=move)
        if row is None:
            return self._latest(ref, path)
        self._notify(row)
        return row

    def remark(self, ref: str, path: str, note: str, *, author: str, base_version: str) -> None:
        """Say something new about the version that is there, whose content stays as it is. Nobody
        who follows changes has to know."""
        with self.lock(ref):
            current = self.version(ref, path)
            if current is None or current != base_version:
                raise Conflict(current, self._author(ref, path))
            last = self._last_row(ref, path)
            size = self.path(ref, path).stat().st_size
            with self._session() as db:
                self._add(db, FileVersion(seq=0, ref=ref, path=path, sha256=current, size=size,
                                          author=author, source="site", note=note,
                                          restorable=bool(last and last.restorable)))
                db.commit()

    def create_song(self, ref: str, data: bytes, *, author: str, source: str = "cli",
                    note: str = "") -> FileVersion:
        """A song the server does not have yet: its folder and `song.yaml`."""
        _check_source(source)
        if ref == PROJECT_REF or not valid_ref(ref):
            raise BadPath(f"{ref!r} is not a name a song folder can have.")
        with self.lock(ref):
            if ref in self.refs():
                raise Conflict(self.version(ref, MANIFEST_NAME), self._author(ref, MANIFEST_NAME))
            target = self.project.songs_dir.joinpath(*ref.split("/")) / MANIFEST_NAME
            _check_content(ref, MANIFEST_NAME, data)  # before a folder is made
            row = self._replace(ref, MANIFEST_NAME, target, data, author=author, base_version=None,
                                source=source, note=note, move=False)
        assert row is not None
        self._notify(row)
        return row

    def edit_song(self, ref: str, fn: Callable[[Song], None], *, author: str,
                  base_version: str | None, note: str = "") -> FileVersion:
        """Change `song.yaml` through the manifest. A bad edit raises Invalid, changes nothing."""
        with self.lock(ref):
            current = self.version(ref, MANIFEST_NAME)
            if base_version != current:
                raise Conflict(current, self._author(ref, MANIFEST_NAME))
            directory = self._dir(ref)
            song = load_song(directory)
            try:
                fn(song)
                song.validate()
                with tempfile.TemporaryDirectory() as tmp:
                    data = save_song(song, Path(tmp)).read_bytes().replace(b"\r\n", b"\n")
            except (ProjectError, ValueError, TypeError) as exc:
                raise Invalid(_plain(exc, song)) from exc
            return self.write(ref, MANIFEST_NAME, data, author=author, base_version=current,
                              note=note)

    def remove(self, ref: str, path: str, *, author: str, base_version: str | None,
               source: str = "site") -> FileVersion:
        _check_source(source)
        if ref == PROJECT_REF or path == MANIFEST_NAME:
            raise BadPath("This file cannot be removed.")
        with self.lock(ref):
            target = self.path(ref, path)
            current = self.version(ref, path)
            if current is None:
                raise NotFound("This file is not there.")
            if current != base_version:
                raise Conflict(current, self._author(ref, path))
            size = target.stat().st_size
            kept = self._keep_old(path, current, target)
            with self._session() as db:
                row = self._add(db, FileVersion(
                    seq=0, ref=ref, path=path, sha256=current, size=size, author=author,
                    source=source, removed=True, restorable=kept))
                db.flush()
                db.exec(delete(FileHash).where(col(FileHash.ref) == ref,
                                               col(FileHash.path) == path))
                dropped = self._mark_big(db, ref, path, None)
                target.unlink()
                db.commit()
                db.refresh(row)
            self._drop(dropped)
        self._notify(row)
        return row

    def _replace(self, ref: str, path: str, target: Path, data: bytes | Path, *, author: str,
                 base_version: str | None, source: str, note: str,
                 move: bool) -> FileVersion | None:
        """The write itself, lock held. None when the content is already there."""
        size = len(data) if isinstance(data, bytes) else data.stat().st_size
        if problem := size_problem(path, size):
            raise TooBig(problem)
        current = self._current(ref, path, target)
        incoming_sha = _sha(data)
        if current == incoming_sha:
            self._ensure_recorded(ref, path, target, current)
            return None
        if current != base_version:
            raise Conflict(current, self._author(ref, path))
        _check_content(ref, path, data)
        if current is not None:
            self._ensure_recorded(ref, path, target, current)
            self._keep_old(path, current, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.parent / f".{uuid4().hex}.tmp"
        try:
            if isinstance(data, Path) and move:
                shutil.move(data, staged)
            elif isinstance(data, Path):
                shutil.copyfile(data, staged)
            else:
                staged.write_bytes(data)
            with staged.open("rb+") as handle:
                os.fsync(handle.fileno())
            stat = staged.stat()
            kept = stat.st_size <= BLOB_LIMIT
            if kept:
                self._keep(incoming_sha, staged)
            with self._session() as db:
                row = self._add(db, FileVersion(
                    seq=0, ref=ref, path=path, sha256=incoming_sha, size=stat.st_size,
                    author=author, source=source, note=note, restorable=kept))
                db.flush()  # what the database would refuse, it refuses before the file moves
                db.exec(_hash_row(ref, path, stat, incoming_sha))
                dropped = self._mark_big(db, ref, path, incoming_sha)
                _swap(staged, target)
                db.commit()
                db.refresh(row)
            self._drop(dropped)
            return row
        finally:
            staged.unlink(missing_ok=True)

    def _current(self, ref: str, path: str, target: Path) -> str | None:
        return self.version(ref, path) if target.is_file() else None

    def _ensure_recorded(self, ref: str, path: str, target: Path, sha: str) -> None:
        """A file that got here some other way (a restored backup) has no row: give it one, so
        the first change made on the site can be undone too."""
        last = self._last_row(ref, path)
        if last and last.sha256 == sha and not last.removed:
            return
        size = target.stat().st_size
        kept = size <= BLOB_LIMIT
        if kept:
            self._keep(sha, target)
        with self._session() as db:
            self._add(db, FileVersion(seq=0, ref=ref, path=path, sha256=sha, size=size, author="",
                                      source="job", note="Already there", restorable=kept))
            db.commit()

    @contextlib.contextmanager
    def _session(self) -> Iterator[Session]:
        """One writer at a time numbers the versions."""
        with self._seq, Session(self.engine, expire_on_commit=False) as db:
            yield db

    @staticmethod
    def _add(db: Session, row: FileVersion) -> FileVersion:
        row.seq = (db.exec(select(func.max(FileVersion.seq))).one() or 0) + 1
        db.add(row)
        return row

    # history ------------------------------------------------------------------------------

    def history(self, ref: str, path: str | None = None, limit: int = 50) -> list[FileVersion]:
        """Newest first."""
        query = select(FileVersion).where(FileVersion.ref == ref)
        if path is not None:
            query = query.where(FileVersion.path == path)
        with Session(self.engine) as db:
            return list(db.exec(query.order_by(col(FileVersion.seq).desc()).limit(limit)))

    def restore(self, ref: str, version_id: str, *, author: str) -> FileVersion:
        with Session(self.engine) as db:
            row = db.get(FileVersion, version_id)
        if row is None or row.ref != ref:
            raise NotFound("There is no such version.")
        blob = self.blob(row.sha256)
        if not row.restorable or blob is None:
            raise NotRestorable("The site no longer has this version. Of a big file it keeps the "
                                "last two, and of what it can make again none.")
        when = row.created_at[:16].replace("T", " ")
        with self.lock(ref):
            return self.write(ref, row.path, blob, author=author,
                              base_version=self.version(ref, row.path),
                              note=f"Put back the version of {when}")

    def blob(self, sha: str) -> Path | None:
        path = self.blobs / sha[:2] / sha
        return path if path.is_file() else None

    # big files ----------------------------------------------------------------------------

    def _keep_old(self, path: str, sha: str, target: Path) -> bool:
        """Keep the content that is about to go, when it is of a kind that is kept."""
        if target.stat().st_size > BLOB_LIMIT and not path.startswith(BIG_KEPT_IN):
            return False
        self._keep(sha, target, link=True)
        return True

    def _mark_big(self, db: Session, ref: str, path: str, current: str | None) -> list[str]:
        """Say which big versions of this file can be put back: the last `KEEP_BIG` that are not
        the one in use. Returns the contents nothing needs any more; `_drop` them once this is
        committed."""
        rows = db.exec(select(FileVersion).where(
            FileVersion.ref == ref, FileVersion.path == path, FileVersion.size > BLOB_LIMIT
        ).order_by(col(FileVersion.seq).desc())).all()
        earlier = [sha for sha in dict.fromkeys(row.sha256 for row in rows)
                   if sha != current and self.blob(sha)]
        for row in rows:
            row.restorable = row.sha256 in earlier[:KEEP_BIG]
            db.add(row)
        db.flush()
        return self._unneeded(db, {row.sha256 for row in rows})

    @staticmethod
    def _unneeded(db: Session, shas: set[str]) -> list[str]:
        return [sha for sha in shas if db.exec(select(FileVersion.id).where(
            FileVersion.sha256 == sha, col(FileVersion.restorable))).first() is None]

    def _drop(self, shas: list[str]) -> None:
        for sha in shas:
            with contextlib.suppress(OSError):  # being sent right now on Windows: next time
                (self.blobs / sha[:2] / sha).unlink()

    def drop_oldest(self) -> bool:
        """Give up the big version that was replaced longest ago, to make room. False: none."""
        with self._session() as db:
            replaced: dict[str, int] = {}
            places = db.exec(select(FileVersion.ref, FileVersion.path).where(
                FileVersion.size > BLOB_LIMIT, col(FileVersion.restorable)).distinct()).all()
            for ref, path in places:
                following = None  # the change that came after the row looked at
                for row in db.exec(select(FileVersion).where(
                        FileVersion.ref == ref, FileVersion.path == path
                ).order_by(col(FileVersion.seq).desc())):
                    if row.restorable and row.size > BLOB_LIMIT:
                        gone = row.seq if row.removed or following is None else following
                        replaced[row.sha256] = max(gone, replaced.get(row.sha256, 0))
                    following = row.seq
            if not replaced:
                return False
            sha = min(replaced, key=replaced.__getitem__)
            db.exec(update(FileVersion).where(col(FileVersion.sha256) == sha)
                    .values(restorable=False))
            db.commit()
        self._drop([sha])
        return True

    def _keep(self, sha: str, source: Path, *, link: bool = False) -> None:
        """`link`: the source is about to be replaced or removed, so its bytes can stay where
        they are instead of being copied."""
        path = self.blobs / sha[:2] / sha
        if path.is_file():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        if link:
            with contextlib.suppress(OSError):  # another disk, or one that cannot
                os.link(source, path)
                return
        tmp = path.with_name(f".{uuid4().hex}.tmp")
        try:
            shutil.copyfile(source, tmp)
            _swap(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def _last_row(self, ref: str, path: str) -> FileVersion | None:
        rows = self.history(ref, path, limit=1)
        return rows[0] if rows else None

    def _latest(self, ref: str, path: str) -> FileVersion:
        row = self._last_row(ref, path)
        assert row is not None
        return row

    def _author(self, ref: str, path: str) -> str | None:
        row = self._last_row(ref, path)
        return (row.author or None) if row else None

    # listeners ----------------------------------------------------------------------------

    def subscribe(self, fn: Callable[[FileVersion], None]) -> None:
        """`fn` is called after each committed change, in the writer's thread: it should queue."""
        self._listeners.append(fn)

    def _notify(self, row: FileVersion) -> None:
        for fn in list(self._listeners):
            try:
                fn(row)
            except Exception:  # noqa: BLE001 -- the file is written; a listener cannot undo that
                log.exception("a store listener failed for %s %s", row.ref, row.path)


def _hash_row(ref: str, path: str, stat: os.stat_result, sha: str):
    """An upsert: two people opening a new file at once both write this row."""
    found = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "sha256": sha}
    return insert(FileHash).values(ref=ref, path=path, **found).on_conflict_do_update(
        index_elements=["ref", "path"], set_=found)


def _check_source(source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}")


def _hash(handle: BinaryIO) -> str:
    digest = hashlib.sha256()
    while block := handle.read(CHUNK):
        digest.update(block)
    return digest.hexdigest()


def _sha(data: bytes | Path) -> str:
    if isinstance(data, bytes):
        return hashlib.sha256(data).hexdigest()
    with data.open("rb") as handle:
        return _hash(handle)


def _swap(staged: Path, target: Path) -> None:
    """`os.replace`, patient with Windows (a developer's machine), where a file somebody is
    reading cannot be replaced for that moment. On the server the first try is the only one."""
    for wait in (0.02, 0.1, 0.4, 1.0):
        try:
            os.replace(staged, target)
            return
        except PermissionError:
            time.sleep(wait)
    os.replace(staged, target)


#: What reading a `song.yaml` that makes no sense can raise.
UNREADABLE = (ProjectError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError,
              RecursionError, yaml.YAMLError)
#: The longest each of these may be; they are plain text, whatever YAML can say.
TEXTS = {"slug": 80, "title": 200, "album": 200, "key": 40, "notes": 20_000}
MAX_BARS, MAX_COUNT_IN = 2000, 16


class _PlainLoader(yaml.SafeLoader):
    """YAML without references. One line that repeats another ten times, five levels deep, is
    a file of 1 KB that fills the memory as soon as somebody turns it into text."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("it refers to another part of itself, which the site does not read")
        return super().compose_node(parent, index)


def _check_song(content: dict) -> None:
    """What `Song` accepts and a page could not be drawn from."""
    for name, most in TEXTS.items():
        value = content.get(name)
        if isinstance(value, (dict, list)) or len(str(value)) > most:
            raise ValueError(f"{name} has to be plain text, up to {most} letters")
    song = Song.from_dict(content)
    if not SLUG.fullmatch(song.slug):
        raise ValueError("slug has to be small letters, digits and single dashes")
    for name, path in (("source.audio", f"source/{song.source_audio}"),
                       ("source.backing_track", f"render/{song.backing_track}"),
                       ("video.lyrics", f"video/{song.lyrics_file}")):
        # The folder is only there to have one; what counts is that the name stays inside it.
        if not path.endswith("/") and path_problem("a/b", path):
            raise ValueError(f"{name} has to be the name of a file of this song")
    if not (0 <= song.bars <= MAX_BARS and 0 <= song.count_in_bars <= MAX_COUNT_IN
            and all(s.bar <= MAX_BARS for s in song.sections)):
        raise ValueError(f"a song has up to {MAX_BARS} bars and a count-in of {MAX_COUNT_IN}")
    if not (math.isfinite(song.bpm) and math.isfinite(project_length_seconds(song))):
        raise ValueError("its tempo is not a number")


def _check_content(ref: str, path: str, data: bytes | Path) -> None:
    """Refuse YAML the pages read when they could not load it afterwards."""
    if path not in (MANIFEST_NAME, "provenance.yaml") and ref != PROJECT_REF:
        return
    size = len(data) if isinstance(data, bytes) else data.stat().st_size
    if problem := size_problem(path, size):
        raise TooBig(problem)
    raw = data if isinstance(data, bytes) else data.read_bytes()
    try:
        content = yaml.load(io.StringIO(raw.decode("utf-8")), Loader=_PlainLoader)  # noqa: S506
        if not isinstance(content, dict):
            raise ValueError("it is not a list of settings")
        if path == MANIFEST_NAME:
            _check_song(content)
        elif ref != PROJECT_REF:
            return  # the record of how files were made: a mapping is all the pages need
        elif not isinstance(content.get("songs") or [], list):
            raise ValueError("its songs are not a list")
    except UNREADABLE as exc:
        raise Invalid(f"{path} cannot be read: {exc}") from exc


def _plain(exc: Exception, song: Song) -> str:
    text = str(exc).removeprefix(f"{song.slug}: ")
    return text[:1].upper() + text[1:] if text else "That value does not work."
