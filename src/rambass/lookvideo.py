"""A song's video in its own look (`web/lib/looks/`).

The looks are drawn by the same JavaScript everywhere, so a film is made by asking a browser
that is already on the PC (Chrome, Chromium or Edge, no window) to draw every frame. A page
served to it from here sends the frames back one by one, and ffmpeg makes the MP4. Nothing is
installed for it and nothing leaves the computer.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .audio import SOUND_INPUT, AudioError, ffmpeg_path
from .project import ProjectError

BROWSER_ENV = "RAMBASS_BROWSER"
WEB = Path(__file__).resolve().parents[2] / "web"
#: The only files the page can ask for.
SERVED = re.compile(r"^(lib/)?looks/[a-z0-9]+\.js$|^fonts/looks/[a-z0-9]+\.woff2$")
#: Give up when the browser has sent nothing for this long.
STUCK_S = 90

PAGE = """<!DOCTYPE html><meta charset="utf-8"><canvas id="c"></canvas><script type="module">
// A browser now and then drops a request (a network interface coming or going is enough).
async function say(path, body) {
  for (let tries = 1; ; tries++) {
    try { return await fetch(path, { method: 'POST', body }); }
    catch (err) { if (tries === 20) throw err; await new Promise((done) => setTimeout(done, 250)); }
  }
}
addEventListener('error', (e) => say('error', String(e.message)));
addEventListener('unhandledrejection', (e) => say('error', String(e.reason)));
const { drawWall } = await import('./looks/wall.js');
const { FONTS } = await import('./looks/fonts.js');
const job = await (await fetch('job.json')).json();
for (const [name, file] of Object.entries(FONTS)) {
  document.fonts.add(await new FontFace(name, `url(fonts/${file})`).load());
}
const canvas = document.getElementById('c');
canvas.width = job.width; canvas.height = job.height;
const g = canvas.getContext('2d');
const scale = Math.min(job.width / 1280, job.height / 720);
g.setTransform(scale, 0, 0, scale, (job.width - 1280 * scale) / 2, (job.height - 720 * scale) / 2);
for (let n = 0; n < job.frames; n++) {
  drawWall(g, job.song, n / job.fps);
  // Not toBlob: a browser with no window encodes that only when idle, ten times slower.
  await say(`frame/${n}`, canvas.toDataURL('image/jpeg', 0.93).split(',')[1]);
}
await say('done', '');
</script>"""


def _installed() -> list[Path]:
    """Where Windows and macOS keep a browser that is not on PATH."""
    roots = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    tails = ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")
    found = [Path(root) / tail for tail in tails for root in roots if root]
    found.append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
    return [p for p in found if p.is_file()]


def find_browser() -> str:
    if named := os.environ.get(BROWSER_ENV):
        if not Path(named).is_file():
            raise ProjectError(f"{BROWSER_ENV} points at {named}, which is not there")
        return named
    for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser",
                 "msedge", "chrome"):
        if found := shutil.which(name):
            return found
    if installed := _installed():
        return str(installed[0])
    raise ProjectError(f"no Chrome, Chromium or Edge found to draw the video with. Install one, "
                       f"set {BROWSER_ENV} to it, or make the plain video with --plain")


def encode_command(ffmpeg: str, output: Path, *, fps: int, duration: float, crf: int,
                   audio: str | Path | None = None) -> list[str]:
    cmd = [ffmpeg, "-v", "error", "-y",
           "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(fps), "-i", "pipe:0"]
    if audio:
        cmd += [*SOUND_INPUT, "-i", str(audio), "-map", "0:v", "-map", "1:a",
                "-c:a", "aac", "-b:a", "256k"]
    return cmd + ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p",
                  "-t", f"{duration:.3f}", "-f", "mp4", str(output)]


class _State:
    def __init__(self) -> None:
        self.count = 0
        self.error = ""
        self.heard = time.monotonic()
        self.over = threading.Event()


@contextmanager
def serving(song: dict, *, frames: int, fps: int, width: int, height: int,
            take: Callable[[bytes], None]) -> Iterator[tuple[str, _State]]:
    """The page the browser opens, on this computer only and behind a random address."""
    job = json.dumps({"song": song, "frames": frames, "fps": fps,
                      "width": width, "height": height}).encode()
    secret = f"/{secrets.token_urlsafe(16)}/"
    state = _State()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def _reply(self, status: int, body: bytes = b"", kind: str = "text/plain") -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _asked(self) -> str | None:
            return self.path[len(secret):] if self.path.startswith(secret) else None

        def do_GET(self) -> None:
            name = self._asked()
            if name == "":
                return self._reply(200, PAGE.encode(), "text/html; charset=utf-8")
            if name == "job.json":
                return self._reply(200, job, "application/json")
            if name and SERVED.match(name):
                file = WEB / (f"lib/{name}" if name.startswith("looks/") else name)
                if file.is_file():
                    kind = "text/javascript" if name.endswith(".js") else "font/woff2"
                    return self._reply(200, file.read_bytes(), kind)
            return self._reply(404)

        def do_POST(self) -> None:
            name = self._asked()
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if name is None:
                return self._reply(404)
            state.heard = time.monotonic()
            try:
                if name.startswith("frame/"):
                    # A frame sent again because the answer was lost is not a second frame.
                    if name == f"frame/{state.count}":
                        take(base64.b64decode(body))
                        state.count += 1
                elif name == "error":
                    state.error = body.decode("utf-8", "replace")[:500] or "the page failed"
                    state.over.set()
                elif name == "done":
                    if state.count != frames:
                        state.error = f"only {state.count} of {frames} frames arrived"
                    state.over.set()
            except OSError as exc:
                state.error = f"ffmpeg stopped taking frames: {exc}"
                state.over.set()
                return self._reply(500)
            return self._reply(200)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}{secret}", state
    finally:
        server.shutdown()
        server.server_close()


def render(output: str | Path, song: dict, *, duration: float, width: int = 1280,
           height: int = 720, fps: int = 30, crf: int = 20, audio: str | Path | None = None,
           say: Callable[[str], None] = print) -> Path:
    """`song`: `{ref, title, bpm, countIn, lines: [{start, end, text}]}`, in seconds."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    part = output.with_name(output.name + ".part")
    browser = find_browser()
    frames = max(1, round(duration * fps))
    log = tempfile.TemporaryFile()
    encoder = subprocess.Popen(
        encode_command(ffmpeg_path(), part, fps=fps, duration=duration, crf=crf, audio=audio),
        stdin=subprocess.PIPE, stderr=log)
    assert encoder.stdin is not None
    try:
        with serving(song, frames=frames, fps=fps, width=width, height=height,
                     take=encoder.stdin.write) as (url, state), \
                tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
            drawing = subprocess.Popen(
                [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--mute-audio",
                 f"--user-data-dir={profile}", "--remote-debugging-port=0", url],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                told = -1
                while not state.over.wait(0.5):
                    if (done := state.count * 100 // frames) > told:
                        told = done
                        say(f"{done}%")
                    if drawing.poll() is not None:
                        state.error = "the browser closed before the video was drawn"
                        break
                    if time.monotonic() - state.heard > STUCK_S:
                        state.error = "the browser stopped drawing"
                        break
            finally:
                drawing.kill()
                drawing.wait()
        encoder.stdin.close()
        code = encoder.wait()
        if state.error:
            raise ProjectError(f"the video was not made: {state.error}")
        if code != 0:
            log.seek(0)
            raise AudioError(f"ffmpeg failed: {log.read().decode('utf-8', 'replace')[-500:]}")
        os.replace(part, output)
    finally:
        if encoder.poll() is None:
            encoder.kill()
            encoder.wait()
        log.close()
        part.unlink(missing_ok=True)
    return output
