"""The few files that must never be in the database, a log or a reply (mode 0600)."""

from __future__ import annotations

import contextlib
import json
import os
import threading
from pathlib import Path
from typing import Any

TOKEN = "drive-token.json"
SERVICE_ACCOUNT = "drive-service-account.json"
#: A resumable upload's address works without a password, so it is kept here too.
UPLOADS = "drive-uploads.json"


class Secrets:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self._lock = threading.RLock()

    def read(self, name: str) -> dict[str, Any] | None:
        """The JSON object, None when there is none, ValueError when it is not JSON."""
        try:
            text = (self.folder / name).read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError):
            raise ValueError("unreadable") from None
        try:
            data = json.loads(text)
        except ValueError:
            raise ValueError("not JSON") from None  # the original error quotes the file
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        return data

    def stamp(self, name: str) -> tuple[int, int] | None:
        """Changes when the file does, so one placed by hand is noticed."""
        try:
            stat = (self.folder / name).stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def write(self, name: str, data: dict[str, Any]) -> None:
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(OSError):
                os.chmod(self.folder, 0o700)
            target = self.folder / name
            part = target.with_name(f"{name}.{os.getpid()}.new")
            part.unlink(missing_ok=True)
            fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(data, out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(part, target)

    def delete(self, name: str) -> None:
        with self._lock:
            (self.folder / name).unlink(missing_ok=True)

    # resumable uploads ------------------------------------------------------
    def upload_session(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            try:
                found = (self.read(UPLOADS) or {}).get(key)
            except ValueError:
                return None
            return found if isinstance(found, dict) else None

    def set_upload_session(self, key: str, value: dict[str, Any] | None) -> None:
        with self._lock:
            try:
                data = self.read(UPLOADS) or {}
            except ValueError:
                data = {}
            if value is None:
                if key not in data:
                    return
                del data[key]
            else:
                data[key] = value
            self.write(UPLOADS, data)
