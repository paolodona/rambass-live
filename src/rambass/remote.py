"""`rambass pull` and `rambass push`: keep this checkout and live.rambass.com in step.

Both compare three things per file: what is here, what is on the site, and what the two agreed
on the last time (`.rambass/sync.json`, git-ignored). Changed on one side only: it is copied to
the other. Changed on both: it is listed as a conflict and neither side is touched. Nothing is
ever deleted on either side.

Stdlib only (urllib): the core commands have to run on a laptop with nothing extra installed.
The token lives in the user's own config folder, never in the repo, which is public.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO
from uuid import uuid4

from .manifest import MANIFEST_NAME
from .project import Project, ProjectError
from .songfiles import (
    MEDIA,
    PROJECT_REF,
    SUBFOLDERS,
    TEXT,
    is_scratch,
    path_problem,
    suffix,
    valid_ref,
)

DEFAULT_URL = "https://live.rambass.com"
STATE_FILE = Path(".rambass") / "sync.json"
BACKUPS = Path(".rambass") / "replaced"
CONFIG_ENV = "RAMBASS_REMOTE_CONFIG"
CHUNK = 1024 * 1024
#: One request can carry this much; the site says less if it wants less.
DIRECT_LIMIT = 8 * 1024 * 1024
RETRIES = 3
RETRY_WAIT = 2.0


class RemoteError(ProjectError):
    """The site said no, or could not be reached. The message says what to do next."""

    def __init__(self, message: str, *, status: int = 0, code: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


# ── where the token lives ────────────────────────────────────────────────
def config_path() -> Path:
    if override := os.environ.get(CONFIG_ENV):
        return Path(override)
    if os.name == "nt" and (roaming := os.environ.get("APPDATA")):
        return Path(roaming) / "rambass" / "remote.json"
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "rambass" / "remote.json"


def check_url(url: str) -> str:
    """The token goes to this address, so it has to be https (or this very machine)."""
    parts = urllib.parse.urlsplit(url.strip().rstrip("/"))
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if not parts.hostname or parts.scheme not in ("https", "http") \
            or (parts.scheme == "http" and not local):
        raise RemoteError(f"{url!r} is not a site address; it should look like {DEFAULT_URL}")
    return f"{parts.scheme}://{parts.netloc}"


def save_login(url: str, token: str) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{uuid4().hex}.tmp")
    descriptor = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"url": url, "token": token}, handle)
    os.replace(tmp, path)
    return path


#: Instead of `rambass remote login`, where there is nobody to type: the listener's container.
TOKEN_ENV, URL_ENV = "RAMBASS_REMOTE_TOKEN", "RAMBASS_REMOTE_URL"


def load_login() -> tuple[str, str]:
    if token := os.environ.get(TOKEN_ENV):
        return check_url(os.environ.get(URL_ENV) or DEFAULT_URL), token.strip()
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        return check_url(data["url"]), str(data["token"])
    except FileNotFoundError:
        raise RemoteError("not signed in to the site yet. Make a token there (/tokens.html), "
                          "then run `rambass remote login`") from None
    except (ValueError, KeyError, TypeError):
        raise RemoteError(f"{config_path()} is damaged; run `rambass remote login` again") from None


# ── talking to the site ──────────────────────────────────────────────────
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would send the token along to wherever a redirect points."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Client:
    def __init__(self, url: str, token: str, *, timeout: float = 120) -> None:
        self.url = check_url(url)
        self._token = token
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def __repr__(self) -> str:
        return f"Client({self.url!r})"

    def _open(self, method: str, path: str, *, query: dict | None = None,
              body: bytes | None = None, kind: str = "",
              extra: dict[str, str] | None = None) -> http.client.HTTPResponse:
        url = f"{self.url}/api/v1/cli{path}"
        if given := {k: v for k, v in (query or {}).items() if v is not None}:
            url += f"?{urllib.parse.urlencode(given)}"
        # Cloudflare turns away urllib's own User-Agent.
        headers = {"Authorization": f"Bearer {self._token}", "User-Agent": "rambass-cli/1",
                   "Accept": "application/json", **(extra or {})}
        if kind:
            headers["Content-Type"] = kind
        request = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            return self._opener.open(request, timeout=self._timeout)
        except urllib.error.HTTPError as exc:
            raise _refused(exc) from None
        except (OSError, http.client.HTTPException) as exc:
            reason = getattr(exc, "reason", None) or exc
            raise RemoteError(f"cannot reach {self.url} ({reason}). Check the connection and "
                              f"run it again") from None

    def call(self, method: str, path: str, *, json_body: dict | None = None, **options: Any) -> Any:
        """One request, tried again when the connection or the site hiccups. Every call made
        through here is safe to repeat."""
        if json_body is not None:
            options.update(body=json.dumps(json_body).encode(), kind="application/json")

        def once() -> Any:
            with self._open(method, path, **options) as response:
                try:
                    raw = response.read()
                except (OSError, http.client.HTTPException) as exc:
                    raise RemoteError(f"the connection to {self.url} dropped ({exc})") from None
            try:
                return json.loads(raw) if raw else None
            except ValueError:
                raise RemoteError(f"{self.url} did not answer like the band site") from None
        return _patiently(once)

    # what the site offers ----------------------------------------------------------------
    def me(self) -> str:
        return str(self.call("GET", "/me")["name"])

    def files(self) -> dict[tuple[str, str], tuple[str, int]]:
        """``{(ref, path): (sha256, size)}``. A name that could lead out of a song folder, or
        that this side would not accept, is left out: the answer decides where we write."""
        found = {}
        for item in self.call("GET", "/files")["files"]:
            ref, path = str(item["ref"]), str(item["path"])
            if valid_ref(ref) and path_problem(ref, path) is None and not is_scratch(path):
                found[ref, path] = (str(item["sha256"]), int(item["size"]))
        return found

    def put_kit(self, name: str, data: bytes) -> None:
        self.call("PUT", f"/kit/{name}", body=data, kind="application/octet-stream")

    def download(self, ref: str, path: str, sha: str, target: Path) -> None:
        def once() -> None:
            digest = hashlib.sha256()
            query = {"ref": ref, "path": path, "v": sha}
            with self._open("GET", "/file", query=query) as response, target.open("wb") as out:
                try:
                    while block := response.read(CHUNK):
                        digest.update(block)
                        out.write(block)
                except (TimeoutError, ConnectionError, http.client.HTTPException) as exc:
                    raise RemoteError(f"{path}: the connection dropped ({exc})") from None
            if digest.hexdigest() != sha:
                raise RemoteError(f"{path}: it did not arrive whole; run it again")
        _patiently(once)

    def upload(self, ref: str, path: str, source: Path | bytes, base_version: str | None) -> str:
        """Send one file; returns the site's sha256 of it."""
        size = len(source) if isinstance(source, bytes) else source.stat().st_size
        if isinstance(source, bytes) or size <= DIRECT_LIMIT:
            data = source if isinstance(source, bytes) else source.read_bytes()
            query = {"ref": ref, "path": path, "base_version": base_version}
            return self.call("PUT", "/file", query=query, body=data,
                             kind="application/octet-stream")["sha256"]
        job = self.call("POST", "/uploads", json_body={
            "ref": ref, "path": path, "size": size, "base_version": base_version})
        digest, step = hashlib.sha256(), int(job["chunk_size"])
        with source.open("rb") as handle:
            for number in range(-(-size // step)):
                block = handle.read(step)
                digest.update(block)
                self.call("PUT", f"/uploads/{job['id']}/chunks/{number}", body=block,
                          kind="application/octet-stream")
        done = self.call("POST", f"/uploads/{job['id']}/finish",
                         json_body={"sha256": digest.hexdigest()})
        return done["sha256"]


def _refused(exc: urllib.error.HTTPError) -> RemoteError:
    with contextlib.suppress(Exception):
        body = json.loads(exc.read(65536))
        code, message = str(body["error"]), str(body["message"])
        if exc.code == 401:
            message += " Make a new one on the site and run `rambass remote login`"
        return RemoteError(message, status=exc.code, code=code)
    return RemoteError(f"the site answered {exc.code}", status=exc.code)


def _patiently(once: Callable[[], Any]) -> Any:
    for attempt in range(RETRIES):
        try:
            return once()
        except RemoteError as exc:
            if attempt == RETRIES - 1 or not (exc.status in (0, 429) or exc.status >= 500):
                raise
            time.sleep(RETRY_WAIT * (attempt + 1))
    raise AssertionError("unreachable")


# ── what is here ─────────────────────────────────────────────────────────
def normalised(path: Path) -> bytes | None:
    """A text file's bytes with LF line ends, None for any other kind of file.

    Git hands the same yaml out with CRLF on Windows and LF on the server. Without this every
    checkout would look like an edit to every song."""
    return path.read_bytes().replace(b"\r\n", b"\n") if suffix(path.name) in TEXT else None


def file_sha(path: Path) -> str:
    if (text := normalised(path)) is not None:
        return hashlib.sha256(text).hexdigest()
    return _raw_sha(path)


def _raw_sha(path: Path) -> str:
    with path.open("rb") as handle:
        return _hash(handle)


def _hash(handle: BinaryIO) -> str:
    digest = hashlib.sha256()
    while block := handle.read(CHUNK):
        digest.update(block)
    return digest.hexdigest()


def local_path(project: Project, ref: str, path: str) -> Path:
    base = project.root if ref == PROJECT_REF else project.songs_dir.joinpath(*ref.split("/"))
    return base.joinpath(*path.split("/"))


def local_files(project: Project, media: bool) -> Iterator[tuple[str, str, Path]]:
    for path in sorted(project.setlists_dir.glob("*.yaml")):
        yield PROJECT_REF, f"setlists/{path.name}", path
    for directory in project.song_dirs():
        ref = f"{directory.parent.name}/{directory.name}"
        found = [directory.glob(top) for top in ("*", *(f"{s}/**/*" for s in SUBFOLDERS))]
        for path in sorted(p for group in found for p in group):
            name = path.relative_to(directory).as_posix()
            if (valid_ref(ref) and path_problem(ref, name) is None and not is_scratch(name)
                    and (media or suffix(name) not in MEDIA) and path.is_file()):
                yield ref, name, path


class State:
    """What both sides had the last time, plus a cache of local checksums."""

    def __init__(self, project: Project, url: str) -> None:
        self.path = project.root / STATE_FILE
        self.url = url
        self.files: dict[str, dict] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("url") == url:  # another site is another history
                self.files = dict(data["files"])
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProjectError(f"{self.path} is damaged. Move it away and run the command again: "
                               f"files that differ will then be listed as conflicts") from None

    def get(self, ref: str, path: str) -> dict:
        return self.files.get(f"{ref}/{path}", {})

    def sha(self, ref: str, path: str, file: Path) -> str:
        stat, known = file.stat(), self.get(ref, path)
        if (known.get("size"), known.get("mtime_ns")) == (stat.st_size, stat.st_mtime_ns):
            return known["local"]
        return file_sha(file)

    def agree(self, ref: str, path: str, file: Path, local: str, remote: str,
              stat: os.stat_result | None = None) -> None:
        stat = stat or file.stat()
        self.files[f"{ref}/{path}"] = {"local": local, "remote": remote, "size": stat.st_size,
                                       "mtime_ns": stat.st_mtime_ns}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"url": self.url, "files": self.files}, indent=1, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, self.path)


# ── comparing ────────────────────────────────────────────────────────────
@dataclass
class Item:
    ref: str
    path: str
    file: Path
    local: str | None
    remote: str | None
    size: int = 0
    why: str = ""
    #: The file as it was *before* its checksum was taken. Recorded with a stat from later, an
    #: edit made in between would look like the version both sides agreed on.
    stat: os.stat_result | None = None

    @property
    def name(self) -> str:
        return self.path if self.ref == PROJECT_REF else f"{self.ref}/{self.path}"


@dataclass
class Plan:
    pull: list[Item] = field(default_factory=list)
    push: list[Item] = field(default_factory=list)
    conflicts: list[Item] = field(default_factory=list)
    notes: list[Item] = field(default_factory=list)
    same: list[Item] = field(default_factory=list)


def compare(project: Project, state: State, remote: dict[tuple[str, str], tuple[str, int]], *,
            media: bool, only: set[str] | None = None) -> Plan:
    """Sort every file into what each side has to do. Touches nothing."""
    here = {(ref, path): file for ref, path, file in local_files(project, media)}
    there = {k: v for k, v in remote.items() if media or suffix(k[1]) not in MEDIA}
    plan = Plan()
    for ref, path in sorted({*here, *there}):
        if only is not None and ref not in only:
            continue
        file = here.get((ref, path))
        sha, size = there.get((ref, path), (None, 0))
        known = state.get(ref, path)
        before = file.stat() if file else None
        local = state.sha(ref, path, file) if file else None
        item = Item(ref, path, file or local_path(project, ref, path), local, sha,
                    size or (before.st_size if before else 0), stat=before)
        mine_moved = local != known.get("local")
        theirs_moved = sha != known.get("remote")
        if local is not None and (local == sha or (not known and _raw_sha(item.file) == sha)):
            plan.same.append(item)
        elif local is None:
            if known and not theirs_moved:
                item.why = "deleted here, still on the site"
                plan.notes.append(item)
            else:
                plan.pull.append(item)
        elif sha is None:
            if not known:
                plan.push.append(item)
            elif mine_moved:
                item.why = "removed on the site, changed here"
                plan.conflicts.append(item)
            else:
                item.why = "removed on the site, still here"
                plan.notes.append(item)
        elif not mine_moved and not theirs_moved:
            plan.same.append(item)
        elif not mine_moved:
            plan.pull.append(item)
        elif not theirs_moved:
            plan.push.append(item)
        else:
            item.why = "changed here and on the site" if known else "different here and on the site"
            plan.conflicts.append(item)
    return plan


def choose(plan: Plan, names: Iterable[str], side: str) -> None:
    """Settle conflicts the person has looked at: `side` is "pull" (take the site's) or "push"."""
    for name in names:
        wanted = name.replace("\\", "/").removeprefix("songs/")
        found = next((i for i in plan.conflicts if i.name == wanted), None)
        if found is None or (side == "pull" and found.remote is None):
            raise ProjectError(f"{name} is not in conflict; use the name the list shows")
        plan.conflicts.remove(found)
        getattr(plan, side).append(found)


# ── doing ────────────────────────────────────────────────────────────────
def pull(project: Project, client: Client, state: State, items: list[Item],
         say: Callable[[str], None]) -> list[Item]:
    """Bring the site's newer files here. Returns those that changed here in the meantime."""
    late = []
    for item in items:
        assert item.remote is not None
        folder = item.file.parent
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f".{uuid4().hex}.tmp"
        try:
            client.download(item.ref, item.path, item.remote, tmp)
            now = file_sha(item.file) if item.file.is_file() else None
            if now != item.local:  # saved while the download ran
                item.why = "changed here just now"
                late.append(item)
                continue
            if now is not None and now != state.get(item.ref, item.path).get("local"):
                _set_aside(project, item)
            os.replace(tmp, item.file)
        finally:
            tmp.unlink(missing_ok=True)
        before = item.file.stat()
        state.agree(item.ref, item.path, item.file, file_sha(item.file), item.remote, before)
        state.save()
        say(f"  got   {item.name}")
    return late


def _set_aside(project: Project, item: Item) -> None:
    """The person chose the site's version over edits that exist nowhere else: keep a copy."""
    kept = project.root / BACKUPS / time.strftime("%Y%m%d-%H%M%S") / item.name
    kept.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(item.file, kept)


def push(client: Client, state: State, items: list[Item],
         say: Callable[[str], None]) -> list[Item]:
    """Send newer local files to the site. Returns those the site refused as changed there."""
    late = []
    # A song the site does not know is made by its song.yaml, so those go first.
    for item in sorted(items, key=lambda i: (i.path != MANIFEST_NAME, i.name)):
        before = item.file.stat()
        text = normalised(item.file)
        try:
            remote = client.upload(item.ref, item.path, item.file if text is None else text,
                                   item.remote)
        except RemoteError as exc:
            if exc.code != "conflict":
                raise
            item.why = "changed on the site just now"
            late.append(item)
            continue
        # What was sent, with the stat from before: an edit made meanwhile shows up next time.
        state.agree(item.ref, item.path, item.file, remote, remote, before)
        state.save()
        say(f"  sent  {item.name}")
    return late


def record_same(state: State, plan: Plan) -> None:
    """Files that match without anybody copying them (a fresh clone) are agreed on too."""
    for item in plan.same:
        assert item.local is not None and item.remote is not None
        state.agree(item.ref, item.path, item.file, item.local, item.remote, item.stat)
    state.save()
