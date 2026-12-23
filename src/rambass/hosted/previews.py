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

from ..audio import AudioError, duration_seconds, ffmpeg_path
from ..manifest import MANIFEST_NAME
from ..songfiles import AUDIO, PROJECT_REF, suffix
from .db.models import FileVersion
from .pitch import recorded, song_pitch
from .room import Room
from .store import UNREADABLE, Store, StoreError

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
#: What a second of a copy costs on disk: 160 kbit/s, with room for the container.
COPY_BYTES_PER_S = 21_000
#: When a guess is said to have been made: before anything else, so it is trimmed first.
GUESS_MTIME = 86_400.0

#: Also takes ``shift=`` semitones, when a copy at another pitch is wanted.
Encoder = Callable[..., None]


def pitch_filter(shift: int) -> str:
    """Semitones up or down at the same length, so bars and lyric times still fit."""
    return f"rubberband=pitch={2 ** (shift / 12):.8f}:pitchq=quality:transients=crisp"


def copy_name(sha: str, shift: int = 0) -> str:
    return f"{sha}.shift{shift}" if shift else sha


def encode_m4a(source: Path, target: Path, shift: int = 0) -> None:
    command = [ffmpeg_path(), "-v", "error", "-nostdin", "-y", "-threads", "1",
               "-protocol_whitelist", "file", "-format_whitelist", FORMATS, "-i", str(source),
               *(["-af", pitch_filter(shift)] if shift else []),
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
        # name of the copy -> (ref, path, sha, shift, guess)
        self._queue: OrderedDict[str, tuple[str, str, str, int, bool]] = OrderedDict()
        self._running: str | None = None
        #: The running job was a guess and somebody has since asked for it.
        self._claimed = False
        self._failed: dict[str, float] = {}
        self._thread: threading.Thread | None = None
        self._stopping = False

    def ready(self, sha: str, shift: int = 0) -> Path | None:
        path = self.folder / f"{copy_name(sha, shift)}.m4a"
        return path if path.is_file() else None

    def heard(self, path: Path) -> None:
        """A copy is being sent: it is now the last one `_trim` takes. Trimming is least recently
        heard first, so a guess somebody plays is kept like any copy they asked for."""
        try:
            os.utime(path)
        except OSError:  # trimmed this moment, or locked (Windows): it is still sent
            pass

    def failed(self, sha: str, shift: int = 0) -> bool:
        """It could not be made, moments ago. After a minute asking again tries again."""
        with self._wake:
            at = self._failed.get(copy_name(sha, shift))
            return at is not None and time.monotonic() - at < RETRY_AFTER_S

    def request(self, ref: str, path: str, sha: str, *, waiting: bool = True,
                shift: int = 0, guess: bool = False) -> None:
        """An empty `path` asks for the shifted copies of the whole song `ref`. A `guess` is a copy
        nobody has asked for yet: it is made only into room the cache has, and never makes room."""
        name = copy_name(sha, shift) if path else f"warm:{ref}"
        with self._wake:
            if self._stopping:
                return
            if name == self._running:
                self._claimed = self._claimed or not guess
                return
            queued = self._queue.get(name)
            if queued is None or (queued[4] and not guess):  # asked for: no longer a guess
                self._queue[name] = (ref, path, sha, shift, guess)
            if waiting:
                self._queue.move_to_end(name, last=False)
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="previews", daemon=True)
                self._thread.start()
            self._wake.notify_all()

    def on_change(self, row: FileVersion) -> None:
        """Store listener: get the big ones ready before somebody presses play, and the copies at
        the pitch of the gig of a song that has one, so flicking the switch is instant."""
        if row.removed or row.ref == PROJECT_REF:
            return
        if row.path == MANIFEST_NAME or recorded(row.path):
            self._warm_later(row.ref)
        if (not row.path.startswith(WARM) or suffix(row.path) not in AUDIO - DIRECT
                or self.ready(row.sha256)):
            return
        self.request(row.ref, row.path, row.sha256, waiting=False)

    def warm(self) -> None:
        """At start-up: the copies at the pitch of the gig of every song that has a shift."""
        for ref in self.store.refs():
            self._warm_later(ref)

    def _warm_later(self, ref: str) -> None:
        """In the worker, not the writer: listing a song can mean hashing its audio."""
        self.request(ref, "", "", waiting=False)

    def _warm_song(self, ref: str) -> None:
        """Ask for the shifted copy of everything the switch moves, as guesses: `_make` fits each
        into the room the cache has when its turn comes, because a guess must never push out a
        copy somebody is listening to. Measuring the room here would not do: every song's
        `warm:` job runs before any copy is made, so it is the same number for all of them."""
        try:
            shift = song_pitch(self.store.song(*ref.split("/"))).get("shift", 0)
        except (*UNREADABLE, StoreError, OSError):
            return  # a song.yaml that does not load says so on its own page
        if not shift:
            return
        for path in self.store.files(ref):
            if not recorded(path):
                continue
            sha = self.store.version(ref, path)
            if sha is None or self.ready(sha, shift):
                continue
            self.request(ref, path, sha, waiting=False, shift=shift, guess=True)

    def _used(self) -> int:
        if not self.folder.is_dir():
            return 0
        total = 0
        for path in self.folder.glob("*.m4a"):
            try:
                total += path.stat().st_size
            except OSError:  # trimmed between the listing and the look
                pass
        return total

    def _estimate(self, ref: str, path: str, sha: str) -> int:
        """What the copy will take: the same length at the same rate as the plain copy, if there
        is one, or as long as the file lasts. Nothing known is 0 -- the copy is measured after."""
        try:
            plain = self.ready(sha)
            if plain is not None:
                return plain.stat().st_size
            return int(duration_seconds(self.store.path(ref, path)) * COPY_BYTES_PER_S)
        except (AudioError, OSError, subprocess.SubprocessError):  # incl. trimmed since ready()
            return 0

    def _still_a_guess(self) -> bool:
        """Has nobody asked for the running copy yet?"""
        with self._wake:
            return not self._claimed

    def _give_up(self, why: str) -> bool:
        """The running guess will not be made, nor any guess still waiting: the cache or the disk
        is full. Unless somebody has asked for it meanwhile -- then False, and it is made like any
        request. Decided under the lock, and the job stops being the running one there, so a
        request a moment later is queued instead of being folded into a job that has ended."""
        with self._wake:
            if self._claimed:
                return False
            self._running = None
            for name in [n for n, entry in self._queue.items() if entry[4]]:
                del self._queue[name]
        log.info("guesses dropped: %s", why)
        return True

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
                name, (ref, path, sha, shift, guess) = self._queue.popitem(last=False)
                self._running = name
                self._claimed = False
            failed = False
            try:
                if path:
                    self._make(ref, path, sha, shift, guess=guess)
                else:
                    self._warm_song(ref)
            except (AudioError, StoreError, OSError, subprocess.SubprocessError) as exc:
                log.warning("no preview of %s %s: %s", ref, path, exc)
                failed = True
            except Exception:  # noqa: BLE001 -- one bad file must not end the queue
                log.exception("no preview of %s %s", ref, path)
                failed = True
            with self._wake:
                if self._running == name:
                    self._running = None
                    # A guess that failed is not remembered: somebody pressing play is tried for,
                    # not told for a minute that the file may be damaged.
                    if failed and (self._claimed or not guess):
                        self._failed[name] = time.monotonic()
                    elif not failed:
                        self._failed.pop(name, None)
                self._wake.notify_all()

    def _make(self, ref: str, path: str, sha: str, shift: int = 0, *, guess: bool = False) -> None:
        if self.ready(sha, shift) or self.store.version(ref, path) != sha:
            return  # made already, or replaced while it waited: the new one is asked for by name
        if (guess and self._still_a_guess()
                and self._used() + max(1, self._estimate(ref, path, sha)) > self.keep_bytes
                and self._give_up("the cache is full")):
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        if self.room and not self.room.fits(MAX_BYTES, KEEP_FREE):
            if guess and self._give_up("the disk is almost full"):
                return
            raise AudioError("the disk is almost full")
        tmp = self.folder / f".{uuid4().hex}.tmp"
        target = self.folder / f"{copy_name(sha, shift)}.m4a"
        try:
            self.encode(self.store.path(ref, path), tmp, **({"shift": shift} if shift else {}))
            guess = guess and self._still_a_guess()
            if (guess and self._used() + tmp.stat().st_size > self.keep_bytes
                    and self._give_up("the cache is full")):
                return  # dropped, not trimmed for: the copies there are being listened to
            guess = guess and self._still_a_guess()
            if self.store.version(ref, path) == sha:  # not swapped under ffmpeg's feet
                if guess:  # the oldest copy there is, so the first one trimmed
                    os.utime(tmp, (GUESS_MTIME, GUESS_MTIME))
                os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
        if not guess:
            self._trim()

    def _trim(self) -> None:
        """Least recently heard first (`heard`), guesses before anything, down to the cap. A
        preview is always safe to delete: it is remade."""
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
