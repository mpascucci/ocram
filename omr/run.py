"""Entry points of the installed package (pyproject.toml, [project.scripts]): one
command per step, omr-<command>, the same as python -m omr <command>."""

from .__main__ import main


def init() -> None:
    main(command="init")


def build() -> None:
    main(command="build")


def gui() -> None:
    main(command="gui")


def generate_gui() -> None:
    main(command="generate-gui")


def correct_gui() -> None:
    main(command="correct-gui")


def calibrate_gui() -> None:
    main(command="calibrate-gui")
