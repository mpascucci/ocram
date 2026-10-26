"""Entry points of the installed package (pyproject.toml, [project.scripts]): one
command per step, omr-<command>, the same as python -m omr <command>."""

from .__main__ import main


def init() -> None:
    main(command="init")


def build() -> None:
    main(command="build")


def generate_gui() -> None:
    main(command="generate-gui")


def correct_gui() -> None:
    main(command="correct-gui")


def print_copies() -> None:
    main(command="print")


def scan() -> None:
    main(command="scan")


def read() -> None:
    main(command="read")


def pages() -> None:
    main(command="pages")


def calibrate() -> None:
    main(command="calibrate")
