"""OCRAM works offline only: no package with telemetry or network clients gets loaded
(PyMuPDF 2.0 pulled in onnxruntime, whose telemetry hung the demo at exit: pinned below 2)."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = ("onnxruntime", "pymupdf4llm", "pymupdf.layout")


def test_no_telemetry_packages_loaded():
    # a fresh interpreter: every ocram module, the two apps included
    code = ("import pkgutil, sys, ocram, importlib\n"
            "for m in pkgutil.walk_packages(ocram.__path__, 'ocram.'):\n"
            "    importlib.import_module(m.name)\n"
            f"print(sorted(n for n in sys.modules if n.split('.')[0] in {FORBIDDEN!r} or n in {FORBIDDEN!r}))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "[]"
