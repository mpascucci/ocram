"""OCRAM works offline only: no package with telemetry or network clients gets loaded
(PyMuPDF 2.0 pulled in onnxruntime, whose telemetry hung the demo at exit: pinned below 2).

fastapi (a NiceGUI dependency) requires opentelemetry-api: the API alone is inert (no-op
providers, no network code); export needs the SDK and an OTLP exporter, forbidden here,
and is turned off by the environment that `ocram/__init__.py` sets."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = ("onnxruntime", "pymupdf4llm", "pymupdf.layout",
             "opentelemetry.sdk", "opentelemetry.exporter")


def test_no_telemetry_packages_loaded():
    # a fresh interpreter: every ocram module, the two apps included; a forbidden
    # name matches itself and its submodules
    code = ("import pkgutil, sys, ocram, importlib\n"
            "for m in pkgutil.walk_packages(ocram.__path__, 'ocram.'):\n"
            "    importlib.import_module(m.name)\n"
            f"print(sorted(n for n in sys.modules if any(n == f or n.startswith(f + '.') for f in {FORBIDDEN!r})))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "[]"


def test_opentelemetry_export_turned_off():
    # set by `import ocram`, overriding an environment that asks for export
    env = {**os.environ, "OTEL_SDK_DISABLED": "false", "FASTAPI_OTEL_AUTO_CONFIGURE": "true"}
    code = ("import os, ocram\n"
            "print(os.environ['OTEL_SDK_DISABLED'], os.environ['FASTAPI_OTEL_AUTO_CONFIGURE'])")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.split() == ["true", "false"]
