# omr: paper exams, graded on your computer

Write exams in Typst, print numbered copies, scan the stack of completed exams, and grade them on screen. Multiple choice is read automatically, handwritten answers are graded question by question, and students are identified from their handwriting by a local vision model. **Nothing leaves your computer.**

<p align="center">
  <img src="docs/images/generation-app.png" width="32%" alt="The generation app">
  <img src="docs/images/grading-screen.png" width="32%" alt="Grading a question">
  <img src="docs/images/annotated-pdf.png" width="32%" alt="An annotated PDF returned to a student">
</p>

> **Status: early.** Every step works and is tested on synthetic scans, and the printer calibration on a real print and scan. It has not yet been used for a real exam. Expect rough edges; feedback is welcome.

## Why

Paper exams are still the norm for many courses, but grading them is slow, and the tools that speed it up either focus on multiple choice or send your students' work to a cloud service. omr does the whole cycle locally:

- **Open, handwritten answers** are graded on screen, one question at a time across all copies, with marks and comments that end up on each student's annotated PDF. Written code works too.
- **Local AI only**: student identification, handwriting transcription and comment suggestions run on your computer with [Ollama](https://ollama.com). No student data goes to an online service, which matters under GDPR or FERPA.
- **Typst exams**: a light markup language with math and code highlighting, compiled by the Python package itself (no TeX distribution to install). The solutions PDF comes from the same source, and the layout positions are recorded by the style itself, so any question layout can be read.

Related tools: [Auto Multiple Choice](https://www.auto-multiple-choice.net/) (LaTeX, mature, focused on multiple choice), [R/exams](https://www.r-exams.org/) (exams generated in R, with scanning), Gradescope (grading by question, commercial, in the cloud).

## Features

- **Generate**: a local app (in your browser) to start an exam from a template, build the proof-reading exam PDF and the solutions PDF, and make the exam copies PDF.
- **Print**: numbered copies with a QR code on every page; optionally one per student with the name and identifier (student ID or email) already printed.
- **Scan**: any copier, any page order or orientation; pages are straightened and grouped by copy, and pages that can't be recognised are flagged.
- **Read**: multiple choice read and scored, open answers cropped, students identified from the name boxes and the student ID or email (matched to the class list).
- **Grade**: by question, with X / ~ marks, comments, handwriting transcriptions and suggested comments.
- **Export**: the scores (CSV or Excel) and one annotated PDF per student; the exam as printed and its results are archived in one zip.
- **Calibrate**: a one-page test sheet tunes fonts, outline darkness and bubble thresholds to your printer, scanner and pen.

## Quick start

Requirements: Python 3.11+ (Typst, which builds the exams, is installed with the package), and, to identify students and transcribe answers, [Ollama](https://ollama.com) with a vision model.

```sh
git clone <repository URL> omr && cd omr
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install .

ollama pull qwen3.5:2b             # identification (fast)
ollama pull qwen3.5:4b             # identification (strong) and transcription
ollama pull qwen2.5-coder:3b       # comment suggestions
```

Try it on fake filled-in scans, then open the app:

```sh
python tests/synth.py --out ~/omr-demo   # a demo exam with 3 scanned copies
omr gui                                  # home screen: generation, correction, calibration
```

In Correct an exam, choose `~/omr-demo` in Scan and read, then grade; in Generate an exam, start your own exam. `omr generate-gui`, `omr correct-gui` and `omr calibrate-gui` open the app on that section.

Run the tests with `pip install ".[test]"` and `pytest`; they don't need Ollama.

## How it works

0. **Calibrate** once per printer and scanner (`omr calibrate-gui`): a test sheet sets the font, outlines and bubble thresholds.
1. **Generate**: `omr generate-gui` initializes a working folder for the exam; you write the questions with the [exam functions](omr/docs/writing-exams.md), build, and make the exam copies PDF.
2. **Print** the exam copies PDF (not the proof-reading exam PDF: only the exam copies PDF numbers the copies).
3. **Scan** the completed exams into the folder's `scans/`.
4. **Correct**: `omr correct-gui` reads the scans, then you confirm identifications, check flags, grade by question and export.

Details: [Workflow](docs/workflow.md).

## Documentation

- [Workflow](docs/workflow.md): the working folder and each step, from calibration to export.
- [Writing an exam](omr/docs/writing-exams.md): the Typst functions, grading, answer space, building.
- [Design notes](plan/optical_reading.md): how the layout, image processing, reading and apps were designed, and the decisions taken.

## Privacy

Scans, class lists and results contain student data. omr keeps all of it in the exam's working folder on your disk and never sends it anywhere: the app runs on `127.0.0.1` and the models run locally in Ollama. Keep working folders outside cloud-synced folders.

## AI disclosure

This software was written with an AI coding assistant (Claude Code, Anthropic), directed by the author: the design decisions, recorded in [`plan/`](plan/), and the testing on real prints and scans are the author's.

## Licence

To be chosen.

## Author

Marco Pascucci
