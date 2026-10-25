import sys
from pathlib import Path

# make `omr` (project root) and `synth` (this folder) importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

# GUI settings: a throwaway file, never the user's config (omr/gui/settings.py)
import os  # noqa: E402
import tempfile  # noqa: E402

os.environ["OMR_CONFIG"] = str(Path(tempfile.mkdtemp()) / "gui.toml")
