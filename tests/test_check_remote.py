"""`scripts/check_remote.py`: does GitHub's main have commits this checkout does not?

Two people push to main. The script runs when a Claude session starts (`.claude/settings.json`),
so it must say something every time and never fail the session.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_remote.py"


def git(cwd: Path, *args: str) -> str:
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    done = subprocess.run(
        ["git", *identity, *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def commit(repo: Path, name: str, message: str) -> None:
    (repo / name).write_text(name, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", message)


def check(repo: Path) -> str:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), str(repo)], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.fixture
def clones(tmp_path):
    """A shared origin with one commit, mine, and the other developer's."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    mine, theirs = tmp_path / "mine", tmp_path / "theirs"
    git(tmp_path, "clone", "-q", str(origin), str(theirs))
    git(theirs, "checkout", "-q", "-B", "main")
    commit(theirs, "first", "First")
    git(theirs, "push", "-q", "-u", "origin", "main")
    git(tmp_path, "clone", "-q", str(origin), str(mine))
    return mine, theirs


def test_an_up_to_date_checkout_says_so(clones):
    mine, _ = clones
    assert "up to date" in check(mine)


def test_the_other_developers_commits_are_named_and_not_pulled(clones):
    mine, theirs = clones
    before = git(mine, "rev-parse", "HEAD")
    commit(theirs, "second", "Drums: their change")
    commit(theirs, "third", "Docs: their other change")
    git(theirs, "push", "-q")

    said = check(mine)

    assert "2 commit(s)" in said
    assert "Drums: their change" in said and "Docs: their other change" in said
    assert "git pull --rebase" in said
    assert git(mine, "rev-parse", "HEAD") == before


def test_my_own_unpushed_commit_is_not_reported_as_theirs(clones):
    mine, _ = clones
    commit(mine, "local", "Mine, not pushed")
    assert "up to date" in check(mine)


def test_an_unreachable_remote_is_said_not_passed_over(clones, tmp_path):
    mine, _ = clones
    git(mine, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    said = check(mine)
    assert "could not reach" in said.lower()
    assert "up to date" not in said
