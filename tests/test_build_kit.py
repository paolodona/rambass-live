"""The drum grid's samples: the kit is mapped to the names the grid uses."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from rambass.drummap import CANONICAL

spec = importlib.util.spec_from_file_location(
    "build_kit", Path(__file__).resolve().parent.parent / "docker" / "build_kit.py")
kit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kit)


def test_every_sampled_drum_is_one_the_grid_knows():
    assert set(kit.DRUMS) <= set(CANONICAL)
    assert {"kick", "snare", "hihat_closed", "hihat_open", "crash", "ride_bell"} <= set(kit.DRUMS)


def test_a_soft_and_a_hard_hit_are_different_recordings():
    layers = [("soft.flac", 0.1), ("mid.flac", 0.6), ("hard.flac", 0.97)]
    assert [kit.pick(layers, wanted) for wanted, _ in kit.LAYERS] == [
        "soft.flac", "mid.flac", "hard.flac"]


def test_the_kit_file_is_read_with_its_namespace(tmp_path):
    (tmp_path / "drumkit.xml").write_text(
        '<drumkit_info xmlns="http://www.hydrogen-music.org/drumkit"><instrumentList>'
        "<instrument><name>Snare 1</name><layer><filename>1.flac</filename>"
        "<min>0</min><max>0.5</max></layer></instrument></instrumentList></drumkit_info>",
        encoding="utf-8")
    assert kit.instruments(tmp_path / "drumkit.xml") == {"Snare 1": [("1.flac", 0.25)]}


def test_the_site_serves_what_the_builder_makes():
    """It serves an allow-list of endings, and a sample it refuses is a silent fall back to the
    synthetic kit."""
    static = pytest.importorskip("rambass.hosted.static")
    assert static.is_servable("kit/kit.json") and static.is_servable("kit/snare-2.flac")


def test_no_drum_borrows_the_closed_hat_for_the_foot():
    """The kit has no foot hi-hat. A shorter closed one sounded the same, so the grid makes
    its own."""
    assert "hihat_pedal" not in kit.DRUMS
