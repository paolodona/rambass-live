"""`scripts/cancel_deploy_runs.py`: after a deploy from a PC, no GitHub run is left to approve.

The push that the PC deploys also queues the Deploy workflow. Its commit is live by then, so the run
is cancelled, with any older one. A run for a newer commit is somebody's work still to go out, and
stays.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cancel_deploy_runs.py"
spec = importlib.util.spec_from_file_location("cancel_deploy_runs", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def git(cwd: Path, *args: str) -> str:
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    done = subprocess.run(
        ["git", *identity, *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """Three commits in a row: older, the one deployed, and a newer one."""
    git(tmp_path, "init", "-q", "-b", "main")
    shas = []
    for name in ("older", "deployed", "newer"):
        git(tmp_path, "commit", "-q", "--allow-empty", "-m", name)
        shas.append(git(tmp_path, "rev-parse", "HEAD"))
    return tmp_path, shas


class GitHub:
    """What `gh` would answer, and what it was asked to cancel."""

    def __init__(self, runs, refuses=()):
        self.runs, self.refuses, self.cancelled = runs, set(refuses), []

    def __call__(self, *args: str) -> str:
        if args[:2] == ("run", "list"):
            assert "deploy.yml" in args, "only the Deploy workflow: the player has its own"
            return json.dumps(self.runs)
        assert args[:2] == ("run", "cancel")
        if int(args[2]) in self.refuses:
            raise subprocess.CalledProcessError(1, "gh")
        self.cancelled.append(int(args[2]))
        return ""


def run(number: int, sha: str, status: str) -> dict:
    return {"databaseId": number, "headSha": sha, "status": status}


def test_only_unfinished_runs_of_what_is_now_live_are_cancelled(repo, capsys):
    folder, (older, deployed, newer) = repo
    github = GitHub(
        [
            run(1, older, "waiting"),
            run(2, deployed, "in_progress"),  # still testing: it would ask afterwards
            run(3, newer, "waiting"),
            run(4, older, "completed"),
            run(5, "f" * 40, "waiting"),  # a commit this checkout has never seen
        ]
    )
    script.main(deployed[:12], gh=github, repo=folder)
    assert github.cancelled == [1, 2]
    assert "Cancelled 2" in capsys.readouterr().out


def test_nothing_waiting_is_nothing_to_say(repo, capsys):
    folder, (_, deployed, _) = repo
    script.main(deployed, gh=GitHub([run(4, deployed, "completed")]), repo=folder)
    assert capsys.readouterr().out == ""


def test_one_that_will_not_cancel_does_not_stop_the_rest(repo, capsys):
    folder, (older, deployed, _) = repo
    github = GitHub([run(1, older, "waiting"), run(2, deployed, "waiting")], refuses=[1])
    script.main(deployed, gh=github, repo=folder)
    assert github.cancelled == [2]
    assert "Could not cancel run 1" in capsys.readouterr().out


@pytest.mark.parametrize(
    "failure", [FileNotFoundError("gh"), subprocess.CalledProcessError(4, "gh")]
)
def test_without_gh_the_deploy_still_stands(repo, capsys, failure):
    folder, (_, deployed, _) = repo

    def no_gh(*args):
        raise failure

    script.main(deployed, gh=no_gh, repo=folder)
    assert "GitHub" in capsys.readouterr().out
