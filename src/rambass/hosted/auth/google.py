"""Sign in with Google: OpenID Connect authorization-code flow with PKCE, state and nonce.

Adapted from guitar-practice (`woodshed.hosted.auth.google`). The differences: only the
people on `LIVE_ALLOWED_EMAILS` get in, and the state is also tied to the browser that began
(a short-lived cookie), so a sign-in link made by somebody else cannot be finished here.

State, PKCE verifier and nonce live ten minutes in `oauth_states`. Google's ID token is
checked against its JWKS (signature, issuer, audience, expiry, nonce) and its email must be
verified. The site then sets its own opaque cookie; only a sha256 of it is stored, and no
Google token is kept.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy import text
from sqlmodel import Session, col, delete, select

from ..db.models import AuthSession, OauthState, User
from ..settings import Settings

COOKIE_NAME = "live_session"
STATE_COOKIE = "live_signin"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
STATE_MINUTES = 10
#: Anybody may begin to sign in, and each beginning is a row; the oldest make room.
MAX_STATES = 1000
BROWSER_DAYS = 30
CLI_DAYS = 365
# Sliding expiry is pushed forward at most this often, not on every request.
SLIDE_EVERY = timedelta(hours=1)
# Browsers cap cookie lifetimes at 400 days; the server-side expiry is the one that slides.
COOKIE_MAX_AGE = 400 * 24 * 3600

_RETURN_TO = re.compile(r"/(?!/)[\w\-/]*")

# The key that signed an ID token (PyJWKClient in production; a local key in tests).
KeyResolver = Callable[[str], Any]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def hash_token(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def safe_return_to(value: str | None) -> str:
    """The only redirect parameter in the site: a local absolute path, else `/`."""
    return value if value and _RETURN_TO.fullmatch(value) else "/"


class SignInError(Exception):
    """The sign-in could not be completed. The text is for the log; the page stays generic."""

    def __init__(self, reason: str, *, not_allowed: bool = False) -> None:
        super().__init__(reason)
        self.not_allowed = not_allowed


@dataclass
class GoogleUser:
    subject: str
    email: str
    name: str | None = None
    return_to: str = "/"


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _jwks_resolver() -> KeyResolver:
    client = jwt.PyJWKClient(JWKS_URL, cache_keys=True, timeout=10)
    return lambda token: client.get_signing_key_from_jwt(token).key


class GoogleOidc:
    """The two halves of the redirect flow. `http` and `keys` are injectable for tests."""

    def __init__(self, settings: Settings, *, http: httpx.Client | None = None,
                 keys: KeyResolver | None = None) -> None:
        self.settings = settings
        self.http = http or httpx.Client(timeout=15)
        self.keys = keys or _jwks_resolver()

    def start(self, db: Session, redirect_uri: str, return_to: str | None = None,
              now: datetime | None = None) -> tuple[str, str]:
        """Store a fresh state/verifier/nonce; returns Google's URL and the state."""
        now = now or utcnow()
        db.exec(delete(OauthState).where(col(OauthState.expires_at) < iso(now)))
        state, verifier, nonce = (secrets.token_urlsafe(32) for _ in range(3))
        db.add(OauthState(state_hash=hash_token(state), code_verifier=verifier, nonce=nonce,
                          return_to=safe_return_to(return_to), created_at=iso(now),
                          expires_at=iso(now + timedelta(minutes=STATE_MINUTES))))
        db.flush()
        db.exec(delete(OauthState).where(col(OauthState.state_hash).in_(
            select(OauthState.state_hash).order_by(
                col(OauthState.created_at).desc(), text("rowid DESC")
            ).offset(MAX_STATES))))
        db.commit()
        query = {
            "client_id": self.settings.google_client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": _pkce_challenge(verifier),
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return f"{AUTH_URL}?{urlencode(query)}", state

    def finish(self, db: Session, code: str, state: str, redirect_uri: str,
               now: datetime | None = None) -> GoogleUser:
        """Check the state, exchange the code, verify the ID token and its email."""
        now = now or utcnow()
        row = db.get(OauthState, hash_token(state)) if state else None
        if row is None:
            raise SignInError("unknown or reused state")
        verifier, nonce, expires_at = row.code_verifier, row.nonce, row.expires_at
        return_to = safe_return_to(row.return_to)
        db.delete(row)  # one use only
        db.commit()
        if expires_at <= iso(now):
            raise SignInError("state expired")
        try:
            response = self.http.post(TOKEN_URL, data={
                "code": code,
                "client_id": self.settings.google_client_id,
                "client_secret": self.settings.google_client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            })
        except httpx.HTTPError as exc:
            raise SignInError(f"token endpoint unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise SignInError(f"token exchange failed ({response.status_code})")
        id_token = response.json().get("id_token")
        if not isinstance(id_token, str):
            raise SignInError("no id_token in the token response")
        try:
            claims = jwt.decode(
                id_token, self.keys(id_token), algorithms=["RS256"],
                audience=self.settings.google_client_id, issuer=ISSUERS,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]}, leeway=60)
        except jwt.PyJWTError as exc:
            raise SignInError(f"invalid id_token: {exc}") from exc
        if claims.get("nonce") != nonce:
            raise SignInError("nonce mismatch")
        email = str(claims.get("email") or "").strip().lower()
        if not email or claims.get("email_verified") is not True:
            raise SignInError("email missing or not verified", not_allowed=True)
        name = claims.get("name")
        return GoogleUser(subject=str(claims["sub"]), email=email, return_to=return_to,
                          name=(name.strip() or None) if isinstance(name, str) else None)


def open_session(db: Session, user_id: str, *, kind: str = "browser", label: str | None = None,
                 now: datetime | None = None) -> tuple[str, AuthSession]:
    """Store a session; returns its opaque token (only the sha256 is kept) and the row."""
    now = now or utcnow()
    token = secrets.token_urlsafe(32)
    days = BROWSER_DAYS if kind == "browser" else CLI_DAYS
    row = AuthSession(user_id=user_id, kind=kind, label=label, token_hash=hash_token(token),
                      created_at=iso(now), last_seen_at=iso(now),
                      expires_at=iso(now + timedelta(days=days)))
    db.add(row)
    return token, row


def sign_in(db: Session, user: GoogleUser, settings: Settings, now: datetime | None = None) -> str:
    """Find or create the person, open a browser session; returns the cookie token."""
    if not settings.is_allowed(user.email):
        raise SignInError("this account is not on the list", not_allowed=True)
    now = now or utcnow()
    row = db.exec(select(User).where(User.google_sub == user.subject)).first()
    if row is None:
        row = User(google_sub=user.subject, email=user.email, created_at=iso(now))
    row.email = user.email
    if user.name:
        row.display_name = user.name
    row.last_login_at = iso(now)
    db.add(row)
    db.flush()
    token, _session = open_session(db, row.id, now=now)
    db.commit()
    return token


def find_session(db: Session, token: str | None, kind: str,
                 now: datetime | None = None) -> AuthSession | None:
    """The live session of that kind for `token`, its expiry slid forward (at most hourly)."""
    if not token:
        return None
    now = now or utcnow()
    row = db.exec(select(AuthSession).where(AuthSession.token_hash == hash_token(token))).first()
    if row is None or row.kind != kind or row.revoked_at is not None:
        return None
    if row.expires_at <= iso(now):
        db.delete(row)
        db.commit()
        return None
    if now - parse_iso(row.last_seen_at or row.created_at) >= SLIDE_EVERY:
        days = BROWSER_DAYS if kind == "browser" else CLI_DAYS
        row.last_seen_at = iso(now)
        row.expires_at = iso(now + timedelta(days=days))
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def sign_out(db: Session, token: str | None) -> None:
    if token:
        db.exec(delete(AuthSession).where(col(AuthSession.token_hash) == hash_token(token)))
        db.commit()
