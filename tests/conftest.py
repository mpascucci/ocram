import sys
from pathlib import Path

# make `ocram` (project root) and `synth` (this folder) importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

# GUI settings: a throwaway file, never the user's config (ocram/gui/settings.py)
import os  # noqa: E402
import tempfile  # noqa: E402

os.environ["OCRAM_CONFIG"] = str(Path(tempfile.mkdtemp()) / "gui.toml")
# the exam editor's Save doesn't build (its default does): the tests build when they mean to
Path(os.environ["OCRAM_CONFIG"]).write_text("editor_build_on_save = false\nai_comment_tools = true\n", encoding="utf-8")
