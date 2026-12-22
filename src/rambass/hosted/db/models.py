"""SQLModel tables of migration 0001. The migration is hand-written SQL and is the source of
truth for constraints; `tests/hosted/test_db.py` asserts the two agree on names.

Ids are `uuid4().hex` TEXT. Timestamps are ISO-8601 UTC TEXT.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlmodel import Field, SQLModel


def new_id() -> str:
    return uuid4().hex


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class User(SQLModel, table=True):
    __tablename__ = "users"
    id: str = Field(default_factory=new_id, primary_key=True)
    google_sub: str = Field(unique=True)
    email: str
    display_name: str | None = None
    created_at: str = Field(default_factory=now_iso)
    last_login_at: str | None = None

    @property
    def name(self) -> str:
        return self.display_name or self.email.partition("@")[0]


class OauthState(SQLModel, table=True):
    __tablename__ = "oauth_states"
    state_hash: str = Field(primary_key=True)
    code_verifier: str
    nonce: str
    return_to: str | None = None
    created_at: str = Field(default_factory=now_iso)
    expires_at: str


class AuthSession(SQLModel, table=True):
    """A signed-in browser, or a token the admin made for the command line."""

    __tablename__ = "auth_sessions"
    id: str = Field(default_factory=new_id, primary_key=True)
    user_id: str = Field(foreign_key="users.id")
    kind: str  # browser | cli
    label: str | None = None
    token_hash: str = Field(unique=True)
    created_at: str = Field(default_factory=now_iso)
    last_seen_at: str | None = None
    expires_at: str
    revoked_at: str | None = None


class FileVersion(SQLModel, table=True):
    """One write (or removal) of one file. For a removal, `sha256` and `size` are those of
    the content that was removed, so it can be put back."""

    __tablename__ = "file_versions"
    id: str = Field(default_factory=new_id, primary_key=True)
    seq: int  # order of writes; set by the store
    ref: str
    path: str
    sha256: str
    size: int
    author: str
    source: str  # site | drive | cli | job
    note: str = ""
    created_at: str = Field(default_factory=now_iso)
    removed: bool = False
    restorable: bool = True


class FileHash(SQLModel, table=True):
    """The sha256 of a file on disk, good for as long as its size and mtime hold."""

    __tablename__ = "file_hashes"
    ref: str = Field(primary_key=True)
    path: str = Field(primary_key=True)
    size: int
    mtime_ns: int
    sha256: str


class Approval(SQLModel, table=True):
    __tablename__ = "approvals"
    ref: str = Field(primary_key=True)
    piece: str = Field(primary_key=True)
    fingerprint: str
    user_id: str = Field(foreign_key="users.id")
    created_at: str = Field(default_factory=now_iso)


class Claim(SQLModel, table=True):
    __tablename__ = "claims"
    ref: str = Field(primary_key=True)
    piece: str = Field(primary_key=True)
    user_id: str = Field(foreign_key="users.id")
    created_at: str = Field(default_factory=now_iso)


class Comment(SQLModel, table=True):
    __tablename__ = "comments"
    id: str = Field(default_factory=new_id, primary_key=True)
    ref: str
    piece: str
    user_id: str = Field(foreign_key="users.id")
    text: str
    created_at: str = Field(default_factory=now_iso)


class Upload(SQLModel, table=True):
    """A chunked upload in progress; its bytes are in `uploads/<id>/`."""

    __tablename__ = "uploads"
    id: str = Field(default_factory=new_id, primary_key=True)
    ref: str
    path: str
    size: int
    chunk_size: int
    base_version: str | None = None
    user_id: str = Field(foreign_key="users.id")
    source: str
    note: str = ""
    created_at: str = Field(default_factory=now_iso)


class Job(SQLModel, table=True):
    """Something being made for a song (migration 0003). The rules are in `hosted/jobs.py`."""

    __tablename__ = "jobs"
    id: str = Field(default_factory=new_id, primary_key=True)
    ref: str
    kind: str
    place: str  # server | worker
    state: str = "waiting"  # waiting | running | done | failed | cancelled
    params: str = "{}"  # JSON
    basis: str = "{}"  # JSON: the versions it is being made from
    progress: float = 0
    message: str = ""
    author: str
    again: bool = False  # asked for once more, with something changed, while it ran
    attempts: int = 0
    worker: str | None = None
    beat: float = 0  # time.time() of the worker's last sign of life
    created_at: str = Field(default_factory=now_iso)
    started_at: str | None = None
    finished_at: str | None = None


class Worker(SQLModel, table=True):
    """A PC that has asked for work, and what it can do."""

    __tablename__ = "workers"
    id: str = Field(primary_key=True)
    kinds: str = "{}"  # JSON: {kind: "" or why it cannot}
    seen: float = 0
    last_seen_at: str = Field(default_factory=now_iso)
