# Proposal: offline optical reading of exams

**Status (2026-11-15): parts 1–5 implemented** (part 5, the calibration, on 2026-10-24) and used on real exams in November 2026; the later plans are `6-…` to `17-…` in this folder. First status: parts 1–4 implemented (2026-10-22, revised 2026-10-24; parts 2–4 tested on synthetic sheets only, the vision model not yet run). Decisions are recorded in each part.

## Goal

After an exam, scan the stack of paper sheets on the department copier and have a local Python tool:

1. identify the student on each sheet, from their handwritten name and email,
2. put each student's pages together, in order,
3. grade the multiple-choice questions automatically,
4. cut the open-answer regions into per-question images, so that answers can be graded question by question across all students rather than paper by paper, with red-pen error marks placed on the answer,
5. produce a CSV of scores ready to load into the gradebook, and an annotated PDF per student to return the graded work.

Constraint: **no online services.** Everything runs locally with open-source libraries. Student data never leaves the machine.

## Why

The current midterms are mostly open questions; only a few are multiple choice. So auto-grading saves only a little time. The bigger gains are **identification and sorting** (no more typing names and IDs by hand) and **grading by question** from cropped images, which is faster and more consistent than flipping through each paper.

## Parts

| Part | What | Produces |
|---|---|---|
| [1. Exam layout](1-exam-layout.md) | name/email character boxes, ArUco corner markers, page QR, hidden grading parameters, LaTeX macros writing positions | proof-reading exam PDF + `<exam>.omr.csv` |
| [2. Image processing](2-image-processing.md) | rasterize scans, detect markers, warp, read page QR, group pages into sheets | aligned page images + `pages.csv` |
| [3. Optical reading (first pass)](3-optical-reading.md) | read name/email boxes and match the roster, read bubbles and place error marks, crop open answers, flag doubts | results store (SQLite), crops |
| [4. GUI](4-gui.md) | two NiceGUI apps: exam generation; correction (fix flags, grade by question with X / ~ marks) | scores CSV, annotated PDFs, snapshot zip |
| [5. Calibration](5-calibration.md) | printer and scanner test sheet: fonts, outline darkness, bubble thresholds, model benchmark | `print.toml` (user settings) |

Each part reads only the outputs of the previous ones, so they can be built and tested separately.

## Order of work

1. ~~Part 1, and check that both builds still compile and that the solutions PDF is unaffected.~~ Done.
2. ~~Part 2 with synthetic "scanned" sheets.~~ Done.
3. ~~Part 3: bubble reading, answer crops, identification (local vision model + roster matching).~~ Done.
4. ~~Part 4 (grading screen first, then review queue, then exports).~~ Done, before the dry run.
5. **Next:** dry run: print a few sheets, fill them by hand with different pens, scan on the actual department copier, tune thresholds, and run the vision model for real.

## Environment

- Development continues on **Windows** (latexmk and a full TeX distribution are there; the WSL environment lacks latexmk and TikZ).
- LaTeX packages needed beyond the current ones: `qrcode`, `tikz` (markers, boxes), `zref-savepos` if used. All are in MiKTeX / TeX Live.
- **Ollama** running locally, with the models chosen in the correction app's Settings tab: identification (default `qwen3.5:2b`, then `qwen3.5:4b` for the sheets it can't match), answer transcription (`qwen3.5:4b`), comment suggestions (`qwen2.5-coder:3b`). Local only: the tools refuse a non-local Ollama address.
- Python ≥ 3.11, in a virtual environment, with a `requirements.txt`: `pymupdf`, `opencv-python` (includes `cv2.aruco` since 4.7), `numpy`, `segno`, `nicegui`, `openpyxl` (Excel rosters). No model training: handwriting is read only by the local vision model.
- The Python package lives in `omr/` at the repo root, tests in `tests/`. The makefile only builds root-level `*.tex`, so these don't interfere.

## Student data

- Scans, the roster, `build/read/` (page images, crops, the SQLite store), `export/` (scores, annotated PDFs) and the snapshot zip (all of these but the page images) contain student data. **Keep them outside this OneDrive folder** (e.g. a local working folder `C:\exams\<exam>\`), so they aren't synced to the cloud. Details and open points in [`plan/student-data.md`](student-data.md).
- Only code, LaTeX sources and synthetic test fixtures live in this folder.

## Future features

- **Easier workflow than the current commands** (the CLI steps). Done for the GUI: the two apps drive the whole process around a working folder (new exam → print → add scans → review → grade → export). The step commands (`omr print`, `scan`, `read`, `pages`, `calibrate`) were removed on 2026-10-26: they skipped the snapshot and the calibration; the command line keeps `init`, `build` and the two apps.

- **Write exams in Markdown instead of LaTeX.** Exams would be written in Markdown with a few conventions for questions, parts, points, multiple choice, solutions and answer space, and converted to the current LaTeX (using the `heading_modern.tex` macros) before the usual build. Everything in parts 1–4 keeps working unchanged, since the markers, boxes, positions and `\grading` all come from the LaTeX macros. Possible routes: pandoc with a Lua filter, or a small Python converter. Not planned yet; to be designed after the optical reading works.

## Out of scope (for now)

- **Automatic grading of handwritten answers.** The local vision model can *transcribe* answers (optional in the batch, on demand in the GUI) and *suggest comments* that the corrector edits and saves (parts 3 and 4), but marks and scores are always set by the corrector.
- **Multiple exam versions with shuffled questions.** The page QR already carries a version field, so this can be added later without a redesign.
