"""The outline of a recording, so a screen can draw it without downloading it.

`RATE` pairs a second, each the lowest and highest sample of its 5 ms, as signed bytes. ffmpeg
decodes as a stream, so an hour of audio costs no more memory than a second. Kept beside the
previews under the sha256 of what they were made from, and always safe to delete.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import threading
import time
from collections import OrderedDict
from pathlib import Path
from uuid import uuid4

import numpy as np

from ..audio import AudioError, ffmpeg_path
from .previews import FORMATS, MAX_SECONDS, RETRY_AFTER_S
from .store import Store, StoreError

log = logging.getLogger("live.peaks")

RATE = 200
#: Enough to see a hi-hat; a whole number of samples per pair keeps the time exact.
SAMPLE_RATE = 22_000
PER = SAMPLE_RATE // RATE
BLOCK_S = 10
KEEP = 1000


def measure(source: Path) -> dict:
    """`{rate, seconds, peaks}`; `peaks` is base64 of int8 low, high, low, high, ..."""
    process = subprocess.Popen(
        [ffmpeg_path(), "-v", "error", "-nostdin", "-threads", "1", "-protocol_whitelist", "file",
         "-format_whitelist", FORMATS, "-i", str(source), "-t", str(MAX_SECONDS), "-map", "0:a:0",
         "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert process.stdout is not None
    out, samples = bytearray(), 0
    with process.stdout as stream:
        while block := stream.read(SAMPLE_RATE * 2 * BLOCK_S):
            values = np.frombuffer(block[:len(block) // 2 * 2], dtype="<i2")
            samples += len(values)
            short = -len(values) % PER
            pairs = np.pad(values, (0, short)).reshape(-1, PER)
            both = np.stack([pairs.min(axis=1), pairs.max(axis=1)], axis=1)
            out += np.round(both / 32768 * 127).astype(np.int8).tobytes()
    if process.wait() != 0 or not samples:
        raise AudioError("ffmpeg could not read it")
    return {"rate": RATE, "seconds": round(samples / SAMPLE_RATE, 3),
            "peaks": base64.b64encode(bytes(out)).decode()}


class Peaks:
    """Made in one background thread, one at a time; `get` waits a little for its own."""

    def __init__(self, folder: Path, store: Store, measure=measure) -> None:
        self.folder = Path(folder)
        self.store = store
        self.measure = measure
        self._wake = threading.Condition()
        self._queue: OrderedDict[str, tuple[str, str]] = OrderedDict()
        self._running: str | None = None
        self._failed: dict[str, float] = {}
        self._thread: threading.Thread | None = None
        self._stopping = False

    def ready(self, sha: str) -> Path | None:
        path = self.folder / f"{sha}.peaks"
        return path if path.is_file() else None

    def failed(self, sha: str) -> bool:
        at = self._failed.get(sha)
        return at is not None and time.monotonic() - at < RETRY_AFTER_S

    def get(self, ref: str, path: str, sha: str, wait: float) -> Path | None:
        """The file with the outline, or None when it takes longer or cannot be made."""
        if (found := self.ready(sha)) or self.failed(sha):
            return found
        with self._wake:
            if sha != self._running and not self._stopping:
                self._queue.setdefault(sha, (ref, path))
                self._queue.move_to_end(sha, last=False)
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="peaks", daemon=True)
                self._thread.start()
            self._wake.notify_all()
            self._wake.wait_for(lambda: sha not in self._queue and sha != self._running, wait)
        return self.ready(sha)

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
            try:
                self._make(ref, path, sha)
                self._failed.pop(sha, None)
            except (AudioError, StoreError, OSError, ValueError) as exc:
                log.warning("no outline of %s %s: %s", ref, path, exc)
                self._failed[sha] = time.monotonic()
            except Exception:  # noqa: BLE001 -- one bad file must not end the queue
                log.exception("no outline of %s %s", ref, path)
                self._failed[sha] = time.monotonic()
            with self._wake:
                self._running = None
                self._wake.notify_all()

    def _make(self, ref: str, path: str, sha: str) -> None:
        if self.ready(sha):
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / f".{uuid4().hex}.tmp"
        try:
            tmp.write_text(json.dumps(self.measure(self.store.path(ref, path))), encoding="ascii")
            if self.store.version(ref, path) == sha:  # not swapped while it was read
                os.replace(tmp, self.folder / f"{sha}.peaks")
        finally:
            tmp.unlink(missing_ok=True)
        found = sorted(self.folder.glob("*.peaks"), key=lambda p: p.stat().st_mtime)
        for old in found[:-KEEP]:
            old.unlink(missing_ok=True)
