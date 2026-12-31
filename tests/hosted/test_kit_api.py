"""The recorded drum kit: sent by the admin's PC, heard by whoever is signed in, never public."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from hosted_helpers import PUBLIC_URL

FILE = "kick-0-0123abcd.flac"


def manifest(*files):
    return json.dumps({"recorded": True, "credit": "x", "drums": {
        "kick": [{"file": f, "upto": 127, "at": 127} for f in files]}}).encode()


def pc(client, token):
    other = TestClient(client.app, base_url=PUBLIC_URL, follow_redirects=False)

    def put(name, data):
        return other.put(f"/api/v1/cli/kit/{name}", content=data,
                         headers={"Authorization": f"Bearer {token}",
                                  "Content-Type": "application/octet-stream"})
    return put


def test_the_pc_sends_it_and_the_band_hears_it(client, member, cli_token):
    put = pc(client, cli_token)
    assert member.get("/api/v1/kit/kit.json").status_code == 404
    big = b"f" * 700_000      # a cymbal is bigger than what the site takes from a form
    assert put(FILE, big).status_code == 200
    assert put("kit.json", manifest(FILE)).status_code == 200
    got = member.get("/api/v1/kit/kit.json")
    assert got.json()["recorded"] is True and got.headers["cache-control"] == "no-cache"
    sound = member.get(f"/api/v1/kit/{FILE}")
    assert sound.content == big and "private" in sound.headers["cache-control"]


def test_nobody_else_hears_or_sends_it(client, cli_token):
    put = pc(client, cli_token)
    put(FILE, b"abc")
    stranger = TestClient(client.app, base_url=PUBLIC_URL, follow_redirects=False)
    assert stranger.get(f"/api/v1/kit/{FILE}").status_code == 401
    assert stranger.put(f"/api/v1/cli/kit/{FILE}", content=b"abc").status_code == 401
    # A browser's sign-in is not the PC's token, even the admin's.
    assert client.put(f"/api/v1/cli/kit/{FILE}", content=b"abc").status_code == 401


def test_only_the_kits_own_names_are_taken(client, cli_token):
    put = pc(client, cli_token)
    for name in ("..%5Clive.db", "live.db", "kick.flac", "KIT.json"):
        assert put(name, b"x").status_code == 404, name
    assert put(FILE, b"x" * (5 * 1024 * 1024)).status_code == 413


def test_the_list_may_only_name_what_has_arrived_and_the_rest_goes(client, cli_token):
    put = pc(client, cli_token)
    assert put("kit.json", manifest(FILE)).status_code == 400
    old = "kick-0-ffffffff.flac"
    put(old, b"old")
    put("kit.json", manifest(old))
    put(FILE, b"new")
    assert put("kit.json", manifest(FILE)).status_code == 200
    assert client.get(f"/api/v1/kit/{old}").status_code == 404
    assert put("kit.json", b"not json").status_code == 400
