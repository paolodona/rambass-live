"""Does Google behave the way the sync assumes? A check with real files, in three parts.

The site writes with one credential (``drive.file``: only what it made) and reads with
another (a service account that is a Viewer of the folder). ``start`` tests all that two
credentials can test alone, and leaves two files for a person to change by hand, because
"a file somebody else made" cannot be made by the site. ``check`` looks at what the person
did. ``clean`` puts the site's own test files in the bin.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

from .client import DriveClient, DriveError

if TYPE_CHECKING:
    from .engine import DriveSync

FOLDER = "Site check"
EDIT, REPLACE, DELETE = "edit-me.txt", "replace-me.txt", "delete-me.txt"
PATIENCE = (0, 1, 2, 4, 8)  # what one credential writes, the other sees a moment later


class _Failed(Exception):
    pass


class SelfTest:
    def __init__(self, sync: DriveSync) -> None:
        self.sync = sync
        self.steps: list[dict[str, Any]] = []
        self.todo: list[str] = []
        self.kept: dict[str, Any] = sync.probe_state()

    def run(self, phase: str) -> dict[str, Any]:
        try:
            writer, reader = self._clients()
            {"start": self._start, "check": self._check, "clean": self._clean}[phase](
                writer, reader)
        except _Failed:
            pass
        except DriveError as exc:
            self._step("google", "Talk to Google Drive", False, self.sync.explain(exc))
        self.sync.put("probe", json.dumps(self.kept))
        return {"ok": bool(self.steps) and all(s["ok"] for s in self.steps),
                "steps": self.steps, "todo": self.todo}

    def _step(self, key: str, title: str, ok: bool, detail: str) -> bool:
        self.steps.append({"key": key, "title": title, "ok": ok, "detail": detail})
        return ok

    def _clients(self) -> tuple[DriveClient, DriveClient]:
        writer, reader = self.sync.writer(), self.sync.reader()
        if writer is None or self.sync.root_id is None:
            self._step("connect", "Drive is connected", False,
                       "Connect Google Drive first, and wait until the folder is there.")
            raise _Failed
        if reader is None:
            self._step("reader", "The reader works", False,
                       "Add the reader's key and let it see the folder first.")
            raise _Failed
        return writer, reader

    def _until(self, look: Callable[[], bool]) -> bool:
        for wait in PATIENCE:
            if wait:
                self.sync._sleep(wait)
            if look():
                return True
        return False

    def _put(self, writer: DriveClient, name: str, text: str, file_id: str | None = None) -> str:
        new = file_id is None
        file_id = file_id or writer.new_id()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "file"
            path.write_text(text, encoding="utf-8", newline="\n")
            writer.upload(path, file_id, create={
                "name": name, "parents": [self.kept["folder"]]} if new else None)
        if new:
            self.kept.setdefault("ours", []).append(file_id)
        return file_id

    def _start(self, writer: DriveClient, reader: DriveClient) -> None:
        folder = self.kept.get("folder")
        found = writer.get(folder) if folder else None
        if not found or found.get("trashed"):
            self.kept = {"folder": writer.new_id(), "ours": []}
            writer.create_folder(self.kept["folder"], FOLDER, self.sync.root_id)
        else:
            self._bin_ours(writer)
        first = "Written by the site.\n"
        edit = self._put(writer, EDIT, first)
        replace = self._put(writer, REPLACE, first)
        self._step("create", "The site can add a file", True, f"Two files are in {FOLDER}.")

        if not self._step(
            "read", "The reader can see and read it",
            self._until(lambda: self._reads(reader, edit, first)),
            "The reader is a Viewer of the folder. If this fails, share the folder with it.",
        ):
            return

        mark = reader.start_page_token()
        second = "Written by the site, then changed by the site.\n"
        self._put(writer, EDIT, second, edit)
        self._step("update", "The site can put a new version in the same file",
                   self._until(lambda: self._reads(reader, edit, second)),
                   "Same file, new content. Links to it keep working.")
        self._step("news", "The reader hears about a change",
                   self._until(lambda: any(c.get("fileId") == edit
                                           for c in reader.changes(mark)[0])),
                   "Without this, changes in Drive are only noticed once an hour.")

        gone = self._put(writer, DELETE, first)
        writer.trash(gone)
        self._step("delete", "The reader notices a deleted file",
                   self._until(lambda: self._gone(reader, gone)), "It was put in the bin.")
        again = self._put(writer, DELETE, second)
        self._step("back", "The site can put a deleted file back",
                   self._until(lambda: self._reads(reader, again, second)),
                   "A new file with the same name.")
        self.kept.update({"edit": edit, "edit_md5": _md5(second), "replace": replace})
        self.todo = [
            f"In Drive, open Rambass Live, then {FOLDER}. Best on a computer with Drive for "
            "desktop.",
            f"Open {EDIT} in a text editor, change a word and save.",
            f"Delete {REPLACE}. Then make a new text file with the same name, write something in "
            "it and save it there.",
            "Wait a minute, come back here and press Check the result.",
        ]

    def _check(self, writer: DriveClient, reader: DriveClient) -> None:
        if not self.kept.get("edit"):
            self._step("start", "The test was started", False, "Press Start the test first.")
            return
        items, _whole = reader.children([self.kept["folder"]])
        same = next((i for i in items if i["id"] == self.kept["edit"]), None)
        other = next((i for i in items if i["name"] == EDIT and i["id"] != self.kept["edit"]), None)
        if same and same.get("md5Checksum") != self.kept["edit_md5"]:
            self._step("edited", "A person's edit is noticed", True, "It is still the same file.")
        elif other:
            self._step("edited", "A person's edit is noticed", True,
                       "The editor made a new file of the same name. The site can handle that.")
        else:
            self._step("edited", "A person's edit is noticed", False,
                       f"{EDIT} has not changed yet.")
            self.todo.append(f"Change {EDIT}, save it, wait a minute and check again.")

        new = next((i for i in items if i["name"] == REPLACE and i["id"] != self.kept["replace"]),
                   None)
        if new is None:
            self._step("replaced", "A person's own file is noticed", False,
                       f"There is no new {REPLACE} yet.")
            self.todo.append(f"Delete {REPLACE}, make your own with that name, wait a minute and "
                             "check again.")
            return
        self._step("replaced", "A person's own file is noticed", True, "The reader sees it.")
        with TemporaryDirectory() as tmp:
            md5 = reader.download(new["id"], Path(tmp) / "file")
        self._step("content", "The reader can read it", md5 == new.get("md5Checksum"),
                   "The content arrived whole.")
        self._step("apart", "The site cannot touch a person's file", writer.get(new["id"]) is None,
                   "The site can only change files it made itself.")
        if not self.todo:
            self.todo = ["Press Clean up."]

    def _clean(self, writer: DriveClient, reader: DriveClient) -> None:
        folder = self.kept.get("folder")
        if not folder:
            self._step("clean", "Clean up", True, "There is nothing to clean up.")
            return
        ours = set(self.kept.get("ours", []))
        items, whole = reader.children([folder])
        theirs = [i["name"] for i in items if i["id"] not in ours]
        self._bin_ours(writer)
        if theirs or not whole:
            self._step("clean", "Clean up", True, "The site's own test files are in the bin.")
            self.todo = [f"Delete the folder {FOLDER} in Drive yourself: your own file is still "
                         "in it, and the site never deletes those."]
        else:
            writer.trash(folder)
            self._step("clean", "Clean up", True, "The test folder is in the bin.")
        self.kept = {}

    def _bin_ours(self, writer: DriveClient) -> None:
        for file_id in self.kept.get("ours", []):
            found = writer.get(file_id)
            if found and not found.get("trashed"):
                writer.trash(file_id)
        self.kept["ours"] = []

    @staticmethod
    def _reads(reader: DriveClient, file_id: str, text: str) -> bool:
        found = reader.get(file_id)
        if not found or found.get("md5Checksum") != _md5(text):
            return False
        with TemporaryDirectory() as tmp:
            return reader.download(file_id, Path(tmp) / "file") == _md5(text)

    @staticmethod
    def _gone(reader: DriveClient, file_id: str) -> bool:
        found = reader.get(file_id)
        return found is None or bool(found.get("trashed"))


def _md5(text: str) -> str:
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()
