"""0002 drive: what the Google Drive sync remembers. No token, key or upload address.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = """
CREATE TABLE drive_files (
    id TEXT PRIMARY KEY,
    ref TEXT NOT NULL,
    path TEXT NOT NULL,
    folder TEXT NOT NULL,
    name TEXT NOT NULL,
    file_id TEXT,
    ours INTEGER NOT NULL,
    creating INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN
        ('waiting','synced','failed','conflict','missing','left','removed')),
    code TEXT,
    action TEXT,
    synced_sha TEXT,
    synced_md5 TEXT,
    sending_md5 TEXT,
    remote_id TEXT,
    remote_md5 TEXT,
    conflict_sha TEXT,
    remote_author TEXT,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    attempts INTEGER NOT NULL,
    next_try REAL NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (ref, path)
);
CREATE INDEX ix_drive_files_file_id ON drive_files (file_id);
CREATE TABLE drive_folders (
    folder_id TEXT PRIMARY KEY,
    key TEXT NOT NULL,
    name TEXT NOT NULL,
    parent_id TEXT,
    ours INTEGER NOT NULL,
    made INTEGER NOT NULL
);
CREATE INDEX ix_drive_folders_key ON drive_folders (key);
CREATE UNIQUE INDEX ux_drive_folders_ours ON drive_folders (key) WHERE ours = 1;
CREATE TABLE drive_seen (
    file_id TEXT PRIMARY KEY,
    folder TEXT NOT NULL,
    name TEXT NOT NULL,
    reason TEXT NOT NULL CHECK (reason IN
        ('inbox','google_doc','duplicate','superseded','unplaced')),
    md5 TEXT,
    size INTEGER NOT NULL,
    author TEXT,
    modified_at TEXT,
    state TEXT NOT NULL CHECK (state IN ('new','copying','done','failed')),
    code TEXT,
    ref TEXT,
    path TEXT,
    base_version TEXT,
    asked_by TEXT
);
CREATE INDEX ix_drive_seen_folder ON drive_seen (folder);
CREATE TABLE drive_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE drive_oauth_states (
    state_hash TEXT PRIMARY KEY,
    session_hash TEXT NOT NULL,
    code_verifier TEXT NOT NULL,
    expires_at REAL NOT NULL
);
"""


def upgrade() -> None:
    for statement in TABLES.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("restore a backup instead")
