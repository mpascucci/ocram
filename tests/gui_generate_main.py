"""Entry point of the exam generation app for the tests (NiceGUI user simulation,
tests/test_gui.py): the working folder comes from OMR_GUI_TEST_WORK."""

import importlib
import os
import sys
from pathlib import Path

from nicegui import ui

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import omr.gui.generate as gui_generate  # noqa: E402

gui_generate = importlib.reload(gui_generate)
gui_generate.STATE["settings"]["exam_dir"] = os.environ["OMR_GUI_TEST_WORK"]
ui.run(reload=False, show=False)
