"""The deploy files keep the promises the shared server depends on."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from rambass.hosted.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = sorted((ROOT / "scripts").glob("*.ps1")) + [ROOT / "scripts" / "backup-db.sh"]


def code(path: Path) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


def test_the_container_fits_on_the_shared_server():
    stack = yaml.safe_load((ROOT / "docker-compose.deploy.yml").read_text(encoding="utf-8"))
    assert list(stack["services"]) == ["live"]
    live = stack["services"]["live"]
    assert live["mem_limit"] == "768m" and "ports" not in live
    assert live["volumes"] == ["live_data:/data"] and "proxy" in live["networks"]


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_no_script_can_delete_the_songs(path):
    assert not re.search(r"down\s+(-v|--volumes)|volume\s+(rm|prune)|system\s+prune", code(path))


def test_the_gate_leaves_out_one_test_and_says_why():
    script = code(ROOT / "scripts" / "deploy-production.ps1")
    assert re.findall(r"tests/\S+::\w+", script) == [
        "tests/test_ezrender.py::test_the_plugin_renders_audible_drums_headlessly"]
    assert "because $deselectWhy" in script and " -k " not in script and "--ignore" not in script


def test_the_example_settings_are_settings_and_hold_no_secret():
    for line in (ROOT / ".env.deploy.example").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        name, _, value = line.partition("=")
        if name == "COMPOSE_PROJECT_NAME":
            assert value == "live-prod"
            continue
        assert name.removeprefix("LIVE_").lower() in Settings.model_fields
        assert not value or name == "LIVE_PUBLIC_URL"


def test_windows_powershell_can_read_the_scripts():
    """5.1 reads a file without a byte order mark as the local code page."""
    for path in SCRIPTS:
        path.read_bytes().decode("ascii")
