"""An in-memory Google Drive for the tests, spoken to over httpx like the real one.

It plays the parts that make this sync hard: two credentials that see different files,
ids chosen in advance, uploads in pieces that can be cut off, two files of one name in a
folder, a change feed with bookmarks, and every error Google is known to answer with.
Never used by the running site.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

import httpx
import jwt

from .client import FOLDER_MIME, SCOPE_FILE, SCOPE_READ, TOKEN_URL

ADMIN = "admin@example.com"
FRIEND = "friend@example.com"
READER_EMAIL = "@".join(("reader", "example.iam.gserviceaccount.com"))  # not a real address


@dataclass
class Item:
    id: str
    name: str
    mime: str
    parent: str | None
    by_app: bool
    data: bytes = b""
    trashed: bool = False
    author: str = ADMIN
    stamp: int = 0
    revisions: list[bytes] = field(default_factory=list)


@dataclass
class UploadSession:
    file_id: str
    size: int
    create: dict[str, Any] | None
    data: bytearray = field(default_factory=bytearray)


class FakeDrive:
    REFRESH, ACCESS = "REFRESH-TOKEN-MARK", "ACCESS-TOKEN-MARK"

    def __init__(self) -> None:
        self.items: dict[str, Item] = {}
        self.sessions: dict[str, UploadSession] = {}
        self.viewers: dict[str, set[str]] = {}
        self.log: list[tuple[str, str]] = []  # (method, path) of every call
        self.feed: list[str] = []             # file ids, in the order they changed
        self.first_token = 0                  # bookmarks older than this are refused
        self.refresh_ok = True
        self.expired: set[str] = set()        # access tokens that stopped working
        self.capacity: int | None = None
        self.account = ADMIN
        self.granted = SCOPE_FILE
        self.give_refresh = True
        self.forms: list[dict[str, str]] = []
        #: Called first with every request; a Response or an exception takes its place.
        self.fault: Callable[[httpx.Request], httpx.Response | None] = lambda _r: None
        #: Google's way of saying a listing may not be all there is.
        self.incomplete = False
        self._ids = self._tokens = 0

    def http(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    # what a person does in Drive -----------------------------------------------------------
    def person_adds(self, name: str, parent: str, data: bytes = b"theirs",
                    mime: str = "application/octet-stream", author: str = FRIEND) -> Item:
        item = Item(self.new_id(), name, mime, parent, False, data, author=author)
        self.items[item.id] = item
        return self._touch(item)

    def person_edits(self, item: Item, data: bytes, author: str = FRIEND) -> None:
        item.revisions.append(item.data)
        item.data, item.author = data, author
        self._touch(item)

    def person_deletes(self, item: Item) -> None:
        """Into the bin, with everything in it."""
        item.trashed = True
        self._touch(item)
        for child in [i for i in self.items.values() if i.parent == item.id]:
            self.person_deletes(child)

    def member_deletes(self, item: Item) -> None:
        """Deleted by somebody who does not own it: it only leaves the folder."""
        item.parent = "owners-drive"
        self._touch(item)

    def person_deletes_for_good(self, item: Item) -> None:
        for child in [i for i in self.items.values() if i.parent == item.id]:
            self.person_deletes_for_good(child)
        del self.items[item.id]
        self.feed.append(item.id)

    def share(self, item: Item, email: str = READER_EMAIL) -> None:
        self.viewers.setdefault(item.id, set()).add(email)

    # looking inside ------------------------------------------------------------------------
    def find(self, *path: str) -> Item:
        found = self.all(*path)
        assert len(found) == 1, f"{len(found)} of {'/'.join(path)}"
        return found[0]

    def all(self, *path: str) -> list[Item]:
        """The live items at this path; names may repeat."""
        level: list[str | None] = [None]
        items: list[Item] = []
        for name in path:
            items = [i for i in self.items.values()
                     if i.parent in level and i.name == name and not i.trashed]
            level = [i.id for i in items]
        return items

    def listing(self, item: Item) -> list[str]:
        return sorted(i.name for i in self.items.values()
                      if i.parent == item.id and not i.trashed)

    # plumbing ------------------------------------------------------------------------------
    def new_id(self) -> str:
        self._ids += 1
        return f"id{self._ids:05d}"

    def _touch(self, item: Item) -> Item:
        self.feed.append(item.id)
        item.stamp = len(self.feed)
        return item

    def _visible(self, item: Item, who: str) -> bool:
        if who == "app":
            return item.by_app
        node: Item | None = item
        while node:
            if READER_EMAIL in self.viewers.get(node.id, set()):
                return True
            node = self.items.get(node.parent or "")
        return False

    def _json(self, item: Item) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": item.id, "name": item.name, "mimeType": item.mime, "trashed": item.trashed,
            "parents": [item.parent or "my-drive"],
            "modifiedTime": f"2026-01-01T{item.stamp // 3600:02d}:{item.stamp // 60 % 60:02d}:"
                            f"{item.stamp % 60:02d}.000Z",
            "lastModifyingUser": {"emailAddress": item.author},
        }
        if not item.mime.startswith("application/vnd.google-apps."):
            out["md5Checksum"] = hashlib.md5(item.data, usedforsecurity=False).hexdigest()
            out["size"] = str(len(item.data))
        return out

    def handle(self, request: httpx.Request) -> httpx.Response:
        request.read()
        path = request.url.path
        self.log.append((request.method, path))
        fault = self.fault(request)
        if fault is not None:
            return fault
        if str(request.url).split("?")[0] == TOKEN_URL:
            return self._token(request)
        if path == "/upload/session":
            return self._piece(request)
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if token in self.expired or not token.startswith((self.ACCESS, "READER-TOKEN")):
            return error(401, "authError")
        who = "app" if token.startswith(self.ACCESS) else "reader"
        params = dict(request.url.params)
        if path.startswith("/upload/drive/v3/files"):
            return self._open(request, path, who)
        path = path.removeprefix("/drive/v3/")
        body = json.loads(request.content) if request.content else {}
        if path == "about":
            quota = {"usage": str(self._used())}
            if self.capacity is not None:
                quota["limit"] = str(self.capacity)
            return httpx.Response(200, json={
                "user": {"emailAddress": self.account}, "storageQuota": quota})
        if path == "changes/startPageToken":
            return httpx.Response(200, json={"startPageToken": str(len(self.feed))})
        if path == "changes":
            return self._changes(int(params["pageToken"]), who)
        if path == "files/generateIds":
            return httpx.Response(200, json={"ids": [self.new_id()]})
        if path == "files" and request.method == "GET":
            return self._list(params, who)
        if path == "files" and request.method == "POST":
            return self._create(body, b"", who)
        file_id = path.split("/")[1]
        item = self.items.get(file_id)
        if item is None or not self._visible(item, who):
            return error(404, "notFound")
        if path.endswith("/permissions"):
            if who != "app":
                return error(403, "insufficientFilePermissions")
            assert body["role"] == "reader"
            self.share(item, body["emailAddress"])
            return httpx.Response(200, json={"id": "p1"})
        if request.method == "PATCH":
            if who != "app":
                return error(403, "insufficientFilePermissions")
            if params.get("addParents"):
                assert params.get("removeParents", "") == (item.parent or "")
                assert self._visible(self.items[params["addParents"]], who)
                item.parent = params["addParents"]
                self._touch(item)
            if body.get("name") and body["name"] != item.name:
                item.name = body["name"]
                self._touch(item)
            if body.get("trashed"):
                self.person_deletes(item)
            return httpx.Response(200, json=self._json(item))
        if request.method == "GET":
            if params.get("alt") == "media":
                return httpx.Response(200, content=item.data)
            return httpx.Response(200, json=self._json(item))
        raise AssertionError(f"the sync must never call {request.method} {path}")

    def _used(self) -> int:
        return sum(len(i.data) for i in self.items.values() if i.by_app)

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.forms.append(form)
        self._tokens += 1
        if form["grant_type"] == "refresh_token":
            if not self.refresh_ok or form["refresh_token"] != self.REFRESH:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={
                "access_token": f"{self.ACCESS}-{self._tokens}", "expires_in": 3600})
        if form["grant_type"] == "authorization_code":
            if form["code"] != "good-code":
                return httpx.Response(400, json={"error": "invalid_grant"})
            out = {"access_token": f"{self.ACCESS}-{self._tokens}", "expires_in": 3600,
                   "scope": self.granted}
            if self.give_refresh:
                out["refresh_token"] = self.REFRESH
            return httpx.Response(200, json=out)
        claims = jwt.decode(form["assertion"], options={"verify_signature": False})
        assert claims["scope"] == SCOPE_READ and claims["aud"] == TOKEN_URL
        if claims["iss"] != READER_EMAIL:
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(200, json={
            "access_token": f"READER-TOKEN-{self._tokens}", "expires_in": 3600})

    def _list(self, params: dict[str, str], who: str) -> httpx.Response:
        parents = re.findall(r"'([^']+)' in parents", params["q"])
        assert "trashed = false" in params["q"]
        found = [self._json(i) for i in self.items.values()
                 if i.parent in parents and not i.trashed and self._visible(i, who)]
        start = int(params.get("pageToken") or 0)
        out: dict[str, Any] = {"files": found[start:start + 50],
                               "incompleteSearch": self.incomplete}
        if start + 50 < len(found):
            out["nextPageToken"] = str(start + 50)
        return httpx.Response(200, json=out)

    def _changes(self, token: int, who: str) -> httpx.Response:
        if token < self.first_token:
            return error(400, "invalid")
        page = self.feed[token:token + 100]
        out = []
        for file_id in dict.fromkeys(page):
            item = self.items.get(file_id)
            if item is None or not self._visible(item, who):
                out.append({"changeType": "file", "fileId": file_id, "removed": True})
            else:
                out.append({"changeType": "file", "fileId": file_id, "removed": False,
                            "file": self._json(item)})
        done = token + 100 >= len(self.feed)
        after = {"newStartPageToken": str(len(self.feed))} if done else {
            "nextPageToken": str(token + 100)}
        return httpx.Response(200, json={"changes": out, **after})

    def _create(self, body: dict[str, Any], data: bytes, who: str) -> httpx.Response:
        if who != "app":
            return error(403, "storageQuotaExceeded")  # a service account owns no space
        if body["id"] in self.items:
            return error(409, "fileIdInUse")
        parent = (body.get("parents") or [None])[0]
        if parent and (parent not in self.items or not self._visible(self.items[parent], who)):
            return error(404, "notFound")
        item = Item(body["id"], body["name"], body.get("mimeType", "application/octet-stream"),
                    parent, True, data, author=self.account)
        self.items[item.id] = item
        self._touch(item)
        return httpx.Response(200, json=self._json(item))

    def _open(self, request: httpx.Request, path: str, who: str) -> httpx.Response:
        size = int(request.headers["x-upload-content-length"])
        body = json.loads(request.content)
        if request.method == "POST":
            file_id, create = body["id"], body
            if file_id in self.items:
                return error(409, "fileIdInUse")
            parent = body["parents"][0]
            if parent not in self.items or not self._visible(self.items[parent], who):
                return error(404, "notFound")
        else:
            file_id, create = path.rsplit("/", 1)[1], None
            item = self.items.get(file_id)
            if item is None or not self._visible(item, who):
                return error(404, "notFound")
        if who != "app":
            return error(403, "insufficientFilePermissions")
        if self.capacity is not None and self._used() + size > self.capacity:
            return error(403, "storageQuotaExceeded")
        key = f"UPLOAD-MARK-{len(self.sessions)}"
        self.sessions[key] = UploadSession(file_id, size, create)
        return httpx.Response(200, headers={
            "location": f"https://www.googleapis.com/upload/session?upload_id={key}"})

    def _piece(self, request: httpx.Request) -> httpx.Response:
        session = self.sessions.get(request.url.params["upload_id"])
        if session is None:
            return error(404, "notFound")
        span = request.headers.get("content-range", "")
        if span.startswith("bytes */"):
            if len(session.data) < session.size or session.size == 0:
                return self._held(session)
        elif span:
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", span)
            assert match and int(match[3]) == session.size
            assert int(match[1]) == len(session.data), "a piece out of order"
            assert int(match[2]) - int(match[1]) + 1 == len(request.content)
            if int(match[2]) + 1 < session.size:
                assert len(request.content) % (256 * 1024) == 0
            session.data += request.content
        if len(session.data) < session.size:
            return self._held(session)
        if session.create is not None and session.file_id not in self.items:
            return self._create(session.create, bytes(session.data), "app")
        item = self.items[session.file_id]
        if item.data != bytes(session.data):
            item.revisions.append(item.data)
            item.data, item.author = bytes(session.data), self.account
            self._touch(item)
        return httpx.Response(200, json=self._json(item))

    @staticmethod
    def _held(session: UploadSession) -> httpx.Response:
        headers = {"range": f"bytes=0-{len(session.data) - 1}"} if session.data else {}
        return httpx.Response(308, headers=headers)


def error(status: int, reason: str, **headers: str) -> httpx.Response:
    return httpx.Response(status, headers=headers, json={"error": {
        "code": status, "message": f"GOOGLE-TEXT-MARK {reason}", "errors": [{"reason": reason}]}})


def is_folder(item: Item) -> bool:
    return item.mime == FOLDER_MIME
