"""Small m4a copies of a song's audio, so a phone on the road can listen.

A preview is named by the sha256 of what it was made from, so it can never be of an older
version. One background thread makes them, one at a time: the server is small and shared.
Asking twice for the same file starts one job; somebody waiting goes before a guess.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from ..audio import AudioError, ffmpeg_path
from ..songfiles import AUDIO, PROJECT_REF, suffix
from .db.models import FileVersion
from .room import Room
from .store import Store, StoreError

log = logging.getLogger("live.previews")

#: Already small, and every browser plays them: sent as they are.
DIRECT = frozenset({".mp3", ".m4a"})
#: Folders worth preparing before anybody asks. The rest is made on demand.
WARM = ("render/", "source/")
TIMEOUT_S = 900
RETRY_AFTER_S = 60
KEEP_BYTES = 4 * 1024**3
#: No song lasts an hour, and an hour at 160 kbit/s is 72 MB.
MAX_SECONDS = 3600
MAX_BYTES = 100 * 1024**2
KEEP_FREE = 1024**3
#: The kinds of `songfiles.AUDIO`, as ffmpeg calls them. It goes by what is in a file, not by its
#: name, and would play a list of other files that is called .wav.
FORMATS = "wav,w64,aiff,flac,mp3,mov,ogg"

Encoder = Callable[[Path, Path], None]


def encode_m4a(source: Path, target: Path) -> None:
    command = [ffmpeg_path(), "-v", "error", "-nostdin", "-y", "-threads", "1",
               "-protocol_whitelist", "file", "-format_whitelist", FORMATS, "-i", str(source),
               "-t", str(MAX_SECONDS), "-fs", str(MAX_BYTES), "-map", "0:a:0", "-vn",
               "-ac", "2", "-ar", "44100", "-c:a", "aac", "-b:a", "160k",
               "-movflags", "+faststart", "-f", "mp4", str(target)]
    if os.name == "posix" and shutil.which("nice"):
        command = ["nice", "-n", "10", *command]
    done = subprocess.run(command, capture_output=True, check=False, timeout=TIMEOUT_S)
    if done.returncode != 0:
        tail = done.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
        raise AudioError("ffmpeg could not make the preview: " + " | ".join(tail))


class Previews:
    def __init__(self, folder: Path, store: Store, encode: Encoder = encode_m4a,
                 keep_bytes: int = KEEP_BYTES, room: Room | None = None) -> None:
        self.folder = Path(folder)
        self.store = store
        self.encode = encode
        self.keep_bytes = keep_bytes
        self.room = room
        self._wake = threading.Condition()
        self._queue: OrderedDict[str, tuple[str, str]] = OrderedDict()  # sha -> (ref, path)
        self._running: str | None = None
        self._failed: dict[str, float] = {}
        self._thread: threading.Thread | None = None
        self._stopping = False

    def ready(self, sha: str) -> Path | None:
        path = self.folder / f"{sha}.m4a"
        return path if path.is_file() else None

    def failed(self, sha: str) -> bool:
        """It could not be made, moments ago. After a minute asking again tries again."""
        with self._wake:
            at = self._failed.get(sha)
            return at is not None and time.monotonic() - at < RETRY_AFTER_S

    def request(self, ref: str, path: str, sha: str, *, waiting: bool = True) -> None:
        with self._wake:
            if self._stopping or sha == self._running:
                return
            self._queue.setdefault(sha, (ref, path))
            if waiting:
                self._queue.move_to_end(sha, last=False)
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="previews", daemon=True)
                self._thread.start()
            self._wake.notify_all()

    def on_change(self, row: FileVersion) -> None:
        """Store listener: get the big ones ready before somebody presses play."""
        if (row.removed or row.ref == PROJECT_REF or not row.path.startswith(WARM)
                or suffix(row.path) not in AUDIO - DIRECT or self.ready(row.sha256)):
            return
        self.request(row.ref, row.path, row.sha256, waiting=False)

    def wait_idle(self, timeout: float = 10) -> bool:
        with self._wake:
            return self._wake.wait_for(lambda: not self._queue and self._running is None, timeout)

    def stop(self) -> None:
        with self._wake:
            self._stopping = True
            self._queue.clear()
            self._wake.notify_all()

    def _work(self) -> None:
        while True:
            with self._wake:
                self._wake.wait_for(lambda: self._queue or self._stopping)
                if self._stopping:
                    return
                sha, (ref, path) = self._queue.popitem(last=False)
                self._running = sha
            failed = False
            try:
                self._make(ref, path, sha)
            except (AudioError, StoreError, OSError, subprocess.SubprocessError) as exc:
                log.warning("no preview of %s %s: %s", ref, path, exc)
                failed = True
            except Exception:  # noqa: BLE001 -- one bad file must not end the queue
                log.exception("no preview of %s %s", ref, path)
                failed = True
            with self._wake:
                self._running = None
                if failed:
                    self._failed[sha] = time.monotonic()
                else:
                    self._failed.pop(sha, None)
                self._wake.notify_all()

    def _make(self, ref: str, path: str, sha: str) -> None:
        if self.ready(sha) or self.store.version(ref, path) != sha:
            return  # made already, or replaced while it waited: the new one is asked for by name
        self.folder.mkdir(parents=True, exist_ok=True)
        if self.room and not self.room.fits(MAX_BYTES, KEEP_FREE):
            raise AudioError("the disk is almost full")
        tmp = self.folder / f".{uuid4().hex}.tmp"
        try:
            self.encode(self.store.path(ref, path), tmp)
            if self.store.version(ref, path) == sha:  # not swapped under ffmpeg's feet
                os.replace(tmp, self.folder / f"{sha}.m4a")
        finally:
            tmp.unlink(missing_ok=True)
        self._trim()

    def _trim(self) -> None:
        """Oldest first, down to the cap. A preview is always safe to delete: it is remade."""
        found = sorted(((p.stat().st_mtime, p.stat().st_size, p)
                        for p in self.folder.glob("*.m4a")), reverse=True)
        total = 0
        for index, (_mtime, size, path) in enumerate(found):
            total += size
            if index and total > self.keep_bytes:
                try:
                    path.unlink(missing_ok=True)
                except OSError:  # being played right now (Windows); next time
                    log.info("kept %s for now", path.name)
