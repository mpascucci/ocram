"""Entry point of the GUI for the tests (NiceGUI user simulation, tests/test_gui.py).

The simulation resets NiceGUI's routes, so the app module is reloaded here to
register its pages again; the work folder comes from OMR_GUI_TEST_WORK.
"""

import importlib
import os
import sys
from pathlib import Path

from nicegui import ui

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import omr.gui.app as gui_app  # noqa: E402

gui_app = importlib.reload(gui_app)
gui_app.setup(Path(os.environ["OMR_GUI_TEST_WORK"]))
ui.run(reload=False, show=False)
