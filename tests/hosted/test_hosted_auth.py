"""Who gets in: Google sign-in, the allowlist, CSRF, tokens."""

from __future__ import annotations

import re

import pytest
from hosted_helpers import ADMIN, MEMBER, OTHER_KEY, STRANGER, login
from sqlmodel import Session, select

from rambass.hosted.auth.google import COOKIE_NAME, safe_return_to
from rambass.hosted.db.models import AuthSession
from rambass.hosted.settings import Settings


def test_signing_in_and_out(anonymous, google):
    assert anonymous.get("/").headers["location"] == "/signin.html"
    done = google.sign_in(anonymous)
    assert (done.status_code, done.headers["location"]) == (302, "/")
    cookie = next(c for c in done.headers.get_list("set-cookie") if c.startswith(COOKIE_NAME))
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
    assert anonymous.get("/api/v1/me").json() == {
        "email": ADMIN, "name": "Ada L", "is_admin": True}
    assert anonymous.post("/api/v1/auth/logout").status_code == 204
    assert anonymous.get("/api/v1/me").status_code == 401


def test_only_a_hash_of_the_session_is_stored(anonymous, google):
    google.sign_in(anonymous)
    token = anonymous.cookies[COOKIE_NAME]
    with Session(anonymous.app.state.engine) as db:
        assert token not in {row.token_hash for row in db.exec(select(AuthSession))}


def test_somebody_not_on_the_list_is_turned_away(anonymous, google):
    google.email = STRANGER
    done = google.sign_in(anonymous)
    assert done.headers["location"] == "/signin.html?error=not_allowed"
    assert COOKIE_NAME not in anonymous.cookies


def test_an_empty_list_lets_nobody_in(make_client, google):
    client = make_client(allowed_emails="")
    assert google.sign_in(client).headers["location"].endswith("not_allowed")
    assert login(client).get("/api/v1/me").status_code == 401


def test_taking_somebody_off_the_list_works_on_the_next_request(client):
    assert client.get("/api/v1/me").status_code == 200
    client.app.state.settings.allowed_emails = MEMBER
    response = client.get("/api/v1/me")
    assert (response.status_code, response.json()["error"]) == (401, "signed_out")


@pytest.mark.parametrize("spoil", [
    {"email_verified": False}, {"email": None}, {"nonce_override": "other"},
    {"signer": OTHER_KEY}, {"audience": "somebody-else"}, {"expires_in": -3600},
])
def test_a_token_google_did_not_make_for_us_is_refused(anonymous, google, spoil):
    for name, value in spoil.items():
        setattr(google, name, value)
    assert "/signin.html?error=" in google.sign_in(anonymous).headers["location"]
    assert COOKIE_NAME not in anonymous.cookies


def test_a_sign_in_begun_in_another_browser_cannot_be_finished_here(client, google):
    state = google.start(client)
    client.cookies.clear()
    done = client.get("/api/v1/auth/google/callback", params={"code": "c", "state": state})
    assert done.headers["location"] == "/signin.html?error=expired"


def test_a_state_works_once(anonymous, google):
    state = google.start(anonymous)
    kept = anonymous.cookies["live_signin"]
    url, params = "/api/v1/auth/google/callback", {"code": "c", "state": state}
    assert anonymous.get(url, params=params).headers["location"] == "/"
    anonymous.cookies.set("live_signin", kept, domain="live.test", path="/api/v1/auth")
    assert anonymous.get(url, params=params).headers["location"].endswith("expired")


@pytest.mark.parametrize("bad", ["//evil.test", "https://evil.test", "/\\evil", "x", None])
def test_no_open_redirect(bad):
    assert safe_return_to(bad) == "/"


def test_without_google_keys_the_site_runs_and_says_so(make_client):
    client = make_client(google_client_secret="")
    page = client.get("/signin.html")
    assert page.status_code == 200 and "Sign-in is not set up yet" in page.text
    assert client.get("/api/v1/auth/google/start").headers["location"] == "/signin.html"
    health = client.get("/api/v1/health").json()
    assert "Sign-in is not set up yet." in health["problems"]


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.test"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}])
def test_a_write_from_another_site_is_refused(client, headers):
    response = client.post("/api/v1/tokens", json={"label": "x"}, headers=headers)
    assert (response.status_code, response.json()["error"]) == (403, "bad_origin")


def test_a_form_post_is_refused(client):
    response = client.post("/api/v1/tokens", content=b"label=x",
                           headers={"Content-Type": "text/plain"})
    assert response.status_code == 415


def test_every_route_but_the_public_ones_needs_a_session(make_client):
    """Asked of the app itself, so a route added later is covered as well."""
    public = {"/tokens.html", "/tokens.html/{token_id}/stop",  # pages: see the test below
              "/api/v1/health", "/api/v1/auth/google/start", "/api/v1/auth/google/callback",
              "/api/v1/auth/logout", "/", "/signin.html",
              # Google sends a browser here: answers a stranger with a redirect, not JSON.
              "/api/v1/drive/oauth/callback",
              "/set.json",  # public on purpose: hosted/set_json.py
              "/player.json", "/player/{version}"}  # and so is this: hosted/player.py
    anonymous = make_client(drive=True)
    fill = {"album": "tutti-in-fila", "folder": "09-manlio", "key": "facts", "n": "0"}
    checked = 0
    for path, methods in api_routes(anonymous.app):
        if path in public:
            continue
        url = path
        for name in re.findall(r"{(\w+)}", path):
            url = url.replace("{" + name + "}", fill.get(name, "x"))
        for method in methods - {"HEAD"}:
            response = anonymous.request(method, url, json={} if method != "GET" else None)
            assert response.status_code == 401, (method, path, response.text)
            checked += 1
    assert checked > 35


def api_routes(app):
    from fastapi.routing import APIRoute

    def walk(routes, prefix=""):
        for route in routes:
            if isinstance(route, APIRoute):
                yield prefix + route.path, set(route.methods)
            elif hasattr(route, "original_router"):  # newer FastAPI keeps routers nested
                yield from walk(route.original_router.routes,
                                prefix + route.include_context.prefix)
    return list(walk(app.routes))


def test_only_the_admin_makes_tokens(member):
    assert member.post("/api/v1/tokens", json={"label": "x"}).json()["error"] == "admin_only"
    assert member.get("/api/v1/tokens").status_code == 403


def test_a_token_works_until_it_is_revoked(client, anonymous, cli_token):
    bearer = {"Authorization": f"Bearer {cli_token}"}
    assert anonymous.get("/api/v1/cli/me", headers=bearer).json() == {"name": "A"}
    listed = client.get("/api/v1/tokens").json()["tokens"]
    assert [t["label"] for t in listed] == ["PC"] and "token" not in listed[0]
    assert client.delete(f"/api/v1/tokens/{listed[0]['id']}").status_code == 204
    assert anonymous.get("/api/v1/cli/me", headers=bearer).status_code == 401
    assert client.get("/api/v1/tokens").json() == {"tokens": []}


def test_a_token_is_not_a_cookie_and_a_cookie_is_not_a_token(client, anonymous, cli_token):
    assert client.get("/api/v1/cli/me").status_code == 401
    bearer = {"Authorization": f"Bearer {cli_token}"}
    assert anonymous.get("/api/v1/me", headers=bearer).status_code == 401
    anonymous.cookies.set(COOKIE_NAME, cli_token, domain="live.test")
    assert anonymous.get("/api/v1/me").status_code == 401


def test_production_needs_https():
    with pytest.raises(ValueError, match="LIVE_PUBLIC_URL"):
        Settings(_env_file=None, env="production", public_url="http://live.test")


def test_the_token_page(client, member, anonymous):
    own = {"Origin": "https://live.test"}
    made = client.post("/tokens.html", data={"label": "<b>PC</b>"}, headers=own)
    token = re.search(r"<code>([\w-]+)</code>", made.text)[1]
    assert "<b>PC" not in made.text and made.headers["cache-control"] == "no-store"
    bearer = {"Authorization": f"Bearer {token}"}
    assert anonymous.get("/api/v1/cli/me", headers=bearer).status_code == 200
    page = client.get("/tokens.html").text
    assert token not in page and "&lt;b&gt;PC" in page
    stop = re.search(r'action="(/tokens\.html/\w+/stop)"', page)[1]
    for headers in ({}, {"Origin": "https://evil.test"}):
        assert client.post(stop, headers=headers).status_code == 403
        assert client.post("/tokens.html", data={"label": "x"}, headers=headers).status_code == 403
    assert member.get("/tokens.html").status_code == 403
    assert member.post(stop, headers=own).status_code == 403
    assert anonymous.get("/tokens.html").headers["location"] == "/signin.html"
    assert anonymous.post("/tokens.html", data={"label": "x"}, headers=own).status_code == 303
    assert client.post(stop, headers=own).status_code == 303
    assert anonymous.get("/api/v1/cli/me", headers=bearer).status_code == 401


def test_starting_to_sign_in_over_and_over_does_not_fill_the_database(anonymous, google,
                                                                      monkeypatch):
    from rambass.hosted.auth import google as module
    from rambass.hosted.db.models import OauthState

    monkeypatch.setattr(module, "MAX_STATES", 5)
    for _ in range(12):
        google.start(anonymous)
    with Session(anonymous.app.state.engine) as db:
        assert len(db.exec(select(OauthState)).all()) == 5
    assert google.sign_in(anonymous).headers["location"] == "/"
