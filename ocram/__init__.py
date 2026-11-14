"""Offline optical reading of the course exams.

Parts (see plan/optical_reading.md):
    1. the exam layout, written by the build (<exam>.omr.csv)   -> ocram.build, ocram.layout
    2. image processing: print copies, align scans, group pages -> ocram.printing, ocram.scan
    3. optical reading (first pass)                             -> not yet implemented
    4. GUI                                                      -> not yet implemented

Command line: python -m ocram --help
"""
