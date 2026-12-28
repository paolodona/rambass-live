"""The sync itself: one background thread that keeps the song folders and Drive the same.

Every decision is made from state, never from an event. A row in ``drive_files`` remembers
what both sides held at the last sync; :meth:`DriveSync._settle` looks at both sides *now*
and does whatever that asks for. Uploads, change feeds, full listings and people's clicks
only mark a row ``waiting``. So a restart, a change reported twice or a stale listing can
at worst cause one more look, never a wrong copy.

What it may not do, whatever the state: delete anything on either side, write to a Drive
file the app did not create, or write a Reaper project other than the app's own one
(`names.project_path`), which holds a person's work too: see :meth:`DriveSync._both`.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy import Engine, func, or_
from sqlmodel import Session, col, delete, select

from ...songfiles import size_problem
from ..page import running_order
from ..room import Room
from ..store import BIG_KEPT_IN, BLOB_LIMIT, Conflict, NotFound, Store, StoreError
from . import names
from .client import (
    FOLDER_MIME,
    GLOBAL_CODES,
    READER,
    WRITER,
    AdminTokens,
    DriveClient,
    DriveError,
    ReaderTokens,
    check_service_account,
)
from .models import DriveFile, DriveFolder, DriveSeen, DriveState
from .publish import publish
from .secrets import SERVICE_ACCOUNT, TOKEN, Secrets

log = logging.getLogger("live.drive")

ROOT_NAME = "Rambass Live"
POLL_S = 60
FULL_S = 3600
TICK_S = 5
KEEP_FREE = 1024**3  # never fill the server's disk with somebody's session bounce
PAUSE_S = {"quota": 3600, "api_off": 600, "auth": 3600, "folder_gone": 600,
           "rate": 60, "network": 60, "server": 60}
NATIVE = "application/vnd.google-apps."


def iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hands_off(link: DriveFile) -> bool:
    """A Reaper project somebody else made: read, and never written."""
    return names.is_reaper_project(link.path) and not (
        link.ours and link.path == names.project_path(link.ref))


class DriveSync:
    def __init__(
        self,
        settings: Any,
        engine: Engine,
        store: Store,
        *,
        http: httpx.Client | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.settings, self.engine, self.store = settings, engine, store
        self.secrets = Secrets(Path(settings.data_dir) / "secrets")
        self.http = http or httpx.Client(timeout=httpx.Timeout(60, connect=15))
        self.clock = clock
        self.room = Room(Path(settings.data_dir), engine,
                         getattr(settings, "max_data_gb", 40) * 1024**3,
                         reclaim=store.drop_oldest)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._sleep = sleep or (lambda s: self._stop.wait(s) and None)
        self._dirty: deque[tuple[str, str]] = deque()
        self._cycle_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._clients: dict[str, tuple[Any, DriveClient | None]] = {}
        self._paused: dict[str, float] = {}
        self.problems: dict[str, str] = {}  # side -> code
        self._force_full = self._force_poll = self._force_scan = True
        self._last_scan = self._last_root = self._last_tidy = float("-inf")
        self._last_publish = self._last_checked_show = float("-inf")
        #: Told the ref of a song when one of its files got another name or place in Drive.
        self.on_names: list[Callable[[str], None]] = []
        self._names: dict[str, set[tuple[str, str, str]]] | None = None
        self._checked: set[str] = set()  # folders seen alive in this cycle

    # life -------------------------------------------------------------------
    def start(self) -> None:
        self.store.subscribe(self.on_store_change)
        self._thread = threading.Thread(target=self._loop, name="drive-sync", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_once()
            self._wake.wait(TICK_S)
            self._wake.clear()

    def check_now(self) -> None:
        """Somebody pressed "Check now", or just repaired something: no waiting."""
        self._paused.clear()
        self._force_full = self._force_poll = self._force_scan = True
        self._last_root = self._last_publish = self._last_checked_show = float("-inf")
        with Session(self.engine) as db:
            for link in db.exec(select(DriveFile).where(DriveFile.state == "failed")):
                link.next_try = 0
            db.commit()
        self._wake.set()

    def wake(self) -> None:
        self._wake.set()

    def on_store_change(self, version: Any) -> None:
        """Runs in the writer's thread: remember and get out of the way."""
        if names.goes_up(version.path, version.ref) or names.is_reaper_project(version.path):
            self._dirty.append((version.ref, version.path))
            self._wake.set()

    # credentials ------------------------------------------------------------
    @property
    def configured(self) -> bool:
        return bool(self.settings.google_client_id and self.settings.google_client_secret)

    def _client(self, side: str) -> DriveClient | None:
        """The client for *side*, or None when there is no credential for it."""
        name = TOKEN if side == WRITER else SERVICE_ACCOUNT
        stamp = self.secrets.stamp(name)
        known = self._clients.get(side)
        if known and known[0] == stamp:
            return known[1]
        client = None
        self._paused.pop(side, None)
        self.problems.pop(side, None)
        if stamp is not None:
            if side == WRITER and self.configured:
                client = self.make_client(AdminTokens(
                    self.http, self.secrets, self.settings.google_client_id,
                    self.settings.google_client_secret))
            elif side == READER:
                try:
                    key = check_service_account(self.secrets.read(SERVICE_ACCOUNT))
                    client = self.make_client(ReaderTokens(self.http, key))
                except ValueError:
                    self.problems[READER] = "bad_key"
        self._clients[side] = (stamp, client)
        return client

    def make_client(self, tokens: AdminTokens) -> DriveClient:
        return DriveClient(self.http, tokens, sleep=self._sleep, stopped=self._stop.is_set)

    def writer(self) -> DriveClient | None:
        client = self._client(WRITER)
        return None if self._paused.get(WRITER, 0) > self.clock() else client

    def reader(self) -> DriveClient | None:
        client = self._client(READER)
        return None if self._paused.get(READER, 0) > self.clock() else client

    def reader_email(self) -> str | None:
        try:
            data = self.secrets.read(SERVICE_ACCOUNT)
        except ValueError:
            return None
        email = (data or {}).get("client_email")
        return email if isinstance(email, str) else None

    def _trouble(self, error: DriveError) -> None:
        """This side cannot work for now. Files keep waiting; nothing is lost."""
        if error.code == "stopped":
            return
        if self.problems.get(error.side) != error.code:
            log.warning("drive %s: %s", error.side, error.code)
        self.problems[error.side] = error.code
        wait = max(PAUSE_S.get(error.code, 60), error.retry_after or 0)
        self._paused[error.side] = self.clock() + wait

    @staticmethod
    def explain(error: DriveError) -> str:
        return (PROBLEMS.get((error.side, error.code)) or PROBLEMS.get(("", error.code))
                or FILE_MESSAGES.get(error.code) or "Google Drive did not accept this. Try again.")

    def _fine(self, side: str) -> None:
        if self._paused.get(side, 0) <= self.clock() and self.problems.get(side) != "bad_key":
            self.problems.pop(side, None)

    # small state ------------------------------------------------------------
    def get(self, key: str, default: str = "") -> str:
        with Session(self.engine) as db:
            row = db.get(DriveState, key)
            return row.value if row else default

    def put(self, key: str, value: str) -> None:
        with Session(self.engine) as db:
            db.merge(DriveState(key=key, value=value))
            db.commit()

    @property
    def root_id(self) -> str | None:
        return self._folder_id("root")

    def _folder_id(self, key: str) -> str | None:
        with Session(self.engine) as db:
            return db.exec(select(DriveFolder.folder_id).where(
                DriveFolder.key == key, DriveFolder.ours == 1, DriveFolder.made == 1)).first()

    # one round --------------------------------------------------------------
    def run_once(self) -> None:
        """Never raises: Drive being broken is a line on a panel, not a broken site."""
        with self._cycle_lock:
            try:
                self._cycle()
            except DriveError as exc:
                self._trouble(exc)
            except Exception as exc:  # noqa: BLE001
                _log_bug("a round", exc)

    def _cycle(self) -> None:
        self._checked.clear()
        self._take_dirty()
        writer, reader = self._client(WRITER), self._client(READER)
        self.put_if_changed("connected", "1" if writer else "")
        if writer is None and reader is None:
            return
        now = self.clock()
        if writer and (self._force_scan or now - self._last_scan >= FULL_S):
            self._force_scan = False
            self._last_scan = now
            self._scan_local()
        self._guard(self._make_folders, self.writer())
        self._guard(self._look, self.reader())
        self._copy_from_inbox()
        try:
            self._settle_all()
        finally:
            self._tell_names()
        self._guard(self._publish, self.writer())

    def _publish(self, writer: DriveClient) -> None:
        """The show for the player, once a minute at most: it reads every song."""
        now = self.clock()
        if self.root_id is None or now - self._last_publish < POLL_S:
            return
        self._last_publish = now
        check = now - self._last_checked_show >= FULL_S
        publish(self, writer, check=check)
        if check:
            self._last_checked_show = now

    def _tell_names(self) -> None:
        """A Reaper project points at files by the names they have in Drive."""
        now: dict[str, set[tuple[str, str, str]]] = {}
        with Session(self.engine) as db:
            for ref, *place in db.exec(select(DriveFile.ref, DriveFile.path, DriveFile.folder,
                                              DriveFile.name)):
                if not names.is_reaper_project(place[0]):
                    now.setdefault(ref, set()).add(tuple(place))
        before, self._names = self._names, now
        for ref in now if before is not None else ():
            if now[ref] != before.get(ref):
                for tell in self.on_names:
                    tell(ref)

    def _guard(self, step: Callable[[DriveClient], None], client: DriveClient | None) -> None:
        """One side being down must not stop the other."""
        if client is None:
            return
        try:
            step(client)
            self._fine(client.side)
        except DriveError as exc:
            self._trouble(exc)
        except Exception as exc:  # noqa: BLE001
            _log_bug("one step", exc)

    def put_if_changed(self, key: str, value: str) -> None:
        if self.get(key) != value:
            self.put(key, value)

    # this side --------------------------------------------------------------
    def _take_dirty(self) -> None:
        with Session(self.engine) as db:
            while self._dirty:
                self._mark(db, *self._dirty.popleft())
            db.commit()

    def _mark(self, db: Session, ref: str, path: str) -> None:
        link = db.exec(select(DriveFile).where(
            DriveFile.ref == ref, DriveFile.path == path)).first()
        if link is None:
            place = names.drive_place(path)
            if place is None or not names.goes_up(path, ref) or "/" not in ref:
                return
            folder = f"song:{ref}/{place[0]}"
            link = DriveFile(ref=ref, path=path, folder=folder,
                             name=self._free_name(db, folder, place[1], path))
        elif link.state in ("missing", "left", "conflict"):
            return  # a person decides these; a new local version does not decide for them
        link.state, link.code, link.attempts, link.next_try = "waiting", None, 0, 0
        link.updated_at = iso_now()
        with contextlib.suppress(OSError, StoreError):
            link.size = self.store.path(ref, path).stat().st_size
        db.add(link)
        db.flush()

    @staticmethod
    def _free_name(db: Session, folder: str, name: str, path: str) -> str:
        """Audio/ holds source/ and render/ both, so two files can want one name."""
        taken = {n.casefold() for n in db.exec(
            select(DriveFile.name).where(DriveFile.folder == folder))}
        candidate, n = name, 1
        while candidate.casefold() in taken:
            tag = path.partition("/")[0]
            candidate = names.beside(name, tag if n == 1 else f"{tag} {n}")
            n += 1
        return candidate

    def _scan_local(self) -> None:
        """Files that got here without the store telling us: a first run, a restored backup."""
        with Session(self.engine) as db:
            known = {(x.ref, x.path): x for x in db.exec(select(DriveFile))}
            seen = set()
            for song in self.store.songs():
                if song.directory is None:
                    continue
                ref = f"{song.directory.parent.name}/{song.directory.name}"
                for path in self.store.files(ref):
                    link = known.get((ref, path))
                    seen.add((ref, path))
                    if link is None:
                        if names.goes_up(path, ref) and not song.excluded:
                            self._mark(db, ref, path)
                        continue
                    try:
                        stat = (song.directory / path).stat()
                    except OSError:
                        continue
                    if link.state == "synced" and (
                        (link.size, link.mtime_ns) != (stat.st_size, stat.st_mtime_ns)
                    ):
                        link.state = "waiting"
            for key, link in known.items():
                if key not in seen and link.state == "synced":
                    link.state = "waiting"
            db.commit()

    # folders ----------------------------------------------------------------
    def _make_folders(self, writer: DriveClient) -> None:
        root = self.root_id
        if root:
            if self.clock() - self._last_root >= FULL_S:
                self._check_root(writer, root)
                self.remember_account(writer.about())
                self._last_root = self.clock()
        else:
            self._folder(writer, "root")
        for key in ("show", "inbox", "songs"):
            self._folder(writer, key)
        with Session(self.engine) as db:
            made = set(db.exec(select(DriveFolder.key).where(
                DriveFolder.made == 1, DriveFolder.ours == 1)))
        songs = [s for s in self.store.songs() if s.directory is not None]
        for song in songs:
            if song.excluded:
                continue
            ref = f"{song.directory.parent.name}/{song.directory.name}"
            for part in names.STANDARD:
                if f"song:{ref}/{part}" not in made:
                    self._folder(writer, f"song:{ref}/{part}")
        self._file_song_folders(writer, songs)
        self._bin_album_folders(writer)

    def _song_names(self, songs: list[Any]) -> dict[str, str]:
        """``ref -> folder name``: the number is the song's place in the set, as the site shows
        it. A song that is not in the running order has its title only."""
        by_ref = {f"{s.directory.parent.name}/{s.directory.name}": s for s in songs}
        played = [r for r in running_order(self.store)[1]
                  if r in by_ref and not by_ref[r].excluded]
        place = {ref: number for number, ref in enumerate(played, 1)}
        return {ref: names.song_title(place.get(ref, 0), s.title) for ref, s in by_ref.items()}

    def _file_song_folders(self, writer: DriveClient, songs: list[Any]) -> None:
        """Keep every song folder in Songs, under the name the running order gives it now."""
        if not running_order(self.store)[1]:
            return  # a setlist that cannot be read must not take every number away
        wanted = self._song_names(songs)
        parent = self._folder_id("songs")
        with Session(self.engine, expire_on_commit=False) as db:
            rows = list(db.exec(select(DriveFolder).where(
                col(DriveFolder.key).startswith("song:"),
                DriveFolder.ours == 1, DriveFolder.made == 1)))
        for row in rows:
            name = wanted.get(row.key.partition(":")[2])  # None for the folders inside a song
            if name is None or (row.name, row.parent_id) == (name, parent):
                continue
            found = writer.get(row.folder_id)
            if found is None or found.get("trashed"):
                continue  # made again when something next goes into it
            writer.place(row.folder_id, name, parent, found.get("parents") or [])
            with Session(self.engine) as db:
                row.name, row.parent_id = name, parent
                db.merge(row)
                db.commit()

    def _bin_album_folders(self, writer: DriveClient) -> None:
        """The folders per album the songs were in before. The one thing the site puts in the
        bin: a folder it made itself, with nothing at all left in it."""
        reader = self.reader()
        if reader is None or self.clock() - self._last_tidy < POLL_S:
            return
        with Session(self.engine) as db:
            albums = list(db.exec(select(DriveFolder.folder_id).where(
                col(DriveFolder.key).startswith("album:"), DriveFolder.ours == 1)))
        for folder_id in albums:
            self._last_tidy = self.clock()
            items, whole = reader.children([folder_id])  # the reader sees people's files too
            if items or not whole:
                continue
            writer.trash(folder_id)
            with Session(self.engine) as db:
                db.exec(delete(DriveFolder).where(  # type: ignore[call-overload]
                    col(DriveFolder.folder_id) == folder_id))
                db.commit()

    def _check_root(self, writer: DriveClient, root: str) -> None:
        found = writer.get(root)
        if found is None or found.get("trashed"):
            raise DriveError("folder_gone", WRITER)
        self._checked.add(root)

    def _folder_name(self, key: str) -> tuple[str, str | None]:
        """The name for a folder that has to be made, and the key of the one it goes in."""
        fixed = {"root": (ROOT_NAME, None), "show": ("Show", "root"),
                 "inbox": ("Inbox", "root"), "songs": ("Songs", "root")}
        if key in fixed:
            return fixed[key]
        rest = key.partition(":")[2]
        parts = rest.split("/")
        if len(parts) > 2:
            return parts[-1], f"song:{'/'.join(parts[:-1])}"
        songs = [s for s in self.store.songs() if s.directory is not None]
        # A song.yaml that does not load still has a folder.
        return self._song_names(songs).get(rest) or names.safe_name(parts[1]), "songs"

    def _folder(self, writer: DriveClient, key: str, *, check: bool = False) -> str:
        """The id of the app's folder for *key*, making it, and what it goes in, if needed."""
        with Session(self.engine, expire_on_commit=False) as db:
            row = db.exec(select(DriveFolder).where(
                DriveFolder.key == key, DriveFolder.ours == 1)).first()
        if row and row.made:
            if not check or row.folder_id in self._checked:
                return row.folder_id
            found = writer.get(row.folder_id)
            if found and not found.get("trashed"):
                self._checked.add(row.folder_id)
                return row.folder_id
            if key == "root":
                raise DriveError("folder_gone", WRITER)
            with Session(self.engine) as db:  # somebody removed it: make another
                db.exec(delete(DriveFolder).where(  # type: ignore[call-overload]
                    col(DriveFolder.folder_id) == row.folder_id))
                db.commit()
            row = None
        name, parent_key = self._folder_name(key)
        parent = self._folder(writer, parent_key, check=check) if parent_key else None
        if row is None:
            row = DriveFolder(folder_id=writer.new_id(), key=key, name=name, parent_id=parent,
                              made=0)
        else:
            row.parent_id = parent
        with Session(self.engine, expire_on_commit=False) as db:
            row = db.merge(row)
            db.commit()  # the id is ours before the folder exists: a crash cannot make two
        writer.create_folder(row.folder_id, row.name, parent)
        with Session(self.engine) as db:
            db.merge(DriveFolder(**{**row.model_dump(), "made": 1}))
            db.commit()
        self._checked.add(row.folder_id)
        return row.folder_id

    def forget_root(self) -> None:
        """The folder was deleted for good: the next round makes a new one and fills it."""
        with self._cycle_lock, Session(self.engine) as db:
            db.exec(delete(DriveFolder))  # type: ignore[call-overload]
            db.exec(delete(DriveSeen))  # type: ignore[call-overload]
            for link in db.exec(select(DriveFile)):
                link.file_id = link.remote_id = link.action = link.code = None
                link.synced_md5 = link.synced_sha = link.sending_md5 = None
                link.ours, link.creating, link.state = 1, 0, "waiting"
                link.attempts, link.next_try = 0, 0
            db.commit()

    # looking at Drive -------------------------------------------------------
    def _full_due(self) -> bool:
        return self.clock() - float(self.get("last_full", "0") or 0) >= FULL_S

    def _look(self, reader: DriveClient) -> None:
        root = self.root_id
        if root is None:
            return
        token = self.get("page_token")
        if self._force_full or not token or self._full_due():
            self._full(reader, root)
        elif self._force_poll or self.clock() - float(self.get("last_poll", "0")) >= POLL_S:
            self._poll(reader, root, token)

    def _full(self, reader: DriveClient, root: str) -> None:
        found = reader.get(root)
        if found is None:
            self.put_if_changed("shared", "")
            raise DriveError("not_shared", READER, retry_after=POLL_S)
        self.put_if_changed("shared", "1")
        if found.get("trashed"):
            raise DriveError("folder_gone", READER)
        token = reader.start_page_token()  # before the listing, so nothing falls between
        level = {root: "root"}
        files: dict[str, list[dict[str, Any]]] = {}
        folders: dict[str, DriveFolder] = {}
        complete = True
        while level:
            items, whole = reader.children(level)
            complete = complete and whole
            below: dict[str, str] = {}
            for key in level.values():
                files.setdefault(key, [])
            for item in items:
                parent = next((p for p in item.get("parents") or [] if p in level), None)
                if parent is None:
                    continue
                if item.get("mimeType") != FOLDER_MIME:
                    files[level[parent]].append(item)
                    continue
                key = self._folder_key(item, level[parent])
                if key and item["id"] not in folders:
                    below[item["id"]] = key
                    folders[item["id"]] = DriveFolder(
                        folder_id=item["id"], key=key, name=item["name"], parent_id=parent, ours=0)
            level = below
        self._remember_folders(folders, complete)
        self._compare(files, complete, everything=True)
        self.put("page_token", token)
        self.put("last_full", str(self.clock()))
        self._looked()
        self._force_full = self._force_poll = False

    def _looked(self) -> None:
        self.put("last_poll", str(self.clock()))
        self.put("last_checked_at", iso_now())

    def _folder_key(self, item: dict[str, Any], parent: str) -> str | None:
        """What a folder found in Drive is. The app's own are known by id, whatever they are
        called now; one a person made is known by its name inside a folder that is known."""
        with Session(self.engine) as db:
            row = db.get(DriveFolder, item["id"])
            if row and row.ours:
                return row.key
        name = names.safe_name(item["name"])
        if parent == "inbox" or parent.startswith("inbox/"):
            return f"inbox/{name}"
        if parent.startswith("song:"):
            depth = parent.count("/")
            if depth == 1:  # directly in the song: only the six we know
                name = next((s for s in names.STANDARD if s.casefold() == name.casefold()), "")
            elif parent.endswith("/Audio") and name.casefold() == "stems":
                name = "Stems"
            return f"{parent}/{name}" if name and depth < 7 else None
        return None

    def _remember_folders(self, found: dict[str, DriveFolder], complete: bool) -> None:
        with Session(self.engine) as db:
            for row in db.exec(select(DriveFolder)):
                new = found.pop(row.folder_id, None)
                if new:
                    row.name, row.parent_id = new.name, new.parent_id
                    row.key = row.key if row.ours else new.key
                elif not row.ours and complete:
                    db.delete(row)
            for row in found.values():
                db.add(row)
            db.commit()

    def _poll(self, reader: DriveClient, root: str, token: str) -> None:
        try:
            changes, after = reader.changes(token)
        except DriveError as exc:
            if exc.code not in ("bad", "missing"):
                raise
            self._full(reader, root)  # the bookmark is too old: look at everything instead
            return
        with Session(self.engine) as db:
            folders = {f.folder_id: (f.key, f.name, f.parent_id)
                       for f in db.exec(select(DriveFolder))}
            keys: set[str] = set()
            for change in changes:
                file = change.get("file") or {}
                file_id = change.get("fileId") or file.get("id")
                gone = change.get("removed") or file.get("trashed")
                if file_id in folders:
                    parents = file.get("parents") or [folders[file_id][2]]
                    moved = (file.get("name"), parents[0]) != folders[file_id][1:]
                    if gone or (moved and folders[file_id][0] != "root"):
                        self._force_full = True
                    continue
                link = db.exec(select(DriveFile).where(DriveFile.file_id == file_id)).first()
                if link:
                    keys.add(link.folder)
                seen = db.get(DriveSeen, file_id)
                if seen:
                    keys.add(seen.folder)
                for parent in file.get("parents") or []:
                    if parent in folders:
                        keys.add(folders[parent][0])
                        if file.get("mimeType") == FOLDER_MIME:
                            self._force_full = True
        if self._force_full:
            self._full(reader, root)
            return
        where = {i: key for i, (key, _n, _p) in folders.items() if key in keys}
        if where:
            items, complete = reader.children(where)
            files: dict[str, list[dict[str, Any]]] = {key: [] for key in where.values()}
            for item in items:
                parent = next((p for p in item.get("parents") or [] if p in where), None)
                if parent and item.get("mimeType") != FOLDER_MIME:
                    files[where[parent]].append(item)
            self._compare(files, complete)
        self.put("page_token", after)
        self._force_poll = False
        self._looked()

    def _compare(self, files: dict[str, list[dict[str, Any]]], complete: bool,
                 everything: bool = False) -> None:
        """Compare listings with what is known. Nothing is copied here: a listing can be a
        moment old, so it only says which files deserve a fresh look."""
        present = {item["id"] for items in files.values() for item in items}
        with Session(self.engine) as db:
            for key, items in files.items():
                items.sort(key=lambda i: i.get("modifiedTime") or "", reverse=True)
                for item in items:
                    if names.ignored(item["name"]):
                        continue
                    if key == "inbox" or key.startswith("inbox/"):
                        self._see(db, item, key, "inbox")
                    elif key.startswith("song:"):
                        self._compare_file(db, key, item, present)
                db.flush()
            if complete:
                self._compare_gone(db, files, present, everything)
            db.commit()

    def _compare_file(self, db: Session, key: str, item: dict[str, Any],
                      present: set[str]) -> None:
        file_id, md5 = item["id"], item.get("md5Checksum")
        link = db.exec(select(DriveFile).where(DriveFile.file_id == file_id)).first()
        if link:
            link.folder, link.name = key, item["name"]
            if link.state == "conflict" and link.remote_md5 == md5:
                return
            if link.state == "failed" and link.attempts:
                return  # it has its own timer
            if md5 != link.synced_md5 or link.state in ("missing", "left"):
                link.state = "waiting"
            return
        if md5 is None:  # Google Docs, shortcuts: there are no bytes to copy
            self._see(db, item, key, "google_doc")
            return
        seen = db.get(DriveSeen, file_id)
        if seen and seen.reason == "superseded":
            link = db.exec(select(DriveFile).where(
                DriveFile.ref == seen.ref, DriveFile.path == seen.path)).first()
            if seen.md5 == md5 or (link and link.state == "conflict"
                                   and (link.remote_id, link.remote_md5) == (file_id, md5)):
                return
            if link:  # somebody went on working in the file the site had moved on from
                link.remote_id, link.state = file_id, "waiting"
                return
        if key.count("/") == 1:
            self._see(db, item, key, "unplaced")
            return
        twin = db.exec(select(DriveFile).where(
            DriveFile.folder == key,
            func.lower(DriveFile.name) == item["name"].lower())).first()
        ref, folder = _split(key)
        path = names.local_path(folder, item["name"], bases=self._bases(ref))
        if path is None:
            self._see(db, item, key, "unplaced")
            return
        if twin is None:
            twin = db.exec(select(DriveFile).where(
                DriveFile.ref == ref, DriveFile.path == path)).first()
        if twin is None:
            db.add(DriveFile(ref=ref, path=path, folder=key, name=item["name"], file_id=file_id,
                             ours=0, size=int(item.get("size") or 0), updated_at=iso_now()))
        elif twin.file_id in present or (twin.remote_id and twin.remote_id != file_id
                                         and twin.remote_id in present):
            self._see(db, item, key, "duplicate")
            return
        elif twin.state != "conflict" or twin.remote_id != file_id:
            twin.remote_id, twin.state = file_id, "waiting"
        if seen:
            db.delete(seen)

    def _compare_gone(self, db: Session, files: dict[str, Any], present: set[str],
                      everything: bool) -> None:
        for link in db.exec(select(DriveFile).where(col(DriveFile.file_id).is_not(None))):
            if (everything or link.folder in files) and link.file_id not in present \
                    and not link.creating and link.state in ("synced", "conflict", "removed"):
                link.state = "waiting"
        for seen in db.exec(select(DriveSeen)):
            if (everything or seen.folder in files) and seen.file_id not in present:
                db.delete(seen)

    def _see(self, db: Session, item: dict[str, Any], key: str, reason: str) -> None:
        row = db.get(DriveSeen, item["id"])
        if row is None:
            row = DriveSeen(file_id=item["id"], folder=key, name=item["name"], reason=reason)
        elif row.reason == "inbox" and row.md5 != item.get("md5Checksum"):
            row.state, row.code, row.ref, row.path = "new", None, None, None
        if reason == "inbox" and item.get("md5Checksum") is None:
            row.state, row.code = "failed", "google_doc"
        row.folder, row.name, row.reason = key, item["name"], reason
        row.md5, row.size = item.get("md5Checksum"), int(item.get("size") or 0)
        row.author, row.modified_at = _author(item), item.get("modifiedTime")
        db.add(row)

    def _bases(self, ref: str) -> tuple[str, ...]:
        try:
            song = self.store.song(*ref.split("/"))
        except Exception:  # noqa: BLE001
            return ()
        return (song.backing_track, f"{song.slug}.wav", "base.wav")

    # one file ---------------------------------------------------------------
    def _settle_all(self) -> None:
        now = self.clock()
        with Session(self.engine) as db:
            ids = list(db.exec(select(DriveFile.id).where(or_(
                (col(DriveFile.state).in_(("waiting", "failed"))) & (DriveFile.next_try <= now),
                col(DriveFile.action).is_not(None),
            )).order_by(col(DriveFile.ours), col(DriveFile.size))))  # people's files, small first
        for link_id in ids:
            if self._stop.is_set() or (self.writer() is None and self.reader() is None):
                return
            if self.clock() - now > POLL_S:  # hours of uploads must not hide what people do
                self._wake.set()
                return
            # No autoflush: a half-written row must never hold the database while Google answers.
            with Session(self.engine, expire_on_commit=False, autoflush=False) as db:
                link = db.get(DriveFile, link_id)
                if link is None:
                    continue
                action, link.action = link.action, None
                db.commit()
                try:
                    self._settle(db, link, action)
                except DriveError as exc:
                    db.rollback()
                    link.action = action if exc.code in GLOBAL_CODES else None
                    if exc.code in GLOBAL_CODES:
                        db.commit()
                        self._trouble(exc)
                    else:
                        self._fail(db, link, exc.code)
                except (Conflict, FileNotFoundError):
                    db.rollback()  # changed on the site while we copied: look again next time
                    link.state = "waiting"
                    db.commit()
                except (StoreError, OSError) as exc:
                    db.rollback()
                    self._fail(db, link, "refused" if isinstance(exc, StoreError) else "disk")
                except Exception as exc:  # noqa: BLE001 -- one odd file must not stop the rest
                    db.rollback()
                    _log_bug("one file", exc)
                    self._fail(db, link, "error")

    def _fail(self, db: Session, link: DriveFile, code: str) -> None:
        link.attempts += 1
        link.next_try = self.clock() + min(FULL_S, 30 * 2**min(link.attempts, 8))
        lasting = code in ("refused", "too_big", "disk")
        link.state = "failed" if link.attempts >= 3 or lasting else "waiting"
        link.code, link.updated_at = code, iso_now()
        db.add(link)
        db.commit()

    def _set(self, db: Session, link: DriveFile, state: str, code: str | None = None) -> None:
        link.state, link.code, link.attempts, link.next_try = state, code, 0, 0
        link.updated_at = iso_now()
        db.add(link)
        db.commit()

    def _remote(self, link: DriveFile, file_id: str) -> tuple[bool, dict[str, Any] | None]:
        """``(asked, file)``: a fresh look at one file, None when it is gone or in the bin.

        The app's own files are asked about with the app's token, which sees its own writes
        at once; anything else only the reader can see.
        """
        ours = link.ours and file_id == link.file_id
        client = (self.writer() if ours else None) or self.reader()
        if client is None:
            return False, None
        found = client.get(file_id)
        if found is None or found.get("trashed"):
            return True, None
        if client.side == WRITER and not self._in_reach(found):
            return True, None
        return True, found

    def _in_reach(self, found: dict[str, Any]) -> bool:
        """Is a file the app can see still in the band's folder?

        Somebody who does not own a file cannot bin it: when a band member deletes one of the
        app's files, Drive only takes it out of the folder, and to its owner it looks alive.
        """
        parent = (found.get("parents") or [""])[0]
        with Session(self.engine) as db:
            if db.get(DriveFolder, parent):
                return True
        reader = self.reader()
        if reader is None:
            return True  # nobody to ask: assume nothing happened
        seen = reader.get(found["id"])
        return seen is not None and not seen.get("trashed")

    def _bring_back(self, link: DriveFile) -> None:
        """Before a put-back makes a new file: the old one may only have left the folder."""
        writer = self.writer()
        if writer is None or not link.ours or not link.file_id:
            return
        found = writer.get(link.file_id)
        if found and not found.get("trashed") and not self._in_reach(found):
            writer.move(link.file_id, self._folder(writer, link.folder, check=True),
                        found.get("parents") or [])

    def _settle(self, db: Session, link: DriveFile, action: str | None) -> None:
        able = self.writer() if action in ("put_back", "keep_site", "keep_both") else (
            self.reader() or (self.writer() if link.ours else None))
        if action and action != "leave" and able is None:
            link.action = action  # nobody to do it right now; it stays asked for
            db.commit()
            return
        sha = self.store.version(link.ref, link.path)
        remote = None
        if action == "put_back":
            self._bring_back(link)
        if link.file_id:
            asked, remote = self._remote(link, link.file_id)
            if not asked:
                link.action = action
                db.commit()
                return
        if link.creating and remote is not None:  # the answer to our upload never arrived
            link.creating, link.synced_md5 = 0, remote.get("md5Checksum")
            db.commit()

        if link.remote_id and link.remote_id != link.file_id:
            asked, other = self._remote(link, link.remote_id)
            if not asked:
                link.action = action
                db.commit()
                return
            if other is None:
                link.remote_id = None
            elif remote is not None and not self._was_superseded(db, link.remote_id):
                link.remote_id = None  # ours is still there; the other one is a duplicate
            else:
                self._other_file(db, link, other, sha, action)
                return

        if remote is None:
            if sha is None:
                db.delete(link)  # gone on both sides
                db.commit()
            elif action == "leave":
                self._set(db, link, "left")
            elif action == "put_back" or link.creating or link.file_id is None:
                if link.state == "left" and action is None:
                    return
                if action == "put_back":
                    link.file_id, link.ours, link.creating = None, 1, 0
                    link.sending_md5 = None
                self._create(db, link, sha)
            else:
                self._set(db, link, "missing")
            return

        md5 = remote.get("md5Checksum")
        if link.sending_md5 and md5 == link.sending_md5:
            link.synced_md5, link.sending_md5 = md5, None  # sent, answer lost
        there, here = md5 != link.synced_md5, sha != link.synced_sha
        if not there and not here:
            self._synced(db, link, sha, md5)
        elif sha is None:
            if there:
                self._fetch(db, link, remote, None)
            else:
                self._set(db, link, "removed")
        elif there and not here:
            self._fetch(db, link, remote, sha)
        elif here and not there and not _hands_off(link):
            self._send(db, link, sha)
        else:
            self._both(db, link, remote, sha, action)

    def _other_file(self, db: Session, link: DriveFile, other: dict[str, Any], sha: str | None,
                    action: str | None) -> None:
        """Another Drive file has taken this one's place: deleted and saved again by a person."""
        if sha is None or (sha == link.synced_sha
                           and not self._was_superseded(db, other["id"])):
            self._fetch(db, link, other, sha)
        else:
            self._both(db, link, other, sha, action)

    def _both(self, db: Session, link: DriveFile, remote: dict[str, Any], sha: str,
              action: str | None) -> None:
        """Changed here and there since they last agreed."""
        md5 = remote.get("md5Checksum")
        if md5 == self._digest(link)[1]:  # the same change twice
            self._adopt(link, remote)
            self._synced(db, link, sha, md5)
            return
        same_question = link.remote_md5 == md5 and link.conflict_sha == sha
        rpp = _hands_off(link)
        if names.is_reaper_project(link.path) and not rpp and remote["id"] == link.file_id:
            # Saved in Reaper while the site was updating it. What the site puts in it can be made
            # again and a person's work cannot, so theirs comes down, the site writes its side
            # into that (`reaper_jobs.on_change`), and the result goes up.
            self._fetch(db, link, remote, sha)
        elif action == "keep_drive" and same_question:
            self._fetch(db, link, remote, sha)
        elif action in ("keep_site", "keep_both") and same_question and not rpp:
            if action == "keep_both":
                self._fetch_beside(link, remote)
            if remote["id"] != link.file_id or not link.ours:
                self._supersede(db, link, remote)
                asked, mine = (self._remote(link, link.file_id) if link.file_id and link.ours
                               else (True, None))
                if mine is None:
                    link.file_id, link.ours, link.creating = None, 1, 0
                    link.name = self._free_name(
                        db, link.folder, names.beside(remote["name"], "site"), link.path)
            if link.file_id:
                self._send(db, link, sha)
            else:
                self._create(db, link, sha)
        else:
            link.remote_id, link.remote_md5 = remote["id"], md5
            link.conflict_sha, link.remote_author = sha, _author(remote)
            self._set(db, link, "conflict", "reaper" if rpp else None)

    def _synced(self, db: Session, link: DriveFile, sha: str | None, md5: str | None) -> None:
        link.synced_sha, link.synced_md5, link.sending_md5 = sha, md5, None
        link.remote_id = link.remote_md5 = link.conflict_sha = link.remote_author = None
        link.creating = 0
        with contextlib.suppress(OSError, StoreError):
            stat = self.store.path(link.ref, link.path).stat()
            link.size, link.mtime_ns = stat.st_size, stat.st_mtime_ns
        self._set(db, link, "synced")

    @staticmethod
    def _adopt(link: DriveFile, remote: dict[str, Any]) -> None:
        if link.file_id != remote["id"]:
            link.file_id, link.ours, link.creating = remote["id"], 0, 0
        link.name = remote.get("name") or link.name

    @staticmethod
    def _was_superseded(db: Session, file_id: str) -> bool:
        row = db.get(DriveSeen, file_id)
        return row is not None and row.reason == "superseded"

    @staticmethod
    def _supersede(db: Session, link: DriveFile, remote: dict[str, Any]) -> None:
        """Leave a person's file as it is, and do not take it for news again."""
        db.merge(DriveSeen(
            file_id=remote["id"], folder=link.folder, name=remote["name"], reason="superseded",
            md5=remote.get("md5Checksum"), size=int(remote.get("size") or 0),
            author=_author(remote), modified_at=remote.get("modifiedTime"),
            ref=link.ref, path=link.path))
        db.commit()

    def _digest(self, link: DriveFile) -> tuple[str, str, int]:
        """sha256, md5 and size of the file as it is on disk right now."""
        return _digest(self.store.path(link.ref, link.path))

    # Drive -> site
    def _fetch(self, db: Session, link: DriveFile, remote: dict[str, Any],
               base: str | None) -> None:
        if not int(remote.get("size") or 0):
            raise DriveError("empty", READER)  # somebody is still saving it
        part = self._download(remote, link.path, link.ours and remote["id"] == link.file_id)
        if part is None:
            return
        try:
            version = self.store.write(link.ref, link.path, part, author=_author(remote),
                                       base_version=base, source="drive", move=True)
        finally:
            part.unlink(missing_ok=True)
        left = db.get(DriveSeen, remote["id"])
        if left:
            db.delete(left)
        if link.file_id and link.file_id != remote["id"]:
            # The file it was paired with may still be there: it is not a new song file.
            db.merge(DriveSeen(file_id=link.file_id, folder=link.folder, name=link.name,
                               reason="superseded", md5=link.synced_md5, ref=link.ref,
                               path=link.path))
        self._adopt(link, remote)
        self._synced(db, link, version.sha256, remote.get("md5Checksum"))

    def _fetch_beside(self, link: DriveFile, remote: dict[str, Any]) -> None:
        """Drive's version as a file of its own, next to the site's.

        What comes after this may fail and is then tried again from the start, for hours when
        the Google account is full: a copy an earlier try made is the copy."""
        folder, _, name = link.path.rpartition("/")
        n = 1
        while True:
            path = f"{folder}/{names.beside(name, 'Drive' if n == 1 else f'Drive {n}')}"
            there = self.store.path(link.ref, path)
            if not there.is_file():
                break
            if there.stat().st_size == int(remote.get("size") or 0) \
                    and _digest(there)[1] == remote.get("md5Checksum"):
                return
            n += 1
        part = self._download(remote, path, link.ours and remote["id"] == link.file_id)
        if part is None:
            raise DriveError("network", READER)
        try:
            self.store.write(link.ref, path, part, author=_author(remote), base_version=None,
                             source="drive", note="Kept both versions", move=True)
        finally:
            part.unlink(missing_ok=True)
        self._dirty.append((link.ref, path))

    def _download(self, remote: dict[str, Any], path: str, ours: bool) -> Path | None:
        """The content of a Drive file that is to become *path* of a song."""
        client = self.reader() or (self.writer() if ours else None)
        if client is None:
            return None
        if size_problem(path, int(remote.get("size") or 0)):
            raise DriveError("too_big", client.side)
        folder = Path(self.settings.data_dir) / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        if not self.room.enough(int(remote.get("size") or 0), KEEP_FREE):
            raise DriveError("disk", client.side)
        part = folder / f"drive-{uuid4().hex}.part"
        try:
            if client.download(remote["id"], part) != remote.get("md5Checksum"):
                raise DriveError("changed", client.side)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return part

    # site -> Drive
    def _send(self, db: Session, link: DriveFile, sha: str) -> None:
        if not link.ours:  # a person's file is never written to: ours goes up beside it
            asked, theirs = self._remote(link, link.file_id or "")
            if not asked:
                return
            if theirs:
                self._supersede(db, link, theirs)
            link.name = self._free_name(db, link.folder, names.beside(link.name, "site"),
                                        link.path)
            link.file_id, link.ours = None, 1
            self._create(db, link, sha)
            return
        writer = self.writer()
        if writer is not None:
            self._upload(db, link, sha, writer, None)

    def _create(self, db: Session, link: DriveFile, sha: str) -> None:
        if _hands_off(link):
            self._set(db, link, "missing", "reaper")
            return
        writer = self.writer()
        if writer is None:
            return
        if not link.creating:
            theirs = self._same_name(db, link)
            if theirs:
                link.remote_id = theirs["id"]
                self._other_file(db, link, theirs, sha, None)
                return
        parent = self._folder(writer, link.folder, check=True)
        if not link.file_id:
            link.file_id, link.ours = writer.new_id(), 1
        link.creating = 1
        db.add(link)
        db.commit()
        self._upload(db, link, sha, writer, {"name": link.name, "parents": [parent]})

    def _same_name(self, db: Session, link: DriveFile) -> dict[str, Any] | None:
        """A person may already have put a file of this name there; Drive would allow two."""
        reader = self.reader()
        folders = list(db.exec(select(DriveFolder.folder_id).where(
            DriveFolder.key == link.folder, DriveFolder.made == 1)))
        if reader is None or not folders:
            return None
        try:
            items, _whole = reader.children(folders)
        except DriveError as exc:
            self._trouble(exc)
            return None
        for item in items:
            if item["name"].casefold() == link.name.casefold() and item.get("md5Checksum") \
                    and not self._was_superseded(db, item["id"]) \
                    and db.exec(select(DriveFile.id).where(
                        DriveFile.file_id == item["id"])).first() is None:
                return item
        return None

    def _upload(self, db: Session, link: DriveFile, sha: str, writer: DriveClient,
                create: dict[str, Any] | None) -> None:
        assert link.file_id
        actual, md5, size = self._digest(link)
        if actual != sha:
            raise DriveError("changed", WRITER)
        link.sending_md5, link.size = md5, size
        db.add(link)
        db.commit()
        saved = self.secrets.upload_session(link.id) or {}
        session = saved.get("uri") if (saved.get("sha"), saved.get("file_id")) == (
            sha, link.file_id) else None

        def keep(uri: str | None) -> None:
            self.secrets.set_upload_session(
                link.id, {"uri": uri, "sha": sha, "file_id": link.file_id} if uri else None)

        try:
            done = writer.upload(self.store.path(link.ref, link.path), link.file_id,
                                 create=create, session=session, save_session=keep)
        except DriveError as exc:
            if exc.code == "exists":  # an earlier try did arrive: look at it next time
                raise DriveError("changed", WRITER) from None
            raise
        if done.get("md5Checksum") != md5:
            raise DriveError("changed", WRITER)
        self._synced(db, link, sha, md5)
        if self.store.version(link.ref, link.path) != sha:
            self._set(db, link, "waiting")

    # Inbox ------------------------------------------------------------------
    def _copy_from_inbox(self) -> None:
        with Session(self.engine, expire_on_commit=False) as db:
            rows = list(db.exec(select(DriveSeen).where(
                DriveSeen.reason == "inbox", DriveSeen.state == "copying")))
            for row in rows:
                reader = self.reader()
                if reader is None:
                    return
                part = None
                try:
                    found = reader.get(row.file_id)
                    if found is None or found.get("trashed"):
                        raise DriveError("missing", READER)
                    assert row.ref and row.path
                    part = self._download(found, row.path, False)
                    if part is None:
                        return
                    self.store.write(row.ref, row.path, part, author=row.asked_by or "",
                                     base_version=row.base_version, source="drive",
                                     note=f"From the Inbox: {row.name}", move=True)
                    row.md5 = found.get("md5Checksum")
                    row.state, row.code = "done", None
                    self._dirty.append((row.ref, row.path))
                except DriveError as exc:
                    if exc.code in GLOBAL_CODES:
                        self._trouble(exc)
                        return
                    row.state, row.code = "failed", exc.code
                except StoreError as exc:
                    row.state = "failed"
                    row.code = "conflict" if isinstance(exc, Conflict) else "refused"
                except OSError:
                    row.state, row.code = "failed", "disk"
                finally:
                    if part:
                        part.unlink(missing_ok=True)
                db.add(row)
                db.commit()
        self._take_dirty()

    def assign(self, file_id: str, ref: str, folder: str, *, who: str,
               replace: bool = False) -> None:
        """Ask for an Inbox file to be copied into a song. Raises StoreError or KeyError."""
        with Session(self.engine) as db:
            row = db.get(DriveSeen, file_id)
            if row is None or row.reason != "inbox":
                raise NotFound("This file is not in the Inbox any more.")
            if row.md5 is None:
                raise StoreError(FILE_MESSAGES["google_doc"])
            name = names.safe_name(row.name)
            if folder == "lyrics":
                ext = name.rpartition(".")[2].lower()
                path = f"lyrics.{ext}"
            else:
                path = f"{folder}/{name}"
            self.store.path(ref, path)  # raises for a song or a name that cannot be
            current = self.store.version(ref, path)
            if current is not None and not replace:
                raise Conflict(current, None)
            row.ref, row.path, row.base_version = ref, path, current
            row.state, row.code, row.asked_by = "copying", None, who
            db.commit()
        self.wake()

    # what people see --------------------------------------------------------
    def actions(self, link: DriveFile) -> list[dict[str, str]]:
        if link.state == "conflict":
            keep = {"action": "keep_drive", "label": "Use the one from Drive"}
            if names.is_reaper_project(link.path):
                return [keep]
            out = [{"action": "keep_site", "label": "Use the one from the site"}, keep]
            if "/" in link.path:
                out.append({"action": "keep_both", "label": "Keep both"})
            return out
        if link.state == "missing":
            leave = {"action": "leave", "label": "Leave it out of Drive"}
            if _hands_off(link):
                return [leave]
            return [{"action": "put_back", "label": "Put it back"}, leave]
        if link.state == "failed":
            return [{"action": "retry", "label": "Try again"}]
        return []

    def ask(self, link_id: str, action: str) -> None:
        with Session(self.engine) as db:
            link = db.get(DriveFile, link_id)
            if link is None:
                raise NotFound("This file is not on the list any more.")
            if action not in {a["action"] for a in self.actions(link)}:
                raise StoreError("This was settled already. Reload the page.")
            if action == "retry":
                link.state, link.next_try, link.attempts = "waiting", 0, 0
            else:
                link.action = action
            db.commit()
        self.wake()

    def _message(self, link: DriveFile) -> str:
        if link.state == "conflict":
            if link.code == "reaper":
                return ("The Reaper project on the site differs from the one in Drive. "
                        "The site never changes a Reaper project in Drive.")
            who = f" by {link.remote_author}" if link.remote_author else ""
            text = f"This was changed on the site and in Drive{who}. Which one do you want?"
            with contextlib.suppress(OSError, StoreError):
                if link.path.startswith(BIG_KEPT_IN):
                    return text
                if self.store.path(link.ref, link.path).stat().st_size > BLOB_LIMIT:
                    text += (" The file is too big for the site to keep an old copy, so choosing"
                             " the one from Drive replaces the one on the site for good.")
            return text
        if link.state == "missing":
            return "This is no longer in the folder in Drive. The site still has it."
        return FILE_MESSAGES.get(link.code or "",
                                 "This could not be copied. The site keeps trying.")

    def status(self, *, admin: bool) -> dict[str, Any]:
        """Everything the panel shows. Reads the database only: no call to Google."""
        connected = self._client(WRITER) is not None
        has_key = self._client(READER) is not None
        shared = self.get("shared") == "1"
        root = self.root_id
        with Session(self.engine) as db:
            tally = dict(db.exec(
                select(DriveFile.state, func.count()).group_by(DriveFile.state)).all())
            rows = db.exec(select(DriveFile).where(
                col(DriveFile.state).in_(("conflict", "missing", "failed"))
            ).order_by(DriveFile.ref, DriveFile.path).limit(200)).all()
            attention = [{
                "id": x.id, "kind": x.state, "ref": x.ref, "path": x.path, "name": x.name,
                "message": self._message(x), "actions": self.actions(x),
            } for x in rows if x.action is None]
            skipped = [{"name": s.name, "where": _where(s.folder),
                        "message": SKIP_MESSAGES[s.reason]}
                       for s in db.exec(select(DriveSeen).where(
                           col(DriveSeen.reason).in_(tuple(SKIP_MESSAGES))
                       ).order_by(DriveSeen.name).limit(200))]
            inbox = db.exec(select(func.count()).where(
                DriveSeen.reason == "inbox", DriveSeen.state != "done")).one()
        counts = {k: tally.get(k, 0)
                  for k in ("synced", "waiting", "failed", "conflict", "missing")}
        problems = []
        for side, code in sorted(self.problems.items(), reverse=True):
            entry = {"code": code, "message": self.explain(DriveError(code, side))}
            if entry not in problems:
                problems.append(entry)
        steps = [
            {"key": "connect", "title": "Connect Google Drive", "done": connected,
             "help": "The site may only touch files it made itself."},
            {"key": "key", "title": "Add the reader's key", "done": has_key,
             "help": "The JSON key of the service account. With it the site can see what "
                     "people put in the folder."},
            {"key": "share", "title": "Let the reader see the folder", "done": has_key and shared,
             "help": "Press the button, or share the folder with the reader as Viewer in Drive."},
        ]
        if not self.configured:
            state, headline = "off", "Google Drive is not set up on this site."
            detail = "Everything else works without it."
        elif not connected and not has_key:
            state, headline = "off", "Google Drive is not connected."
            detail = "Everything else works without it."
        elif problems and not all(p["code"] == "not_shared" for p in problems):
            state, headline = "problem", "Google Drive needs a look."
            detail = "The site itself works as usual. Files wait here until Drive is back."
        elif not all(s["done"] for s in steps):
            state, headline = "setup", "Google Drive is partly set up."
            detail = "Next: " + next(s["title"] for s in steps if not s["done"]) + "."
        elif counts["waiting"]:
            state, n = "working", counts["waiting"]
            headline = f"{n} {'file is' if n == 1 else 'files are'} on the way."
            detail = "This goes on by itself."
        else:
            state, headline = "ok", "Drive and the site hold the same files."
            detail = ""
        if attention and state in ("ok", "working"):
            n = len(attention)
            detail = f"{n} {'file needs' if n == 1 else 'files need'} a decision."
        free = self.get("free_bytes")
        return {
            "state": state, "headline": headline, "detail": detail, "is_admin": admin,
            "folder_url": f"https://drive.google.com/drive/folders/{root}" if root else None,
            "last_checked_at": self.get("last_checked_at") or None,
            "counts": counts, "steps": steps, "problems": problems, "attention": attention,
            "skipped": skipped, "inbox_count": inbox,
            "account": (self.get("account") or "a Google account") if admin and connected
            else None,
            "reader_email": self.reader_email() if admin else None,
            "free_bytes": int(free) if admin and connected and free else None,
        }

    def inbox(self) -> list[dict[str, Any]]:
        with Session(self.engine) as db:
            rows = db.exec(select(DriveSeen).where(DriveSeen.reason == "inbox").order_by(
                col(DriveSeen.modified_at).desc()).limit(200)).all()
            return [{
                "id": r.file_id, "name": r.name, "size": r.size, "modified_at": r.modified_at,
                "author": r.author, "state": r.state, "ref": r.ref, "message": _inbox_message(r),
            } for r in rows]

    def remember_account(self, about: dict[str, Any]) -> None:
        self.put("account", str((about.get("user") or {}).get("emailAddress") or ""))
        quota = about.get("storageQuota") or {}
        try:
            self.put("free_bytes", str(max(0, int(quota["limit"]) - int(quota["usage"]))))
        except (KeyError, ValueError, TypeError):
            self.put("free_bytes", "")

    def probe_state(self) -> dict[str, Any]:
        try:
            return json.loads(self.get("probe") or "{}")
        except ValueError:
            return {}


def _digest(path: Path) -> tuple[str, str, int]:
    sha, md5, size = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
    with open(path, "rb") as source:
        while block := source.read(1024 * 1024):
            sha.update(block)
            md5.update(block)
            size += len(block)
    return sha.hexdigest(), md5.hexdigest(), size


def _log_bug(what: str, exc: Exception) -> None:
    """Only where it happened: a message may quote an address that is a secret."""
    where = "".join(traceback.format_tb(exc.__traceback__)[-4:])
    log.error("drive sync: %s failed: %s\n%s", what, type(exc).__name__, where)


def _split(key: str) -> tuple[str, str]:
    """``song:a/b/Audio/Stems`` -> ``("a/b", "Audio/Stems")``."""
    parts = key.partition(":")[2].split("/")
    return "/".join(parts[:2]), "/".join(parts[2:])


def _author(item: dict[str, Any]) -> str:
    """A name, as everywhere else. An address would be shown to everybody and kept in backups."""
    who = item.get("lastModifyingUser") or {}
    address = str(who.get("emailAddress") or "").partition("@")[0]
    return str(who.get("displayName") or address or "Google Drive")


def _where(key: str) -> str:
    if key.startswith("song:"):
        ref, folder = _split(key)
        return f"{ref}/{folder}" if folder else ref
    return key


def _inbox_message(row: DriveSeen) -> str:
    if row.state == "copying":
        return "On its way into the song."
    if row.state == "done":
        return "Copied into the song. You can delete it from the Inbox in Drive."
    if row.state == "failed":
        return FILE_MESSAGES.get(row.code or "", "This could not be copied. Try again.")
    return ""


FILE_MESSAGES = {
    "google_doc": "Google documents and shortcuts cannot be copied. Download it as a file first.",
    "empty": "The file in Drive is empty. The site waits until it has something in it.",
    "changed": "The file changed while it was being copied. The site tries again by itself.",
    "refused": "The site cannot keep a file with this name or content.",
    "too_big": "This file is too big for what it is. Only audio and video may be that big.",
    "disk": "There is not enough room on the site for this file.",
    "forbidden": "Google Drive did not allow this. Check that the file is still in the folder.",
    "missing": "This file is no longer in Drive.",
    "conflict": "The song got another file of this name in the meantime. Try again.",
}
SKIP_MESSAGES = {
    "google_doc": "Google documents and shortcuts are not copied to the site.",
    "duplicate": "There are two files with this name in the same folder. The site uses the other "
                 "one. Rename or delete the one you do not want.",
    "unplaced": "The site does not know what this is for. Put it in Audio, MIDI, Video, Practice "
                "or Reaper; lyrics have to be called lyrics.srt.",
}
PROBLEMS = {
    (WRITER, "auth"): "Google no longer accepts the site's permission. The admin has to connect "
                      "Drive again.",
    (READER, "auth"): "Google does not accept the reader's key. The admin has to add a new one.",
    (READER, "bad_key"): "The reader's key file cannot be used. The admin has to add a new one.",
    (READER, "not_shared"): "The reader cannot see the folder yet. Share Rambass Live with it as "
                            "Viewer.",
    ("", "quota"): "The Google account is full. Make room in it and the files go up by themselves.",
    ("", "rate"): "Google asked the site to slow down. It goes on by itself in a while.",
    ("", "network"): "The site cannot reach Google right now. It keeps trying.",
    ("", "server"): "Google Drive has a problem right now. The site keeps trying.",
    ("", "api_off"): "The Google Drive API is switched off in the Google project. The admin has to "
                     "enable it.",
    ("", "folder_gone"): "The Rambass Live folder was deleted. Take it out of the bin in Drive. If "
                         "it is gone from the bin too, the admin connects Drive again and the "
                         "site makes a new one.",
}
