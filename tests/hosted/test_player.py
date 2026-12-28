"""The player for download: open to anybody, and only ever our own installer."""

from __future__ import annotations

import httpx
import pytest

from rambass.hosted.player import RELEASES, Newest

GOOD = {"version": "0.2.14", "bytes": 104857600, "sha256": "a" * 64, "made": "2026-12-28",
        "url": "https://example.com/other.exe"}


def github(answers: list) -> tuple[Newest, list[str]]:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        answer = answers.pop(0)
        return httpx.Response(200, json=answer) if isinstance(answer, dict | list) else (
            httpx.Response(answer))
    return Newest(httpx.Client(transport=httpx.MockTransport(handler))), asked


def test_the_newest_version_without_signing_in(anonymous):
    anonymous.app.state.player, asked = github([GOOD])
    first = anonymous.get("/player.json")
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    assert first.json() == {"version": "0.2.14", "bytes": 104857600, "sha256": "a" * 64,
                            "made": "2026-12-28", "url": "/player/0.2.14"}
    assert anonymous.get("/player.json").json() == first.json()
    assert asked == [f"{RELEASES}/latest/download/player.json"], "GitHub is asked once"
    there = anonymous.get("/player/0.2.14")
    assert there.status_code == 302
    assert there.headers["location"] == (
        f"{RELEASES}/download/player-v0.2.14/Ramba-Player-Setup-0.2.14.exe")


@pytest.mark.parametrize("answer", [404, [], {}, {**GOOD, "version": "../x"},
                                    {**GOOD, "sha256": "x"}, {**GOOD, "bytes": 0}])
def test_nothing_published_or_nonsense_is_a_plain_404(anonymous, answer):
    anonymous.app.state.player, _ = github([answer])
    assert anonymous.get("/player.json").status_code == 404


def test_the_last_answer_holds_while_github_is_away(anonymous, monkeypatch):
    anonymous.app.state.player, asked = github([GOOD, 503])
    assert anonymous.get("/player.json").status_code == 200
    anonymous.app.state.player._next = 0
    assert anonymous.get("/player.json").json()["version"] == "0.2.14" and len(asked) == 2


def test_the_installer_address_leads_nowhere_else(anonymous):
    for bad in ("0.2", "0.2.1-x", "latest", "0.2.1%2F..%2Fx"):
        assert anonymous.get(f"/player/{bad}").status_code == 404
