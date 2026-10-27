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
if os.environ.get("OMR_GUI_TEST_FAKE_MODEL"):   # fixed answers instead of the local model
    gui_app.transcribe = lambda *a, **k: ("x = input()", 0.1, "test")
    gui_app.suggest_comment = lambda ollama, model, item, answer: (f"Comment on: {answer}", 0.1)
    gui_app.suggest_sketch_comment = lambda ollama, model, item, image, scale: (
        f"Sketch comment by {model}, image {image.shape[1]}x{image.shape[0]}", 0.1)
gui_app.setup(Path(os.environ["OMR_GUI_TEST_WORK"]))
ui.run(reload=False, show=False)
