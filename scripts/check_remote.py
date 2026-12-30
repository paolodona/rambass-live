"""Say whether GitHub's main has commits this checkout does not. Run when a Claude session starts.

Two people push to main. It only reads: it never pulls, merges or changes the working tree, and it
always exits 0, so being offline never blocks a session.

Usage: check_remote.py [repository folder]
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        # Never stop to ask for a password: nobody is there to type it.
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return done.stdout.strip()


def report(repo: Path) -> str:
    try:
        git(repo, "fetch", "--quiet", "origin", "main")
        missing = git(repo, "log", "--format=%h %an: %s", "HEAD..origin/main").splitlines()
    except (OSError, subprocess.SubprocessError):
        return (
            "Could not reach GitHub, so it is NOT known whether main has newer commits. "
            "Run `git fetch` before starting work."
        )
    if not missing:
        return "This checkout is up to date with GitHub's main."
    listed = "\n".join(f"  {line}" for line in missing[:20])
    return (
        f"GitHub's main has {len(missing)} commit(s) that are not here:\n{listed}\n"
        "Run `git pull --rebase` before starting work."
    )


def main(argv: list[str]) -> None:
    repo = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    # A commit subject may hold characters a Windows console cannot print.
    sys.stdout.reconfigure(errors="replace")
    print(report(repo))


if __name__ == "__main__":
    main(sys.argv)
