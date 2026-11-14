"""The folder dialog (ocram/gui/common.py pick_path): a click selects, a double click or Open enters,
Choose takes the selection, else the folder shown."""

import asyncio
import os
import sys
from pathlib import Path

from nicegui import ui
from nicegui.testing.user_simulation import user_simulation

MAIN = Path(__file__).with_name("pick_main.py")


def run(start: Path, out: Path, scenario, files: bool = False) -> None:
    loaded = {k: m for k, m in sys.modules.items() if k == "ocram" or k.startswith("ocram.")}
    os.environ.update(PICK_START=str(start), PICK_OUT=str(out))
    os.environ.pop("PICK_FILES", None)
    if files:
        os.environ["PICK_FILES"] = "1"

    async def main():
        async with user_simulation(main_file=MAIN) as user:
            await user.open("/")
            user.find("Pick").click()
            await scenario(user)
    try:
        asyncio.run(main())
    finally:
        for k, m in loaded.items():
            sys.modules.setdefault(k, m)


def test_choose_takes_the_folder_shown_without_selection(tmp_path):
    (tmp_path / "a").mkdir()
    out = tmp_path / "out.txt"

    async def scenario(user):
        user.find(kind=ui.button, content="Choose").click()
    run(tmp_path, out, scenario)
    assert out.read_text() == str(tmp_path)


def test_click_selects_and_choose_takes_it(tmp_path):
    (tmp_path / "exam1").mkdir()
    (tmp_path / "exam2").mkdir()
    out = tmp_path / "out.txt"

    async def scenario(user):
        user.find(marker="entry-exam2").click()
        user.find(kind=ui.button, content="Choose").click()
    run(tmp_path, out, scenario)
    assert out.read_text() == str(tmp_path / "exam2")      # selected, not entered


def test_open_enters_the_selected_folder(tmp_path):
    inner = tmp_path / "exam1" / "inner"
    inner.mkdir(parents=True)
    out = tmp_path / "out.txt"

    async def scenario(user):
        user.find(marker="entry-exam1").click()
        user.find("Open").click()
        await user.should_see("inner")
        user.find(kind=ui.button, content="Choose").click()
    run(tmp_path, out, scenario)
    assert out.read_text() == str(tmp_path / "exam1")


def test_file_mode_needs_a_selected_file(tmp_path):
    (tmp_path / "class.csv").write_text("a")
    (tmp_path / "other.txt").write_text("b")
    out = tmp_path / "out.txt"

    async def scenario(user):
        await user.should_see("class.csv")
        await user.should_not_see("other.txt")
        user.find(marker="entry-class.csv").click()
        user.find(kind=ui.button, content="Choose").click()
    run(tmp_path, out, scenario, files=True)
    assert out.read_text() == str(tmp_path / "class.csv")


def test_exam_with_a_snapshot_has_its_own_icon(tmp_path):
    from ocram.gui.common import has_snapshot, is_exam_folder
    (tmp_path / "plain").mkdir()
    (tmp_path / "printed").mkdir()
    (tmp_path / "draft" / "build").mkdir(parents=True)
    (tmp_path / "draft" / "build" / "exam.toml").write_text("source = 'a.typ'\n")
    (tmp_path / "printed" / "midterm_snapshot_2026-11-02_10-00.zip").write_bytes(b"PK")
    assert has_snapshot(tmp_path / "printed") and not has_snapshot(tmp_path / "plain")
    assert is_exam_folder(tmp_path / "draft") and not is_exam_folder(tmp_path / "plain")
    out = tmp_path / "out.txt"

    async def scenario(user):
        icons = [e.props.get("name") for e in user.find(kind=ui.icon).elements]
        assert "folder_zip" in icons and "snippet_folder" in icons and "folder" in icons
    run(tmp_path, out, scenario)


def test_graded_exam_has_a_green_icon(tmp_path):
    from ocram.gui.common import is_graded
    (tmp_path / "plain").mkdir()
    (tmp_path / "graded" / "export").mkdir(parents=True)
    (tmp_path / "graded" / "export" / "CP1_Midterm_scores.csv").write_text("first,last\n")
    (tmp_path / "graded" / "midterm_snapshot_2026-11-02_10-00.zip").write_bytes(b"PK")   # graded wins over the snapshot icon
    assert is_graded(tmp_path / "graded") and not is_graded(tmp_path / "plain")
    out = tmp_path / "out.txt"

    async def scenario(user):
        await user.should_see("A+")
        icons = [e.props.get("name") for e in user.find(kind=ui.icon).elements]
        assert "folder_zip" not in icons
    run(tmp_path, out, scenario)
