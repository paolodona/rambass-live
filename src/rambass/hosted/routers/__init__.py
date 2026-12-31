"""Every router of the site, in the order the app includes them under `/api/v1`. The Drive
router is `hosted/drive`'s own and is added by the app."""

from . import (
    arrangement,
    auth,
    cli_api,
    drums,
    health,
    jobs,
    kit,
    lyrics,
    me,
    pieces,
    set_api,
    show,
    songs,
    tokens,
    uploads,
    worker,
)

ROUTERS = (health.router, auth.router, me.router, set_api.router, songs.router, pieces.router,
           uploads.router, tokens.router, cli_api.router,
           arrangement.router,
           lyrics.router,
           jobs.router,
           drums.router,
           worker.router,
           show.router,
           kit.router)
