"""Development only: the hosted site on this machine, with a COPY of this repo's songs.

    .venv/Scripts/python scripts/dev_live.py [--port 8765] [--data DIR] [--max-mb 2]

Open http://127.0.0.1:8765/dev/as/admin (or member, or stranger) to be signed in at once, or
press "Sign in with Google" and choose there. That page stands in for Google; everything after
it is the site's own sign-in. Nothing here talks to Google, Drive or the real site.

The songs are copied into a data folder: all the text and MIDI, and audio, video and pictures up
to `--max-mb`. The originals are only read. Without `--data` the folder is temporary and goes when
the server stops; with it, what is already there is used as it is.

The way in without Google is these few routes in this file. The site's own code knows nothing of
them, the Docker image does not contain `scripts/`, and this refuses to run with
LIVE_ENV=production or for anything but this very machine.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
from html import escape
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from rambass.hosted.app import create_app
from rambass.hosted.auth.google import GoogleOidc
from rambass.hosted.settings import Settings
from rambass.songfiles import MEDIA, SETLIST, is_scratch, path_problem, suffix, valid_ref

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
CLIENT_ID = "dev.apps.googleusercontent.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEOPLE = {
    "admin": ("admin@example.com", "Ada Admin"),
    "member": ("member@example.com", "Max Member"),
    "stranger": ("stranger@example.com", "Not On The List"),
}


# ── the songs ────────────────────────────────────────────────────────────
def copy_songs(source: Path, data: Path, max_bytes: int) -> int:
    """Copy the songs and setlists of `source` to `data/project`. Returns how many files."""
    source, data = source.resolve(), data.resolve()
    if data == source or data in source.parents or source in data.parents:
        sys.exit(f"{data} is in or around the repo. Choose a folder somewhere else.")
    count = 0
    for path in sorted((source / "songs").glob("*/*/**/*")):
        album, folder, *rest = path.relative_to(source / "songs").parts
        ref, name = f"{album}/{folder}", "/".join(rest)
        if (not rest or not path.is_file() or not valid_ref(ref) or is_scratch(name)
                or path_problem(ref, name)):
            continue
        if suffix(name) in MEDIA and path.stat().st_size > max_bytes:
            continue
        count += _copy(path, data / "project" / "songs" / album / folder / name)
    for path in sorted((source / "setlists").glob("*.yaml")):
        if SETLIST.fullmatch(f"setlists/{path.name}"):
            count += _copy(path, data / "project" / "setlists" / path.name)
    return count


def _copy(source: Path, target: Path) -> int:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)  # copy2 keeps the times, which some of the warnings compare
    return 1


# ── standing in for Google ───────────────────────────────────────────────
class PretendGoogle(GoogleOidc):
    """The site's own sign-in with Google's two ends replaced: a page to choose who you are,
    and a token endpoint that signs with a key made when this started."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings, keys=lambda _token: KEY.public_key(),
                         http=httpx.Client(transport=httpx.MockTransport(self._token)))
        self.nonces: dict[str, str] = {}

    def start(self, *args, **kwargs) -> tuple[str, str]:
        url, state = super().start(*args, **kwargs)
        asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.nonces[state] = asked["nonce"]
        return f"/dev/google?{urlencode({'state': state})}", state

    def _token(self, request: httpx.Request) -> httpx.Response:
        who, _, state = parse_qs(request.content.decode())["code"][0].partition(".")
        email, name = PEOPLE[who]
        now = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": f"dev-{who}",
                  "email": email, "email_verified": True, "name": name,
                  "nonce": self.nonces.pop(state, ""), "iat": now, "exp": now + 3600}
        return httpx.Response(200, json={"id_token": jwt.encode(claims, KEY, "RS256")})


def callback(who: str, state: str) -> str:
    return "/api/v1/auth/google/callback?" + urlencode({"code": f"{who}.{state}", "state": state})


def build(data: Path, port: int):
    """The real app on `data`, plus the way in. Nobody else may use it: see `only_here`."""
    if os.environ.get("LIVE_ENV", "").strip().lower() == "production":
        sys.exit("This is for development only, and LIVE_ENV says production.")
    base = f"http://{HOST}:{port}"
    settings = Settings(
        _env_file=None, env="development", data_dir=data, web_dir=ROOT / "web",
        repo_config_dir=ROOT / "config", public_url=base, google_client_id=CLIENT_ID,
        google_client_secret="pretend", git_ref="dev", host=HOST, port=port,
        allowed_emails=",".join(PEOPLE[who][0] for who in ("admin", "member")),
        admin_email=PEOPLE["admin"][0])
    app = create_app(settings, oidc=PretendGoogle(settings))

    def only_here(request: Request) -> None:
        if request.url.hostname not in (HOST, "localhost"):
            raise HTTPException(404)

    @app.get("/dev/google", include_in_schema=False)
    def choose(request: Request, state: str) -> HTMLResponse:
        only_here(request)
        links = "".join(
            f'<p><a class="btn" data-who="{who}" href="{escape(callback(who, state))}">'
            f"{escape(name)}, {who}</a></p>" for who, (_email, name) in PEOPLE.items())
        return HTMLResponse('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta '
                            'name="viewport" content="width=device-width"><title>Who are you?'
                            '</title><link rel="stylesheet" href="/web/styles.css"></head><body '
                            'class="signin"><main><h1>Who are you?</h1><p>This page stands in for '
                            f"Google on this computer only.</p>{links}</main></body></html>")

    @app.get("/dev/as/{who}", include_in_schema=False)
    def sign_in_as(request: Request, who: str) -> RedirectResponse:
        only_here(request)
        if who not in PEOPLE:
            raise HTTPException(404)
        from rambass.hosted.routers.auth import google_callback
        with Session(app.state.engine, expire_on_commit=False) as db:
            _url, state = app.state.oidc.start(db, base + "/api/v1/auth/google/callback")
            # The state cookie is what a browser would have by now.
            request.cookies["live_signin"] = state
            return google_callback(request, db, code=f"{who}.{state}", state=state)

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="The hosted site on this machine, on a copy.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", type=Path, help="keep the data here instead of a temp folder")
    parser.add_argument("--max-mb", type=float, default=2,
                        help="copy audio, video and pictures up to this size (default 2)")
    args = parser.parse_args()
    made = None if args.data else Path(tempfile.mkdtemp(prefix="rambass-live-"))
    data = made or args.data
    try:
        if (data / "project" / "songs").is_dir():
            print(f"Using what is in {data}")
        else:
            count = copy_songs(ROOT, data, int(args.max_mb * 1024 * 1024))
            print(f"Copied {count} files to {data}")
        app = build(data, args.port)
        for who in PEOPLE:
            print(f"  {who:9} http://{HOST}:{args.port}/dev/as/{who}")
        print("READY", flush=True)
        uvicorn.run(app, host=HOST, port=args.port, workers=1, log_level="warning")
    finally:
        if made:
            shutil.rmtree(made, ignore_errors=True)


if __name__ == "__main__":
    main()
