"""Google Drive v3 over httpx: two kinds of token, and the dozen calls the sync needs.

No Google SDK. Nothing raised from here carries a URL, a token or Google's own text: a
:class:`DriveError` has a short ``code`` and the ``side`` it happened on, and that is what
reaches a log or a screen.
"""

from __future__ import annotations

import hashlib
import logging
import random
import re
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import jwt

from .secrets import TOKEN, Secrets

# httpx logs every URL at INFO, and an upload address is a password in itself.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE_FILE = "https://www.googleapis.com/auth/drive.file"
SCOPE_READ = "https://www.googleapis.com/auth/drive.readonly"
FOLDER_MIME = "application/vnd.google-apps.folder"
FILE_FIELDS = (
    "id,name,mimeType,md5Checksum,size,trashed,parents,modifiedTime,"
    "lastModifyingUser(displayName,emailAddress)"
)
CHUNK = 8 * 1024 * 1024  # a multiple of 256 KiB, as Drive requires
TRIES = 5
PARENTS_PER_QUERY = 40

WRITER, READER = "writer", "reader"
#: Trouble with the account or the connection, not with one file.
GLOBAL_CODES = {"auth", "quota", "rate", "network", "server", "api_off", "folder_gone", "stopped"}
_RATE = {"rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded",
         "sharingRateLimitExceeded"}


class DriveError(Exception):
    def __init__(self, code: str, side: str = WRITER, *, retry_after: float | None = None):
        super().__init__(f"{side}: {code}")
        self.code = code
        self.side = side
        self.retry_after = retry_after


def _error_for(response: httpx.Response, side: str) -> DriveError:
    status, reason = response.status_code, ""
    try:
        error = response.json().get("error")
        if isinstance(error, dict):
            reason = str((error.get("errors") or [{}])[0].get("reason") or "")
    except (ValueError, AttributeError, IndexError, TypeError):
        pass
    after: float | None = None
    try:
        after = float(response.headers.get("retry-after", ""))
    except ValueError:
        pass
    if status == 401:
        code = "auth"
    elif status == 429 or reason in _RATE:
        code = "rate"
    elif reason in ("storageQuotaExceeded", "quotaExceeded"):
        code = "quota"
    elif reason in ("accessNotConfigured", "SERVICE_DISABLED"):
        code = "api_off"
    elif status == 403:
        code = "forbidden"
    elif status == 404:
        code = "missing"
    elif status == 409:
        code = "exists"
    elif status >= 500:
        code = "server"
    else:
        code = "bad"
    return DriveError(code, side, retry_after=after)


class AdminTokens:
    """Short-lived access tokens from the admin's stored refresh token."""

    side = WRITER

    def __init__(self, http: httpx.Client, secrets: Secrets, client_id: str, client_secret: str):
        self.http, self.secrets = http, secrets
        self.client_id, self.client_secret = client_id, client_secret
        self._lock = threading.Lock()
        self._token, self._until = "", 0.0

    def forget(self) -> None:
        self._token = ""

    def access(self) -> str:
        with self._lock:
            if self._token and time.monotonic() < self._until:
                return self._token
            try:
                stored = self.secrets.read(TOKEN) or {}
            except ValueError:
                stored = {}
            refresh = stored.get("refresh_token")
            if not refresh:
                raise DriveError("auth", self.side)
            return self._fetch({
                "grant_type": "refresh_token", "refresh_token": refresh,
                "client_id": self.client_id, "client_secret": self.client_secret,
            })

    def _fetch(self, form: dict[str, str]) -> str:
        data = token_request(self.http, form, self.side)
        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            raise DriveError("auth", self.side)
        self._token = token
        self._until = time.monotonic() + max(30.0, float(data.get("expires_in") or 3600) - 120)
        return token


class ReaderTokens(AdminTokens):
    """Access tokens for the service account: a signed statement swapped for a token."""

    side = READER

    def __init__(self, http: httpx.Client, key: dict[str, Any]):
        self.http, self.key = http, key
        self._lock = threading.Lock()
        self._token, self._until = "", 0.0

    def access(self) -> str:
        with self._lock:
            if self._token and time.monotonic() < self._until:
                return self._token
            now = int(time.time())
            try:
                signed = jwt.encode(
                    {"iss": self.key["client_email"], "scope": SCOPE_READ, "aud": TOKEN_URL,
                     "iat": now, "exp": now + 3600},
                    self.key["private_key"], algorithm="RS256",
                    headers={"kid": str(self.key.get("private_key_id") or "")},
                )
            except Exception:  # the message could quote the key
                raise DriveError("auth", self.side) from None
            return self._fetch({
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": signed,
            })


def token_request(http: httpx.Client, form: dict[str, str], side: str) -> dict[str, Any]:
    try:
        response = http.post(TOKEN_URL, data=form)
    except httpx.HTTPError:
        raise DriveError("network", side) from None
    if response.status_code == 429:
        raise DriveError("rate", side)
    if response.status_code >= 500:
        raise DriveError("server", side)
    if response.status_code != 200:  # invalid_grant: revoked, expired, or a deleted key
        raise DriveError("auth", side)
    try:
        data = response.json()
    except ValueError:
        raise DriveError("server", side) from None
    if not isinstance(data, dict):
        raise DriveError("server", side)
    return data


def check_service_account(data: Any) -> dict[str, Any]:
    """The key file if it is one, else ValueError with a sentence for the person."""
    if not isinstance(data, dict) or data.get("type") != "service_account":
        raise ValueError("That is not a service account key. Choose the JSON file Google "
                         "gave you when you created the key.")
    email, pem = data.get("client_email"), data.get("private_key")
    if not isinstance(email, str) or not re.fullmatch(
        r"[a-z0-9.\-]+@[a-z0-9.\-]+\.gserviceaccount\.com", email
    ):
        raise ValueError("The key file has no service account address in it.")
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    try:
        ok = isinstance(load_pem_private_key(str(pem).encode(), None), RSAPrivateKey)
    except Exception:  # never let the parser's message, or the key, travel further
        ok = False
    if not ok:
        raise ValueError("The key inside that file is damaged. Create a new key and use that one.")
    return data


class DriveClient:
    """One credential's view of Drive."""

    def __init__(
        self,
        http: httpx.Client,
        tokens: AdminTokens,
        *,
        sleep: Callable[[float], None] = time.sleep,
        stopped: Callable[[], bool] = lambda: False,
    ) -> None:
        self.http, self.tokens = http, tokens
        self.side = tokens.side
        self._sleep, self._stopped = sleep, stopped

    # plumbing ---------------------------------------------------------------
    def _err(self, code: str) -> DriveError:
        return DriveError(code, self.side)

    def _pause(self, attempt: int, error: DriveError) -> None:
        if self._stopped():
            raise self._err("stopped")
        wait = min(30.0, 2.0**attempt + random.random())
        if error.retry_after:
            if error.retry_after > 60:  # too long to sit on: let the engine come back later
                raise error
            wait = max(wait, error.retry_after)
        self._sleep(wait)

    def _send(self, method: str, url: str, *, ok: tuple[int, ...] = (200, 201, 204),
              **kwargs: Any) -> httpx.Response:
        """One call, retried when Drive is busy or away, and once with a fresh token."""
        headers = dict(kwargs.pop("headers", {}))
        renewed = False
        attempt = 0
        while True:
            if self._stopped():
                raise self._err("stopped")
            headers["Authorization"] = f"Bearer {self.tokens.access()}"
            try:
                response = self.http.request(method, url, headers=headers, **kwargs)
            except httpx.HTTPError:
                error = self._err("network")
            else:
                if response.status_code in ok:
                    return response
                error = _error_for(response, self.side)
                if error.code == "auth" and not renewed:
                    renewed = True
                    self.tokens.forget()
                    continue
            attempt += 1
            if error.code not in ("rate", "server", "network") or attempt >= TRIES:
                raise error from None
            self._pause(attempt - 1, error)

    def _json(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        params = {"supportsAllDrives": "true", **kwargs.pop("params", {})}
        response = self._send(method, url, params=params, **kwargs)
        try:
            data = response.json() if response.content else {}
        except ValueError:
            raise self._err("server") from None
        return data if isinstance(data, dict) else {}

    # reading ----------------------------------------------------------------
    def get(self, file_id: str) -> dict[str, Any] | None:
        """The file, also when it is in the bin; None when this credential cannot see it."""
        try:
            return self._json("GET", f"{API}/files/{file_id}", params={"fields": FILE_FIELDS})
        except DriveError as exc:
            if exc.code == "missing":
                return None
            raise

    def children(self, folder_ids: Iterable[str]) -> tuple[list[dict[str, Any]], bool]:
        """Everything directly inside these folders, and whether Drive says that is all."""
        ids, out, complete = list(folder_ids), [], True
        for start in range(0, len(ids), PARENTS_PER_QUERY):
            group = " or ".join(f"'{i}' in parents" for i in ids[start:start + PARENTS_PER_QUERY])
            page = ""
            while True:
                params = {
                    "q": f"({group}) and trashed = false", "pageSize": "1000", "spaces": "drive",
                    "includeItemsFromAllDrives": "true",
                    "fields": f"nextPageToken,incompleteSearch,files({FILE_FIELDS})",
                }
                if page:
                    params["pageToken"] = page
                data = self._json("GET", f"{API}/files", params=params)
                out += data.get("files") or []
                complete = complete and not data.get("incompleteSearch")
                page = data.get("nextPageToken") or ""
                if not page:
                    break
        return out, complete

    def start_page_token(self) -> str:
        return str(self._json("GET", f"{API}/changes/startPageToken")["startPageToken"])

    def changes(self, token: str) -> tuple[list[dict[str, Any]], str]:
        """Every change since *token*, and the token to use next time."""
        out: list[dict[str, Any]] = []
        while True:
            data = self._json("GET", f"{API}/changes", params={
                "pageToken": token, "pageSize": "1000", "spaces": "drive",
                "includeRemoved": "true", "includeItemsFromAllDrives": "true",
                "fields": "nextPageToken,newStartPageToken,"
                          f"changes(changeType,fileId,removed,file({FILE_FIELDS}))",
            })
            out += data.get("changes") or []
            if data.get("newStartPageToken"):
                return out, str(data["newStartPageToken"])
            if not data.get("nextPageToken"):
                raise self._err("server")
            token = str(data["nextPageToken"])

    def about(self) -> dict[str, Any]:
        return self._json("GET", f"{API}/about", params={
            "fields": "user(displayName,emailAddress),storageQuota(limit,usage)"})

    def download(self, file_id: str, target: Path) -> str:
        """Stream the content to *target*; returns its md5."""
        attempt, renewed = 0, False
        while True:
            digest = hashlib.md5(usedforsecurity=False)
            headers = {"Authorization": f"Bearer {self.tokens.access()}"}
            try:
                with self.http.stream(
                    "GET", f"{API}/files/{file_id}", headers=headers,
                    params={"alt": "media", "supportsAllDrives": "true"},
                ) as response:
                    if response.status_code == 200:
                        with open(target, "wb") as out:
                            for block in response.iter_bytes(1024 * 1024):
                                if self._stopped():
                                    raise self._err("stopped")
                                digest.update(block)
                                out.write(block)
                        return digest.hexdigest()
                    response.read()
                    error = _error_for(response, self.side)
            except httpx.HTTPError:
                error = self._err("network")
            if error.code == "auth" and not renewed:
                renewed = True
                self.tokens.forget()
                continue
            attempt += 1
            if error.code not in ("rate", "server", "network") or attempt >= TRIES:
                raise error
            self._pause(attempt - 1, error)

    # writing ----------------------------------------------------------------
    def new_id(self) -> str:
        """An id chosen before the file exists, so a repeated create cannot make a second one."""
        data = self._json("GET", f"{API}/files/generateIds",
                          params={"count": "1", "space": "drive", "type": "files"})
        return str(data["ids"][0])

    def create_folder(self, file_id: str, name: str, parent: str | None) -> None:
        body: dict[str, Any] = {"id": file_id, "name": name, "mimeType": FOLDER_MIME}
        if parent:
            body["parents"] = [parent]
        try:
            self._json("POST", f"{API}/files", json=body, params={"fields": "id"})
        except DriveError as exc:
            if exc.code != "exists":  # made by a try whose answer never arrived
                raise

    def share_with_reader(self, file_id: str, email: str) -> None:
        self._json("POST", f"{API}/files/{file_id}/permissions",
                   params={"sendNotificationEmail": "false", "fields": "id"},
                   json={"type": "user", "role": "reader", "emailAddress": email})

    def move(self, file_id: str, to: str, away_from: list[str]) -> None:
        """Put one of the app's own files back into one of the app's own folders."""
        params = {"addParents": to, "fields": "id"}
        if away_from:
            params["removeParents"] = ",".join(away_from)
        self._json("PATCH", f"{API}/files/{file_id}", params=params, json={})

    def place(self, file_id: str, name: str, parent: str, parents: list[str]) -> None:
        """Give one of the app's own folders its name, and put it in *parent*."""
        params = {"fields": "id"}
        if parent not in parents:
            params["addParents"] = parent
            if parents:
                params["removeParents"] = ",".join(parents)
        self._json("PATCH", f"{API}/files/{file_id}", params=params, json={"name": name})

    def trash(self, file_id: str) -> None:
        """For the self test's own files, and an album folder of the app's that is empty."""
        self._json("PATCH", f"{API}/files/{file_id}", params={"fields": "id"},
                   json={"trashed": True})

    def upload(
        self,
        path: Path,
        file_id: str,
        *,
        create: dict[str, Any] | None = None,
        session: str | None = None,
        save_session: Callable[[str | None], None] = lambda _uri: None,
    ) -> dict[str, Any]:
        """Send *path* in pieces, never the whole of it in memory.

        ``create`` is ``{"name", "parents"}`` for a new file and None to put new content in an
        existing one. ``session`` is an address saved by an earlier run: Drive is asked how
        much it already holds and the rest follows.
        """
        size = path.stat().st_size
        restarts = failures = 0
        with open(path, "rb") as source:
            offset = 0
            if session and _is_google(session):
                state = self._upload_state(session, size)
                if isinstance(state, dict):
                    save_session(None)
                    return state
                if state is None:
                    session = None
                else:
                    offset = state
            else:
                session = None
            while True:
                if session is None:
                    session = self._open_upload(file_id, size, create)
                    save_session(session)
                    offset = 0
                source.seek(offset)
                block = source.read(CHUNK)
                headers = {"Authorization": f"Bearer {self.tokens.access()}"}
                if size:
                    if not block:  # shorter than it was a moment ago: replaced under us
                        save_session(None)
                        raise self._err("changed")
                    headers["Content-Range"] = f"bytes {offset}-{offset + len(block) - 1}/{size}"
                if self._stopped():
                    raise self._err("stopped")
                try:
                    response = self.http.put(session, content=block, headers=headers)
                except httpx.HTTPError:
                    error = self._err("network")
                else:
                    if response.status_code in (200, 201):
                        save_session(None)
                        return self._uploaded(response)
                    if response.status_code == 308:
                        moved = _held(response)
                        failures = 0 if moved > offset else failures + 1
                        offset = moved
                        if failures < TRIES:
                            continue
                        raise self._err("server")
                    error = _error_for(response, self.side)
                    if error.code == "auth":
                        self.tokens.forget()
                    elif error.code in ("missing", "bad") or response.status_code == 410:
                        restarts += 1
                        save_session(None)
                        if restarts > 1:
                            raise error
                        session = None
                        continue
                    elif error.code not in ("rate", "server"):
                        save_session(None)
                        raise error
                failures += 1
                if failures >= TRIES:
                    raise error
                self._pause(failures - 1, error)
                state = self._upload_state(session, size)
                if isinstance(state, dict):
                    save_session(None)
                    return state
                if state is None:
                    session = None
                else:
                    offset = state

    def _open_upload(self, file_id: str, size: int, create: dict[str, Any] | None) -> str:
        params = {"uploadType": "resumable", "supportsAllDrives": "true", "fields": FILE_FIELDS}
        headers = {"X-Upload-Content-Length": str(size),
                   "X-Upload-Content-Type": "application/octet-stream"}
        if create is None:
            response = self._send("PATCH", f"{UPLOAD}/files/{file_id}", params=params,
                                  headers=headers, json={})
        else:
            response = self._send("POST", f"{UPLOAD}/files", params=params, headers=headers,
                                  json={"id": file_id, **create})
        where = response.headers.get("location", "")
        if not _is_google(where):
            raise self._err("server")
        return where

    def _upload_state(self, session: str, size: int) -> int | dict[str, Any] | None:
        """Bytes Drive holds, the finished file, or None when the session is over."""
        try:
            response = self._send("PUT", session, ok=(200, 201, 308),
                                  headers={"Content-Range": f"bytes */{size}"})
        except DriveError as exc:
            if exc.code in GLOBAL_CODES:
                raise
            return None
        return _held(response) if response.status_code == 308 else self._uploaded(response)

    def _uploaded(self, response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError:
            raise self._err("server") from None
        return data if isinstance(data, dict) else {}


def _is_google(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (host == "googleapis.com"
                                        or host.endswith(".googleapis.com"))


def _held(response: httpx.Response) -> int:
    match = re.fullmatch(r"bytes=0-(\d+)", response.headers.get("range", ""))
    return int(match[1]) + 1 if match else 0
