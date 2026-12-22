"""What the hosted tests share besides fixtures (those are in conftest.py)."""

from __future__ import annotations

import base64
import hashlib
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from rambass.hosted.auth.google import COOKIE_NAME, TOKEN_URL, open_session
from rambass.hosted.db.models import User
from rambass.manifest import STAGES, Song, save_song

CLIENT_ID = "live-test.apps.googleusercontent.com"
PUBLIC_URL = "https://live.test"
ADMIN = "a@example.com"
MEMBER = "b@example.com"
STRANGER = "x@example.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
MANLIO = "tutti-in-fila/09-manlio"
SUPERMAN = "diversamente-giovani/10-superman"
TONNO = "tutti-in-fila/07-tonno"
CUT = "tutti-in-fila/10-solero"


class FakeGoogle:
    """Answers the token endpoint with an ID token; checks PKCE like Google does."""

    def __init__(self) -> None:
        self.email: str | None = "A@Example.com"
        self.sub = "google-sub-1"
        self.email_verified = True
        self.nonce_override: str | None = None
        self.signer = KEY
        self.audience = CLIENT_ID
        self.expires_in = 3600
        self.challenge = self.nonce = ""

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == TOKEN_URL
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        digest = hashlib.sha256(form["code_verifier"].encode()).digest()
        if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != self.challenge:
            return httpx.Response(400, json={"error": "invalid_grant"})
        now = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": self.audience, "sub": self.sub,
                  "email": self.email, "email_verified": self.email_verified, "name": "Ada L",
                  "nonce": self.nonce_override or self.nonce, "iat": now,
                  "exp": now + self.expires_in}
        return httpx.Response(200, json={"id_token": jwt.encode(claims, self.signer, "RS256")})

    def start(self, client: TestClient, **params: str) -> str:
        response = client.get("/api/v1/auth/google/start", params=params)
        assert response.status_code == 302
        query = {k: v[0] for k, v in parse_qs(urlparse(response.headers["location"]).query).items()}
        self.challenge, self.nonce = query["code_challenge"], query["nonce"]
        return query["state"]

    def sign_in(self, client: TestClient, **params: str) -> httpx.Response:
        state = self.start(client, **params)
        return client.get("/api/v1/auth/google/callback", params={"code": "c", "state": state})


def add_song(data_dir: Path, ref: str, **fields) -> Path:
    album, folder = ref.split("/")
    directory = data_dir / "project" / "songs" / album / folder
    values = {"slug": folder[3:], "title": folder[3:].title(), "album": album,
              "track": int(folder[:2]), "status": dict.fromkeys(STAGES, "todo"), **fields}
    save_song(Song(directory=directory, **values), directory)
    return directory


def login(client: TestClient, email: str = ADMIN, name: str | None = None) -> TestClient:
    """Sign `client` in as `email` without the round trip."""
    with Session(client.app.state.engine) as db:
        user = db.exec(select(User).where(User.email == email)).first()
        if user is None:
            user = User(google_sub=f"sub-{email}", email=email,
                        display_name=name or email[0].upper())
            db.add(user)
            db.flush()
        token, _row = open_session(db, user.id)
        db.commit()
    client.cookies.set(COOKIE_NAME, token, domain="live.test")
    return client
