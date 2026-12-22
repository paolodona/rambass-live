"""`rambass-server`: serve the hosted site. One uvicorn worker is load-bearing: the song
locks, the preview queue and the upload locks live in process."""

from __future__ import annotations

import logging

from .app import create_app
from .settings import Settings


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings()
    # No access log: Google's one-time sign-in codes arrive in the query string.
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, workers=1,
                access_log=False)


if __name__ == "__main__":
    main()
