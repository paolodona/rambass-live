"""Cancel the GitHub Deploy runs that a deploy from a PC has made pointless.

`scripts/deploy-production.ps1` goes to the server over SSH, but the push before it also queued the
Deploy workflow, which would sit waiting for an approval. Runs for the live commit and older ones
are cancelled; a newer one is left alone. It never fails: the deploy has already happened.

Usage: cancel_deploy_runs.py <the commit now live>
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_gh(*args: str) -> str:
    done = subprocess.run(
        ["gh", *args], cwd=ROOT, check=True, capture_output=True, text=True, timeout=60
    )
    return done.stdout


def included(sha: str, deployed: str, repo: Path) -> bool:
    """Whether what is live holds `sha`. A commit that is not here counts as not."""
    command = ["git", "-C", str(repo), "merge-base", "--is-ancestor", sha, deployed]
    return subprocess.run(command, capture_output=True, timeout=60).returncode == 0


def main(deployed: str, gh=run_gh, repo: Path = ROOT) -> None:
    try:
        runs = json.loads(
            gh(
                "run", "list", "--workflow", "deploy.yml", "--limit", "30",
                "--json", "databaseId,headSha,status",
            )
        )  # fmt: skip
    except (OSError, ValueError, subprocess.SubprocessError):
        print(
            "Could not ask GitHub about waiting deploy runs (is `gh` installed and signed in?). "
            "Any that wait can be cancelled on the Actions page."
        )
        return
    done = 0
    for run in runs:
        if run["status"] == "completed" or not included(run["headSha"], deployed, repo):
            continue
        try:
            gh("run", "cancel", str(run["databaseId"]))
            done += 1
        except (OSError, subprocess.SubprocessError):
            print(f"Could not cancel run {run['databaseId']}: it is on the Actions page.")
    if done:
        print(f"Cancelled {done} GitHub deploy run(s) that no longer need approving.")


if __name__ == "__main__":
    main(sys.argv[1])
