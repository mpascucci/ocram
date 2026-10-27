"""The command line: omr <command> and the omr-<command> entry points (omr/run.py)."""

import tomllib
from pathlib import Path

import pytest

from omr import run
from omr.__main__ import main


def test_single_command_help(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--help"], command="build")
    assert e.value.code == 0
    assert capsys.readouterr().out.startswith("usage: omr-build ")


def test_entry_points_exist():
    scripts = tomllib.loads(Path(__file__).parent.parent.joinpath("pyproject.toml").read_text())["project"]["scripts"]
    for name, target in scripts.items():
        module, func = target.split(":")
        if module == "omr.run":
            assert callable(getattr(run, func)), name
    assert set(scripts) == {"omr", "omr-init", "omr-build", "omr-gui", "omr-generate-gui", "omr-correct-gui",
                            "omr-calibrate-gui"}
