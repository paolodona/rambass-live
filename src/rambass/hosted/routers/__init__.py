"""Every router of the site, in the order the app includes them under `/api/v1`. The Drive
router is `hosted/drive`'s own and is added by the app."""

from . import auth, cli_api, health, me, pieces, set_api, songs, tokens, uploads

ROUTERS = (health.router, auth.router, me.router, set_api.router, songs.router, pieces.router,
           uploads.router, tokens.router, cli_api.router)
