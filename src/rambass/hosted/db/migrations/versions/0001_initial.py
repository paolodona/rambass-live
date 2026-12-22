"""0001 initial: people, sessions, file history, approvals, claims, comments, uploads.
Raw SQL: a migration is frozen, models.py is not.

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = """
CREATE TABLE users (
    id TEXT PRIMARY KEY,
    google_sub TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL,
    display_name TEXT,
    created_at TEXT NOT NULL,
    last_login_at TEXT
);
CREATE TABLE oauth_states (
    state_hash TEXT PRIMARY KEY,
    code_verifier TEXT NOT NULL,
    nonce TEXT NOT NULL,
    return_to TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE auth_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL CHECK (kind IN ('browser','cli')),
    label TEXT,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    last_seen_at TEXT,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE file_versions (
    id TEXT PRIMARY KEY,
    seq INTEGER NOT NULL UNIQUE,
    ref TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    author TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('site','drive','cli','job')),
    note TEXT NOT NULL,
    created_at TEXT NOT NULL,
    removed INTEGER NOT NULL,
    restorable INTEGER NOT NULL
);
CREATE INDEX ix_file_versions_file ON file_versions (ref, path, seq);
CREATE TABLE file_hashes (
    ref TEXT NOT NULL,
    path TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    PRIMARY KEY (ref, path)
);
CREATE TABLE approvals (
    ref TEXT NOT NULL,
    piece TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (ref, piece)
);
CREATE TABLE claims (
    ref TEXT NOT NULL,
    piece TEXT NOT NULL,
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (ref, piece)
);
CREATE TABLE comments (
    id TEXT PRIMARY KEY,
    ref TEXT NOT NULL,
    piece TEXT NOT NULL,
    user_id TEXT NOT NULL REFERENCES users(id),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX ix_comments_song ON comments (ref, created_at);
CREATE TABLE uploads (
    id TEXT PRIMARY KEY,
    ref TEXT NOT NULL,
    path TEXT NOT NULL,
    size INTEGER NOT NULL,
    chunk_size INTEGER NOT NULL,
    base_version TEXT,
    user_id TEXT NOT NULL REFERENCES users(id),
    source TEXT NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def upgrade() -> None:
    for statement in TABLES.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("the first migration is never undone")
