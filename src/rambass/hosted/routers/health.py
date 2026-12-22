"""`GET /health`: public. 200 whenever the process is up; `ok` is the verdict the deploy waits
for, `problems` is plain text and never says anything private."""

from __future__ import annotations

import os
import shutil

from fastapi import APIRouter, Request
from sqlalchemy import text

from ...audio import AudioError, ffmpeg_path

router = APIRouter(tags=["health"])
LOW_DISK = 1024**3


@router.get("/health")
def health(request: Request) -> dict:
    state = request.app.state
    broken, notes = [], []
    try:
        ffmpeg_path()
    except AudioError:
        broken.append("ffmpeg is missing: nothing can be prepared for listening.")
    try:
        with state.engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM users LIMIT 1"))
    except Exception:  # noqa: BLE001 -- whatever it is, the answer is the same
        broken.append("The database does not answer.")
    if not os.access(state.store.root, os.W_OK):
        broken.append("The data folder cannot be written.")
    elif shutil.disk_usage(state.store.root).free < LOW_DISK:
        notes.append("The disk is almost full.")
    if not state.settings.sign_in_ready:
        notes.append("Sign-in is not set up yet.")
    elif not state.settings.allowlist:
        notes.append("Nobody is on the list of people who may sign in.")
    body: dict = {"ok": not broken, "git_ref": state.settings.git_ref}
    if broken or notes:
        body["problems"] = broken + notes
    return body
