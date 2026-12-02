"""Entry point for the folder dialog test (tests/test_pick_path.py): one page with a button
opening pick_path at PICK_START; the path chosen is written to PICK_OUT."""

import os
import sys
from pathlib import Path

from nicegui import ui

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocram.gui import theme  # noqa: E402,F401  (as in the app: it registers a startup handler, so before ui.run)
from ocram.gui.common import pick_path  # noqa: E402


@ui.page("/")
def index() -> None:
    files = {".csv"} if os.environ.get("PICK_FILES") else None
    ui.button("Pick", on_click=lambda: pick_path(os.environ["PICK_START"],
                                                  lambda p: Path(os.environ["PICK_OUT"]).write_text(p), files=files))


ui.run(reload=False, show=False)
