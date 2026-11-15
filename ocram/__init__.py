"""Offline optical reading of the course exams.

Parts (see plan/optical_reading.md):
    1. the exam layout, written by the build (<exam>.omr.csv)   -> ocram.build, ocram.layout
    2. image processing: print copies, align scans, group pages -> ocram.printing, ocram.scan
    3. optical reading (first pass)                             -> not yet implemented
    4. GUI                                                      -> not yet implemented

Command line: python -m ocram --help
"""

import os

# Offline only: fastapi (a NiceGUI dependency) can export OpenTelemetry data to a
# server named in the environment. Turned off here, before fastapi is imported,
# whatever the environment says (tests/test_offline.py).
os.environ["OTEL_SDK_DISABLED"] = "true"
os.environ["FASTAPI_OTEL_AUTO_CONFIGURE"] = "false"
