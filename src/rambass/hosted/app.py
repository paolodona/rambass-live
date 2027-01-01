"""`create_app(settings)`: the application factory (docs/hosted.md)."""

from __future__ import annotations

import contextlib
import importlib
import logging
import shutil
import threading
from pathlib import Path
from types import ModuleType

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlalchemy import Engine
from sqlmodel import Session

from ..kitsamples import MANIFEST
from . import player, set_json, token_page
from .auth.google import GoogleOidc
from .db.session import make_engine, migrate
from .deps import Db, optional_user, require_same_origin
from .errors import install_error_handlers
from .jobs import Jobs
from .limits import BodyLimit
from .peaks import Peaks
from .previews import Encoder, Previews, encode_m4a
from .room import Room
from .routers import ROUTERS
from .settings import Settings
from .static import ShellStatic
from .store import Store
from .uploads import Uploads

log = logging.getLogger("live.app")

# src/rambass/hosted/app.py -> the repo root is three levels up from this directory.
REPO = Path(__file__).resolve().parents[3]
NO_STORE = {"Cache-Control": "no-store"}
PAGE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; "
        # The GX-100 Bridge on the visitor's own computer, and nothing else outside the site.
        "connect-src 'self' ws://127.0.0.1:8137; "
        "frame-ancestors 'none'"),
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Strict-Transport-Security": "max-age=31536000",
}

NOT_SET_UP = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ramba S.S. live</title><link rel="stylesheet" href="/web/styles.css"></head>
<body class="signin"><main><h1>Ramba S.S. live</h1>
<p>Sign-in is not set up yet.</p>
<p>The site is running, but it cannot talk to Google until Paolo adds the sign-in keys.</p>
</main></body></html>"""


def prepare_project(data_dir: Path, config_from: Path) -> Path:
    """Make `project/` the root of a song project. `songs/` and `setlists/` are the master copy and
    are only ever created, never filled or changed here; `config/` comes from the image."""
    root = data_dir / "project"
    for name in ("songs", "setlists"):
        (root / name).mkdir(parents=True, exist_ok=True)
    marker = root / "pyproject.toml"
    if not marker.exists():
        marker.write_text('[project]\nname = "rambass-live-data"\n', encoding="utf-8")
    config = root / "config"
    if config_from.is_dir() and config_from.resolve() != config.resolve():
        fresh = root / ".config-new"
        shutil.rmtree(fresh, ignore_errors=True)
        shutil.copytree(config_from, fresh)
        shutil.rmtree(config, ignore_errors=True)
        fresh.replace(config)
    return root


def _drive() -> ModuleType | None:
    try:
        module = importlib.import_module("rambass.hosted.drive")
    except ModuleNotFoundError as exc:
        if exc.name != "rambass.hosted.drive":
            raise
        return None
    return module if hasattr(module, "router") else None


def create_app(settings: Settings | None = None, *, engine: Engine | None = None,
               oidc: GoogleOidc | None = None, encode: Encoder = encode_m4a,
               drive: ModuleType | None | bool = True) -> FastAPI:
    """`engine`, `oidc` and `encode` are injectable for tests; `drive=False` leaves Drive out."""
    settings = settings or Settings()
    data = Path(settings.data_dir).resolve()
    data.mkdir(parents=True, exist_ok=True)
    if engine is None:
        engine = make_engine(data / "live.db")
        migrate(engine)
    root = prepare_project(data, settings.repo_config_dir or REPO / "config")
    store = Store(root, data / "blobs", engine)
    room = Room(data, engine, settings.max_data_gb * 1024**3, reclaim=store.drop_oldest)
    previews = Previews(data / "previews", store, encode, room=room)
    store.subscribe(previews.on_change)
    uploads = Uploads(data / "uploads", engine, store, settings.max_chunk_mb * 1024 * 1024,
                      room=room)
    jobs = Jobs(engine, store, uploads, kit=data / "kit" / MANIFEST)
    store.subscribe(jobs.on_change)
    peaks = Peaks(data / "previews", store)
    if drive is True:
        drive = _drive()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        uploads.clear_stale()
        jobs.start()
        # Reading every song once fills the checksum cache, so the first person after a restart
        # does not wait for gigabytes of audio to be read.
        threading.Thread(target=_warm, args=(engine, store, previews), name="warm",
                         daemon=True).start()
        started = False
        if drive:
            try:
                await _maybe(drive.start(app))
                started = True
            except Exception:  # noqa: BLE001 -- the site works without Drive
                log.exception("Google Drive sync did not start")
        try:
            yield
        finally:
            if started:
                await _maybe(drive.stop(app))
            previews.stop()
            jobs.stop()
            peaks.stop()

    app = FastAPI(title="live", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    install_error_handlers(app)
    app.state.settings = settings
    app.state.engine = engine
    app.state.store = store
    app.state.previews = previews
    app.state.uploads = uploads
    app.state.jobs = jobs
    app.state.peaks = peaks
    app.state.oidc = oidc or GoogleOidc(settings)
    app.state.drive_module = drive or None
    for router in ROUTERS:
        app.include_router(router, prefix="/api/v1")
    if drive:
        app.include_router(drive.router, prefix="/api/v1",
                           dependencies=[Depends(require_same_origin)])

    @app.middleware("http")
    async def headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
        else:
            for name, value in PAGE_HEADERS.items():
                response.headers.setdefault(name, value)
        return response

    app.add_middleware(BodyLimit)  # added last, so it is outside everything above
    app.state.player = player.Newest()
    app.include_router(player.router)  # at the root too: the player does not sign in
    app.include_router(set_json.router)  # at the root, and for anybody
    app.include_router(token_page.router)
    web = Path(settings.web_dir) if settings.web_dir else REPO / "web"

    @app.get("/", include_in_schema=False)
    def index(request: Request, db: Db) -> Response:
        """The site, for somebody signed in; everyone else goes to the sign-in page."""
        if optional_user(request, db) is None:
            return RedirectResponse("/signin.html", status_code=302, headers=NO_STORE)
        return FileResponse(web / "index.html", headers=NO_STORE)

    @app.get("/signin.html", include_in_schema=False)
    def signin() -> Response:
        if not settings.sign_in_ready:
            return HTMLResponse(NOT_SET_UP, headers=NO_STORE)
        return FileResponse(web / "signin.html", headers=NO_STORE)

    app.mount("/web", ShellStatic(directory=web, check_dir=False), name="web")
    return app


async def _maybe(result: object) -> None:
    """`drive.start`/`stop` may be plain or async."""
    if hasattr(result, "__await__"):
        await result


def _warm(engine: Engine, store: Store, previews: Previews) -> None:
    from .page import set_page

    try:
        with Session(engine) as db:
            set_page(store, db)
        # After the checksums: the copies at the pitch of the gig, behind anything asked for.
        previews.warm()
    except Exception:  # noqa: BLE001 -- only a head start
        log.exception("reading the songs ahead of time failed")
