"""What the sync remembers. Migration ``0002`` is the source of truth for the tables.

No token, key or upload address is ever stored here: those are in ``secrets/``.
"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def new_id() -> str:
    return uuid4().hex


class DriveFile(SQLModel, table=True):
    """One song file and its partner in Drive."""

    __tablename__ = "drive_files"
    __table_args__ = (UniqueConstraint("ref", "path"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    ref: str
    path: str
    folder: str                      # key of the Drive folder, e.g. "song:a/b/Audio"
    name: str                        # its name in Drive
    file_id: str | None = Field(default=None, index=True)
    ours: int = 1                    # 1: the app made it, so the app may write to it
    creating: int = 0                # file_id is reserved but may not exist yet
    state: str = "waiting"           # waiting synced failed conflict missing left removed
    code: str | None = None          # why it is not synced
    action: str | None = None        # what a person asked for, not done yet
    synced_sha: str | None = None    # both sides at the last sync
    synced_md5: str | None = None
    sending_md5: str | None = None   # content on its way up, in case the answer is lost
    remote_id: str | None = None     # the Drive file a conflict or a replacement is about
    remote_md5: str | None = None
    conflict_sha: str | None = None  # the site's version when the conflict was shown
    remote_author: str | None = None
    size: int = 0
    mtime_ns: int = 0
    attempts: int = 0
    next_try: float = 0
    updated_at: str = ""


class DriveFolder(SQLModel, table=True):
    __tablename__ = "drive_folders"
    folder_id: str = Field(primary_key=True)
    key: str = Field(index=True)
    name: str
    parent_id: str | None = None
    ours: int = 1
    made: int = 1                    # 0: id reserved, folder may not exist yet


class DriveSeen(SQLModel, table=True):
    """A Drive file that is not paired with a song file: Inbox, or left alone for a reason."""

    __tablename__ = "drive_seen"
    file_id: str = Field(primary_key=True)
    folder: str = Field(index=True)
    name: str
    reason: str                      # inbox google_doc duplicate superseded unplaced
    md5: str | None = None
    size: int = 0
    author: str | None = None
    modified_at: str | None = None
    state: str = "new"               # Inbox: new copying done failed
    code: str | None = None
    ref: str | None = None
    path: str | None = None
    base_version: str | None = None
    asked_by: str | None = None


class DriveState(SQLModel, table=True):
    __tablename__ = "drive_state"
    key: str = Field(primary_key=True)
    value: str = ""


class DriveOauthState(SQLModel, table=True):
    """Ten minutes of memory between leaving for Google and coming back."""

    __tablename__ = "drive_oauth_states"
    state_hash: str = Field(primary_key=True)
    session_hash: str
    code_verifier: str
    expires_at: float
