# OCRam (OCR exAMs)
_**Paper exams, graded on your computer**_

OCRam handles paper exams from start to finish: write the exam, print numbered copies, scan the stack of completed exams, grade them on a computer or a tablet, and aggregate the results of several exams. Multiple choice questions are read automatically, handwritten answers are graded question by question, and students can be identified from their handwriting by a local AI model. You review each step, and **nothing leaves your computer**.

<p align="center">
  <img src="docs/images/home.png" width="32%" alt="The home screen: Create, Grade and Aggregate results">
  <img src="docs/images/create-editor.png" width="32%" alt="Create: the exam editor, with the proof-reading exam PDF beside it">
  <img src="docs/images/identification.png" width="32%" alt="Identification: students recognised from their handwritten names">
</p>
<p align="center">
  <img src="docs/images/grading-fill-gaps-transcription.png" width="32%" alt="Grading fill-the-gaps answers, each gap transcribed and compared with the solution">
  <img src="docs/images/grading-tablet.png" width="32%" alt="Grading on a tablet (photo to come)">
  <img src="docs/images/aggregate-charts.png" width="32%" alt="Aggregate results: the charts of a course's exams">
</p>

> **Status: alpha.** Every step works and has been tested on synthetic scans and on a few real exams. It is released for testing: expect rough edges; feedback is welcome.

## Why

Paper exams are still the norm for many courses, but grading them is slow, and the tools that speed it up either focus on multiple choice or send your students' work to a cloud service. OCRam does the whole cycle locally:

- **Open, handwritten answers** are graded on screen, one question at a time across all copies, with marks and comments that end up on each student's annotated PDF. Written code works too.
- **Local AI only**: student identification, handwriting transcription and comment suggestions run on your computer with [Ollama](https://ollama.com). No student data goes to an online service, which matters under GDPR or FERPA.
- **Typst exams**: a light markup language with math and code highlighting, compiled by the Python package itself (no TeX distribution to install). The solutions PDF comes from the same source, and the layout positions are recorded by the style itself, so any question layout can be read.

Related tools: [Auto Multiple Choice](https://www.auto-multiple-choice.net/) (LaTeX, mature, focused on multiple choice), [R/exams](https://www.r-exams.org/) (exams generated in R, with scanning), Gradescope (grading by question, commercial, in the cloud).

## Features

- **Create**: a local app (in your browser) to start an exam from a template, build the proof-reading exam PDF and the solutions PDF, and make the exam copies PDF.
- **Print**: numbered copies with a QR code on every page; optionally one per student with the name and identifier (student ID or email) already printed.
- **Scan**: any copier, any page order or orientation; pages are straightened and grouped by copy, and pages that can't be recognised are flagged.
- **Read**: multiple choice read and scored, open answers cropped, students identified from the name boxes and the student ID or email (matched to the class list).
- **Grade**: by question, with X / ~ marks, comments, handwriting transcriptions and suggested comments.
- **Export**: the summary table (OpenOffice, Excel or CSV; in a workbook a sheet of letter grades and one of charts) and one annotated PDF per student, or one password-protected web page per student; the exam as printed and its results are archived in one zip.
- **Aggregate results**: the percent scores of several graded exams in one table, students in rows and exams in columns, with weights and a final grade, saved as OpenOffice, Excel or CSV.
- **Calibrate**: a one-page test sheet tunes fonts, outline darkness and bubble thresholds to your printer, scanner and pen.

## Install

Paste one line, no admin rights needed. **Mac** (and Linux), in the Terminal app:

```sh
curl -LsSf https://raw.githubusercontent.com/mpascucci/ocram/main/install.sh | sh
```

**Windows**, in PowerShell (Start menu, type "PowerShell"):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/mpascucci/ocram/main/install.ps1 | iex"
```

It installs [uv](https://docs.astral.sh/uv/) (a Python installer, which brings its own Python), then OCRam's latest release in an environment of its own, then an OCRam icon on the desktop and in Applications (Windows: the Start menu). The icon opens the app in a window of its own; closing the window stops it. The internet is needed for the installation only: the app itself works offline. Like pip, uv tells PyPI its version and the system's (OS, Python, CPU) when downloading packages; nothing about you or your students. For the offline AI features, install [Ollama](https://ollama.com/download) too: the app's setup wizard does the rest (see [Offline AI features](#offline-ai-features)).

To **update**, paste the same line again. In the app, Settings, Install and update has a *Check for updates* button that tells you whether a newer release exists and shows the line to paste (it installs nothing itself). To **uninstall**, paste the line of `uninstall.sh` (Mac, Linux) or `uninstall.ps1` (Windows):

```sh
curl -LsSf https://raw.githubusercontent.com/mpascucci/ocram/main/uninstall.sh | sh
```

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/mpascucci/ocram/main/uninstall.ps1 | iex"
```

It removes the icons and OCRam, and the settings folder if you say yes; your exam folders are never touched, and uv and Ollama are kept (it prints how to remove them).

### Install from the source

For developers, or on a computer where uv can't run. Requirements: Python 3.11+ (Typst, which builds the exams, is installed with the package), and, for the offline AI features, [Ollama](https://ollama.com) with a vision model (see [Offline AI features](#offline-ai-features)).

```sh
git clone https://github.com/mpascucci/ocram.git && cd ocram
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install .
```

Try it on fake filled-in scans, then open the app:

```sh
python tests/synth.py --out ~/ocram-demo # a demo exam with 3 scanned copies
ocram gui                                # home screen: generate, correct, aggregate, calibration
```

In Grade an exam, choose `~/ocram-demo` in Scan and read, then grade; in Create an exam, start your own exam. `ocram generate-gui` and `ocram correct-gui` open the app on that section.

To start OCRam without a terminal from then on, make a desktop and menu shortcut (or use Settings, Install and update, Shortcuts):

```sh
ocram shortcuts                          # OCRam on the desktop and in the Start menu (Mac: Applications)
```

The shortcut opens the app in a window of its own (Edge or Chrome; otherwise a browser tab), and closing the window stops it. From a terminal, `ocram gui --app-window` does the same.

Run the tests with `pip install ".[test]"` and `pytest`; they don't need Ollama.

### Offline AI features

Some features use language models that run offline, on your computer: reading the students' names, transcribing handwritten answers, suggesting comments and importing existing exams. Everything else works without them. To turn them on:

OCRam starts Ollama by itself (Mac and Windows) when it is installed. The home screen's setup wizard (also in Settings: Setup wizard) does steps 2 to 4 for you: it starts Ollama, downloads a model through it with a progress bar, and sets it for every task. By hand:

1. Install and start Ollama, the program that runs the models: [Download Ollama](https://ollama.com/download) · [Quickstart](https://docs.ollama.com/quickstart).
2. Download at least one [vision model](https://ollama.com/search?c=local&c=vision) to read handwriting. To download, open a terminal and type:
   ```sh
   ollama pull <model name>
   ```
3. Optionally, download [other models](https://ollama.com/search?c=local) for specific tasks, such as commenting answers.
4. Choose each task's model and its parameters in the application settings (the gear, top right).

**Recommended model size**: what your computer runs comfortably depends on its memory (on a PC with an NVIDIA card, the card's own memory). Larger models answer better, but more slowly, and may not load at all. The home screen's Offline AI features card gives the size for your computer, with an estimate of its speed.

| Memory | Model size |
|---|---|
| 8 GB | up to about 4B parameters |
| 16 GB | up to about 9B |
| 32 GB | up to about 20B |
| 64 GB or more | up to about 30B |

**One model for all tasks is faster**: Ollama keeps the current model in memory, and switching to another one means loading it first, which takes several seconds each time (longer on a small computer).

## How it works

0. **Calibrate** once per printer and scanner (Calibrate, on the home screen of `ocram gui`): a test sheet sets the font, outlines and bubble thresholds.
1. **Create**: `ocram generate-gui` initializes a working folder for the exam; you write the questions with the [exam functions](ocram/docs/writing-exams.md), build, and make the exam copies PDF.
2. **Print** the exam copies PDF (not the proof-reading exam PDF: only the exam copies PDF numbers the copies).
3. **Scan** the completed exams into the folder's `scans/`.
4. **Grade**: `ocram correct-gui` reads the scans, then you confirm identifications, check flags, grade by question and export.

Details: [Workflow](docs/workflow.md).

## Documentation

- [Workflow](docs/workflow.md): the working folder and each step, from calibration to export.
- [Writing an exam](ocram/docs/writing-exams.md): the Typst functions, grading, answer space, building.
- [Student data](docs/student-data.md): where OCRam keeps it, where to keep working folders, what stays on your computer.
- [Design notes](https://github.com/mpascucci/ocram/blob/development-history/plan/optical_reading.md): how the layout, image processing, reading and apps were designed, and the decisions taken (the tag `development-history`, frozen on 2026-12-01).

## Privacy

Scans, class lists and results contain student data. OCRam keeps all of it in the exam's working folder on your disk and never sends it anywhere: the models run locally in Ollama, and the app runs on your computer. The only time it contacts the internet is when you click *Check for updates* in Settings: one request to github.com, with no identifier and nothing from your exams or students. By default it also listens on the local network, so that tablets can be paired for grading; with `--local-only` it runs on `127.0.0.1` only. Keep working folders outside cloud-synced folders.

## AI disclosure

This software was written with an AI coding assistant (Claude Code, Anthropic), directed by the author: the design decisions, recorded in [`plan/`](https://github.com/mpascucci/ocram/tree/development-history/plan), and the testing on real prints and scans are the author's. Details, and your responsibility for the grades and the student data: [DISCLAIMER.md](DISCLAIMER.md).

## Contributing

Bug reports, ideas and code are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Never attach real student data to an issue.

## Credits

The photograph in the exam template, `ocram/templates/images/mars.jpg` (Valles Marineris, seen by the Viking orbiters), is by NASA / USGS, JPL catalogue PIA04304, in the public domain; source: Wikimedia Commons, [File:Mars_Valles_Marineris.jpeg](https://commons.wikimedia.org/wiki/File:Mars_Valles_Marineris.jpeg).

The app's typeface, Atkinson Hyperlegible (`ocram/fonts/`), is by the Braille Institute of America, under the SIL Open Font License 1.1 (`ocram/fonts/OFL.txt`); the web font files come from [Fontsource](https://fontsource.org/fonts/atkinson-hyperlegible).

## Licence

OCRam is free software, released under the GNU Affero General Public License, version 3 or (at your option) any later version (`AGPL-3.0-or-later`); the full text is in [`LICENSE`](LICENSE).

© 2026 Marco Pascucci

## Author

Marco Pascucci
