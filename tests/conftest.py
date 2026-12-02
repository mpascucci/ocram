import sys
from pathlib import Path

# make `ocram` (project root) and `synth` (this folder) importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

# GUI settings: a throwaway file, never the user's config (ocram/gui/settings.py)
import os  # noqa: E402
import tempfile  # noqa: E402

os.environ["OCRAM_CONFIG"] = str(Path(tempfile.mkdtemp()) / "gui.toml")
SETTINGS_FILE = Path(os.environ["OCRAM_CONFIG"])
# the exam editor's Save doesn't build (its default does): the tests build when they mean to
SEED = "editor_build_on_save = false\nai_comment_tools = true\n"
SETTINGS_FILE.write_text(SEED, encoding="utf-8")


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def seeded_settings():
    """Every test starts from the seeded settings: one that saves the defaults (or anything else) can't
    change what the next test finds (this made test_settings fail after the Aggregate tests)."""
    SETTINGS_FILE.write_text(SEED, encoding="utf-8")
    yield
