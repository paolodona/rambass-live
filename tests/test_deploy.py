"""The deploy pipeline's safety rules. The repo is public and the VPS is shared, so these are
what keeps a stranger, or a leaked key, away from it
(docs/deploy-live.md, "Deploy from anywhere")."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SCRIPT = ROOT / "scripts" / "vps-deploy.sh"

# the workflow ------------------------------------------------------------------------------


def _load(path: Path) -> dict:
    # BaseLoader keeps the key `on` a string (YAML 1.1 would make it True).
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def test_no_workflow_runs_for_a_pull_request() -> None:
    for path in WORKFLOWS.glob("*.y*ml"):
        assert set(_load(path)["on"]) <= {"push", "workflow_dispatch"}, path.name


def test_the_deploy_is_run_by_hand_and_waits_for_tests_and_the_protected_environment() -> None:
    flow = _load(WORKFLOWS / "deploy.yml")
    deploy = flow["jobs"]["deploy"]
    assert list(flow["on"]) == ["workflow_dispatch"]
    assert flow["permissions"] == {"contents": "read"}
    assert deploy["needs"] == "test"
    assert deploy["environment"]["name"] == "production"
    assert "github.ref == 'refs/heads/main'" in deploy["if"]


def test_only_the_deploy_job_sees_secrets_and_no_third_party_action_runs() -> None:
    flow = _load(WORKFLOWS / "deploy.yml")
    assert "secrets." not in str(flow["jobs"]["test"])
    for job in flow["jobs"].values():
        assert not [s for s in job["steps"] if "uses" in s]
    ssh = str(flow["jobs"]["deploy"])
    assert "StrictHostKeyChecking=yes" in ssh and "git checkout" not in ssh


# the script on the VPS ---------------------------------------------------------------------

unix = pytest.mark.skipif(sys.platform == "win32", reason="runs on the VPS (Linux)")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def vps(tmp_path):
    """An `origin` with three commits on main and one off it; a clone at the second; a fake
    `docker` that records its calls."""
    origin, clone, home, bin_ = (tmp_path / n for n in ("origin", "clone", "home", "bin"))
    for d in (origin, home, bin_):
        d.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    shas = []
    for n in range(3):
        _git(origin, "commit", "-q", "--allow-empty", "-m", str(n))
        shas.append(_git(origin, "rev-parse", "HEAD"))
    _git(origin, "checkout", "-q", "-b", "other")
    _git(origin, "commit", "-q", "--allow-empty", "-m", "off main")
    off = _git(origin, "rev-parse", "HEAD")
    _git(origin, "checkout", "-q", "main")
    _git(tmp_path, "clone", "-q", str(origin), str(clone))
    _git(clone, "reset", "-q", "--hard", shas[1])

    docker = bin_ / "docker"
    docker.write_text('#!/bin/sh\necho "$GIT_REF $*" >> "$HOME/calls"\necho secret-detail\n'
                      'case "$*" in *build*) exit "$(cat "$HOME/build-rc" 2>/dev/null || echo 0)";;'
                      ' esac\n')
    docker.chmod(0o755)
    script = tmp_path / "live-deploy"
    text = SCRIPT.read_text(encoding="utf-8")
    assert "dir=$HOME/live-production" in text
    script.write_text(text.replace("dir=$HOME/live-production", f"dir={clone}"))

    class Vps:
        old, deployed, new = shas
        off_main = off
        path, home_dir = clone, home

        def run(self, command: str | None):
            env = {"PATH": f"{bin_}:{os.environ['PATH']}", "HOME": str(home)}
            if command is not None:
                env["SSH_ORIGINAL_COMMAND"] = command
            return subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True,
                                  timeout=30)

        def calls(self) -> list[str]:
            f = home / "calls"
            return f.read_text().splitlines() if f.exists() else []

        def head(self) -> str:
            return _git(clone, "rev-parse", "HEAD")

    return Vps()


@unix
def test_a_newer_commit_on_main_is_built_and_started(vps) -> None:
    res = vps.run(vps.new)
    assert res.returncode == 0, res.stderr
    assert vps.head() == vps.new
    assert [c.split(" ", 1)[0] for c in vps.calls()] == [vps.new[:12]] * 3
    assert "build" in vps.calls()[0] and "up -d --wait" in vps.calls()[1]
    assert not any("down" in c or "volume" in c or "system prune" in c for c in vps.calls())
    assert "secret-detail" not in res.stdout + res.stderr, "that log is public"


@unix
def test_the_same_commit_can_be_deployed_again(vps) -> None:
    assert vps.run(vps.deployed).returncode == 0
    assert vps.calls()


@unix
@pytest.mark.parametrize("command", [
    None, "", "bash", "main", "deadbeef", "0" * 40, "$(touch pwned)",
    "{new}; touch pwned", "{new}\ntouch pwned", "{old}", "{off_main}",
])
def test_anything_else_is_refused_and_changes_nothing(vps, command) -> None:
    if command:
        for name in ("new", "old", "off_main"):
            command = command.replace(f"{{{name}}}", getattr(vps, name))
    res = vps.run(command)
    assert res.returncode != 0
    assert vps.head() == vps.deployed and vps.calls() == []
    assert not (vps.path / "pwned").exists() and not (vps.home_dir / "pwned").exists()


@unix
def test_a_failed_build_never_restarts_the_app_and_can_be_retried(vps) -> None:
    (vps.home_dir / "build-rc").write_text("1")
    res = vps.run(vps.new)
    assert res.returncode != 0 and "live-deploy.log" in res.stderr
    assert not any("up -d" in c for c in vps.calls())
    (vps.home_dir / "build-rc").write_text("0")
    assert vps.run(vps.new).returncode == 0


@unix
def test_a_manual_rollback_is_not_undone(vps) -> None:
    _git(vps.path, "checkout", "-q", "--detach", vps.old)
    res = vps.run(vps.new)
    assert res.returncode != 0 and "not on main" in res.stderr
    assert vps.calls() == []


def test_the_workflow_runs_the_same_gate_as_the_pc() -> None:
    steps = str(_load(WORKFLOWS / "deploy.yml")["jobs"]["test"]["steps"])
    assert "bash scripts/gate.sh" in steps
    gate = (ROOT / "scripts" / "gate.sh").read_text(encoding="utf-8")
    for part in ("ruff check .", "pytest -q", "node --test", "--frozen", "--extra server"):
        assert part in gate, part


def test_a_checkout_on_windows_keeps_the_server_script_runnable() -> None:
    assert "*.sh   text eol=lf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")
