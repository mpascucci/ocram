"""Entry point of the GUI for the tests (NiceGUI user simulation, tests/test_gui.py).

The simulation resets NiceGUI's routes, so the app's modules are reloaded here to
register their pages again. OCRAM_GUI_TEST_WORK is a work folder with a results store
(correction), or else the working folder of an exam (generation), kept in memory only.
"""

import importlib
import os
import sys
from pathlib import Path

from nicegui import ui

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ocram.gui.app as gui_app  # noqa: E402
import ocram.gui.calibration as gui_calibration  # noqa: E402
import ocram.gui.editor as gui_editor  # noqa: E402
import ocram.gui.generate as gui_generate  # noqa: E402
import ocram.gui.importexam as gui_importexam  # noqa: E402
import ocram.gui.main as gui_main  # noqa: E402
import ocram.gui.modelsetup as gui_modelsetup  # noqa: E402
from ocram.examfolder import results_db  # noqa: E402

gui_app = importlib.reload(gui_app)
# the pages after the app (they import its names), the helpers they share first
import ocram.gui.aggregate_page as gui_aggregate_page  # noqa: E402
import ocram.gui.answer_views as gui_answer_views  # noqa: E402
import ocram.gui.export_page as gui_export_page  # noqa: E402
import ocram.gui.flags_page as gui_flags_page  # noqa: E402
import ocram.gui.grade_page as gui_grade_page  # noqa: E402
import ocram.gui.grading_scale as gui_grading_scale  # noqa: E402
import ocram.gui.ident_page as gui_ident_page  # noqa: E402
import ocram.gui.overview_page as gui_overview_page  # noqa: E402
import ocram.gui.page_helpers as gui_page_helpers  # noqa: E402
import ocram.gui.results_page as gui_results_page  # noqa: E402
import ocram.gui.settings_page as gui_settings_page  # noqa: E402
for module in (gui_answer_views, gui_grading_scale, gui_page_helpers, gui_overview_page, gui_ident_page, gui_flags_page,
               gui_grade_page, gui_results_page, gui_export_page, gui_settings_page, gui_aggregate_page):
    importlib.reload(module)
# modelsetup too: a test may have imported it with an earlier app module (its `A`, without the fakes)
for module in (gui_calibration, gui_importexam, gui_generate, gui_editor, gui_main, gui_modelsetup):
    importlib.reload(module)
if os.environ.get("OCRAM_GUI_TEST_FAKE_MODEL"):   # fixed answers instead of the local model
    gui_page_helpers.transcribe = lambda *a, **k: ("x = input()", 0.1, "test")
    gui_page_helpers.suggest_comment = lambda ollama, model, item, answer: (f"Comment on: {answer}", 0.1, False)
    gui_page_helpers.suggest_sketch_comment = lambda ollama, model, item, image, scale: (
        f"Sketch comment by {model}, image {image.shape[1]}x{image.shape[0]}", 0.1, None)
if os.environ.get("OCRAM_GUI_TEST_FAKE_OLLAMA"):   # the model setup dialog: a running Ollama, one model or none

    class FakeOllama:
        def models(self):
            return set() if os.environ["OCRAM_GUI_TEST_FAKE_OLLAMA"] == "empty" else {"have:4b"}

        def capabilities(self, model):
            return {"completion", "vision"}

        def pull(self, model, progress=None, stop=None):
            for done in (0, 50, 100):
                if progress:
                    progress("pulling", done, 100)
    gui_app.ollama = lambda use="": FakeOllama()
work = Path(os.environ["OCRAM_GUI_TEST_WORK"])
if results_db(work).exists():
    gui_app.setup(work)
else:
    gui_app.setup()
    gui_app.CTX.settings["generate_dir"] = gui_app.CTX.settings["correct_dir"] = str(work)
ui.run(reload=False, show=False)
