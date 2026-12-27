# live.rambass.com in one container: the API under /api/v1 and the web UI at /. Built on the VPS
# by scripts/deploy-production.ps1 (docs/deploy-live.md).
# The drum grid's samples (MuldjordKit, CC BY 4.0): downloaded and shaped here, so no audio is in
# the repository. Its own stage, so a code change does not fetch 130 MB again.
FROM python:3.12-slim AS kit
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY docker/build_kit.py /tmp/build_kit.py
RUN python /tmp/build_kit.py --out /kit

# The listener: `rambass worker --only lyrics_draft` with the speech model, in a container of its own
# (docs/worker.md). Only built where the `listen` profile is on.
FROM python:3.12-slim AS listener
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9.22 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra lyrics --no-install-project
COPY src/ ./src/
COPY config/ ./config/
RUN uv sync --frozen --no-dev --extra lyrics
RUN useradd --system --uid 10002 --home-dir /models --shell /usr/sbin/nologin listener \
    && mkdir -p /models /work && chown listener:listener /models /work
USER listener
# The model is about 1.5 GB: downloaded once, kept in the /models volume.
ENV HF_HOME=/models PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
CMD ["/app/.venv/bin/rambass", "worker", "--only", "lyrics_draft", "--folder", "/work"]

FROM python:3.12-slim AS live

# ffmpeg makes the small copies people listen to and draws the title cards, in DejaVu Sans Bold
# (`rambass.video`); without the font it would quietly use another one, or none.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fontconfig fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9.22 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first, so a code-only change reuses this layer. Only the `server` extra: librosa,
# demucs, whisper and pedalboard stay on the PC.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra server --no-install-project
COPY src/ ./src/
COPY web/ ./web/
COPY --from=kit /kit/ ./web/kit/
COPY config/ ./config/
# The show somebody downloads carries the script that builds it in Reaper.
COPY reaper/scripts/ ./reaper/scripts/
RUN uv sync --frozen --no-dev --extra server

# Non-root. /data is the named volume (it takes this owner the first time it is mounted). No song
# is ever copied into the image: they arrive through the site and `rambass push`.
RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin live \
    && mkdir -p /data && chown live:live /data
USER live

ARG GIT_REF=unknown
ENV LIVE_GIT_REF=$GIT_REF \
    LIVE_ENV=production \
    LIVE_HOST=0.0.0.0 \
    LIVE_PORT=8000 \
    LIVE_DATA_DIR=/data \
    LIVE_WEB_DIR=/app/web \
    LIVE_REPO_CONFIG_DIR=/app/config \
    PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["/app/.venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4)"]
# One uvicorn worker only (in-process locks). Not `uv run`, which would try to sync at start.
CMD ["/app/.venv/bin/rambass-server"]
