"""The command line: ocram <command> and the ocram-<command> entry points (ocram/run.py)."""

import tomllib
from pathlib import Path

import pytest

from ocram import run
from ocram.__main__ import main


def test_single_command_help(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--help"], command="build")
    assert e.value.code == 0
    assert capsys.readouterr().out.startswith("usage: ocram-build ")


def test_entry_points_exist():
    scripts = tomllib.loads(Path(__file__).parent.parent.joinpath("pyproject.toml").read_text())["project"]["scripts"]
    for name, target in scripts.items():
        module, func = target.split(":")
        if module == "ocram.run":
            assert callable(getattr(run, func)), name
    assert set(scripts) == {"ocram", "ocram-init", "ocram-build", "ocram-gui", "ocram-generate-gui",
                            "ocram-correct-gui", "ocram-shortcuts"}
