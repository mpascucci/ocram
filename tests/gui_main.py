"""Entry point of the GUI for the tests (NiceGUI user simulation, tests/test_gui.py).

The simulation resets NiceGUI's routes, so the app's modules are reloaded here to
register their pages again. OMR_GUI_TEST_WORK is a work folder with a results store
(correction), or else the working folder of an exam (generation), kept in memory only.
"""

import importlib
import os
import sys
from pathlib import Path

from nicegui import ui

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import omr.gui.app as gui_app  # noqa: E402
import omr.gui.calibration as gui_calibration  # noqa: E402
import omr.gui.editor as gui_editor  # noqa: E402
import omr.gui.generate as gui_generate  # noqa: E402
import omr.gui.importexam as gui_importexam  # noqa: E402
import omr.gui.main as gui_main  # noqa: E402
import omr.gui.modelsetup as gui_modelsetup  # noqa: E402
from omr.examfolder import results_db  # noqa: E402

gui_app = importlib.reload(gui_app)
# modelsetup too: a test may have imported it with an earlier app module (its `A`, without the fakes)
for module in (gui_calibration, gui_importexam, gui_generate, gui_editor, gui_main, gui_modelsetup):
    importlib.reload(module)
if os.environ.get("OMR_GUI_TEST_FAKE_MODEL"):   # fixed answers instead of the local model
    gui_app.transcribe = lambda *a, **k: ("x = input()", 0.1, "test")
    gui_app.suggest_comment = lambda ollama, model, item, answer: (f"Comment on: {answer}", 0.1, False)
    gui_app.suggest_sketch_comment = lambda ollama, model, item, image, scale: (
        f"Sketch comment by {model}, image {image.shape[1]}x{image.shape[0]}", 0.1, None)
if os.environ.get("OMR_GUI_TEST_FAKE_OLLAMA"):   # the model setup dialog: a running Ollama, one model or none

    class FakeOllama:
        def models(self):
            return set() if os.environ["OMR_GUI_TEST_FAKE_OLLAMA"] == "empty" else {"have:4b"}

        def capabilities(self, model):
            return {"completion", "vision"}

        def pull(self, model, progress=None, stop=None):
            for done in (0, 50, 100):
                if progress:
                    progress("pulling", done, 100)
    gui_app.ollama = lambda use="": FakeOllama()
work = Path(os.environ["OMR_GUI_TEST_WORK"])
if results_db(work).exists():
    gui_app.setup(work)
else:
    gui_app.setup()
    gui_app.CTX.settings["generate_dir"] = gui_app.CTX.settings["correct_dir"] = str(work)
ui.run(reload=False, show=False)
