"""Connecting Drive: a second trip to Google, apart from signing in.

It asks for ``drive.file`` and nothing else, which lets the site touch only files it made
itself. The answer counts only for the admin, in the browser session that started it.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from typing import TYPE_CHECKING
from urllib.parse import urlencode

from sqlmodel import Session, col, delete

from .client import SCOPE_FILE, WRITER, AdminTokens, DriveError, token_request
from .models import DriveOauthState
from .secrets import TOKEN, Secrets

if TYPE_CHECKING:
    from .engine import DriveSync

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
CALLBACK_PATH = "/api/v1/drive/oauth/callback"
STATE_SECONDS = 600


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def start(sync: DriveSync, session_token: str, redirect_uri: str) -> str:
    """Google's address for the admin's browser."""
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    now = sync.clock()
    with Session(sync.engine) as db:
        db.exec(delete(DriveOauthState).where(  # type: ignore[call-overload]
            col(DriveOauthState.expires_at) < now))
        db.add(DriveOauthState(state_hash=_hash(state), session_hash=_hash(session_token),
                               code_verifier=verifier, expires_at=now + STATE_SECONDS))
        db.commit()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return f"{AUTH_URL}?" + urlencode({
        "client_id": sync.settings.google_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE_FILE,
        "access_type": "offline",
        "prompt": "consent select_account",  # without consent there is no lasting token
        "state": state,
        "code_challenge": challenge.rstrip(b"=").decode(),
        "code_challenge_method": "S256",
    })


def finish(sync: DriveSync, session_token: str, code: str, state: str, redirect_uri: str) -> str:
    """Swap the code for a token and keep it. Returns ``connected`` or what went wrong."""
    with Session(sync.engine) as db:
        row = db.get(DriveOauthState, _hash(state)) if state else None
        if row is None:
            return "expired"
        verifier, session_hash, until = row.code_verifier, row.session_hash, row.expires_at
        db.delete(row)  # one use only
        db.commit()
    if until <= sync.clock() or not secrets.compare_digest(session_hash, _hash(session_token)):
        return "expired"
    try:
        data = token_request(sync.http, {
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
            "client_id": sync.settings.google_client_id,
            "client_secret": sync.settings.google_client_secret, "code_verifier": verifier,
        }, WRITER)
    except DriveError:
        return "google"
    # On Google's page a person can leave a permission unticked and still press Continue.
    if SCOPE_FILE not in str(data.get("scope") or "").split():
        return "no_scope"
    refresh, access = data.get("refresh_token"), data.get("access_token")
    if not isinstance(refresh, str) or not refresh or not isinstance(access, str) or not access:
        return "no_refresh"

    client = sync.make_client(_OneToken(sync, access))
    try:
        about = client.about()
        root = sync.root_id
        found = client.get(root) if root else None
    except DriveError as exc:
        return "api_off" if exc.code == "api_off" else "google"
    email = str((about.get("user") or {}).get("emailAddress") or "")
    # drive.file is per account: another account would not see the folder the site made.
    if root and found is None and email.casefold() != sync.get("folder_account").casefold():
        return "wrong_account"
    sync.secrets.write(TOKEN, {"refresh_token": refresh, "scope": SCOPE_FILE})
    sync.put("folder_account", email)
    sync.remember_account(about)
    if root and found is None:  # the right account, and the folder is gone for good
        sync.forget_root()
    sync.check_now()
    return "connected"


class _OneToken(AdminTokens):
    """The access token that came with the code, before anything is stored."""

    def __init__(self, sync: DriveSync, access: str) -> None:
        super().__init__(sync.http, Secrets(sync.secrets.folder), "", "")
        self._access = access

    def access(self) -> str:
        return self._access
