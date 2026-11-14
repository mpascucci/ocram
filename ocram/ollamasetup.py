"""Setting up the local models (`plan/14-model-wizard.md`): whether Ollama is installed and running,
starting its app without its window (Mac, Windows; on Linux it runs as a service, never started by OCRAM), and the list of
models offered for download (`models.csv`, package data: not a user setting).

Installing Ollama itself stays manual (the official installer): it needs rights OCRAM shouldn't ask for.
"""

import csv
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .ollama import Ollama, OllamaError

MODELS_CSV = Path(__file__).with_name("models.csv")   # the package's list, updated with each release
COLUMNS = ("name", "size", "vision", "download name")


@dataclass
class ListedModel:
    name: str          # shown
    size: float        # billions of parameters
    vision: bool       # reads images: identification and transcription
    download: str      # what `ollama pull` takes, e.g. qwen3.5:4b


def app_paths() -> list[Path]:
    """Where the Ollama app is installed by its official installer, on this system."""
    if sys.platform == "darwin":
        return [Path("/Applications/Ollama.app"), Path.home() / "Applications" / "Ollama.app"]
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return [Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Ollama" / "ollama app.exe"]
    return []


def installed() -> bool:
    return any(p.exists() for p in app_paths()) or shutil.which("ollama") is not None


def state(client: Ollama) -> str:
    """"running" (it answers), "installed" (found, not answering) or "missing"."""
    try:
        client.models()
        return "running"
    except OllamaError:
        return "installed" if installed() else "missing"


def can_start() -> bool:
    """Mac and Windows: OCRAM can start the app; Linux: a service, started by the user (plan 14)."""
    return sys.platform in ("darwin", "win32") and any(p.exists() for p in app_paths())


def start() -> None:
    """Start the Ollama app without its window (it starts its server; its icon stays in the menu bar or
    the tray): Mac `open -g -j` (in the background, hidden); Windows the app, which starts in the tray.
    Raises OSError if the system refuses."""
    app = next(p for p in app_paths() if p.exists())
    if sys.platform == "darwin":
        subprocess.run(["open", "-g", "-j", str(app)], check=True, timeout=15, capture_output=True)
    else:
        subprocess.Popen([str(app)], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def load_list(path: Path = MODELS_CSV) -> tuple[list[ListedModel], list[str]]:
    """The models offered for download (the package's list), and a warning for each row that can't be
    read (skipped)."""
    models, warnings = [], []
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    except (OSError, csv.Error) as e:
        return [], [f"{path.name} can't be read: {e}"]
    for n, row in enumerate(rows, start=2):   # the header is line 1
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        try:
            name, download = row["name"], row["download name"]
            if not name or not download:
                raise ValueError("a name and a download name are needed")
            models.append(ListedModel(name, float(row["size"]), row["vision"].lower() in ("yes", "true", "1"),
                                      download))
        except (KeyError, ValueError) as e:
            warnings.append(f"{path.name}, line {n} skipped: {e}")
    return models, warnings

