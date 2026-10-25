"""The command line: omr <command> and the omr-<command> entry points (omr/run.py)."""

import tomllib
from pathlib import Path

import pytest

from omr import run
from omr.__main__ import main


def test_single_command_help(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--help"], command="scan")
    assert e.value.code == 0
    assert capsys.readouterr().out.startswith("usage: omr-scan ")


def test_entry_points_exist():
    scripts = tomllib.loads(Path(__file__).parent.parent.joinpath("pyproject.toml").read_text())["project"]["scripts"]
    for name, target in scripts.items():
        module, func = target.split(":")
        if module == "omr.run":
            assert callable(getattr(run, func)), name
    assert {"omr-correct-gui", "omr-generate-gui", "omr-init", "omr-print", "omr-scan", "omr-read",
            "omr-pages"} <= set(scripts)
