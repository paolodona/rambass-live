"""0003 jobs: work the site does itself or hands to the PC, and when the PC was last heard of.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = """
CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    ref TEXT NOT NULL,
    kind TEXT NOT NULL,
    place TEXT NOT NULL CHECK (place IN ('server','worker')),
    state TEXT NOT NULL CHECK (state IN ('waiting','running','done','failed','cancelled')),
    params TEXT NOT NULL,
    basis TEXT NOT NULL,
    progress REAL NOT NULL,
    message TEXT NOT NULL,
    author TEXT NOT NULL,
    again INTEGER NOT NULL,
    attempts INTEGER NOT NULL,
    worker TEXT,
    beat REAL NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX ix_jobs_song ON jobs (ref, kind);
CREATE UNIQUE INDEX ux_jobs_open ON jobs (ref, kind) WHERE state IN ('waiting','running');
CREATE TABLE workers (
    id TEXT PRIMARY KEY,
    kinds TEXT NOT NULL,
    seen REAL NOT NULL,
    last_seen_at TEXT NOT NULL
);
"""


def upgrade() -> None:
    for statement in TABLES.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("restore a backup instead")
