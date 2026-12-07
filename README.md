# OCRam (OCR exAMs)
_**Paper exams, graded on your computer**_

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24756253.svg)](https://doi.org/10.5281/zenodo.24756253)

OCRam handles paper exams from start to finish: **write** the exam, **print** numbered copies, **scan** the stack of completed exams, **grade** them on a computer or a tablet, and **aggregate the results** of several exams. Multiple choice questions are read automatically, it supports open questions, fill-the-gaps, drawings and more. Handwriting is transcribed by a local AI model, used for identification and answers. **You review each step**, and **nothing leaves your computer**.

<p align="center">
  <a href="docs/images/home.png"><img src="docs/images/home.png" width="32%" alt="The home screen: Create, Grade and Aggregate results"></a>
  <a href="docs/images/create-editor.png"><img src="docs/images/create-editor.png" width="32%" alt="Create: the exam editor, with the proof-reading exam PDF beside it"></a>
  <a href="docs/images/identification.png"><img src="docs/images/identification.png" width="32%" alt="Identification: students recognised from their handwritten names"></a>
</p>
<p align="center">
  <a href="docs/images/grading-fill-gaps-transcription.png"><img src="docs/images/grading-fill-gaps-transcription.png" width="32%" alt="Grading fill-the-gaps answers, each gap transcribed and compared with the solution"></a>
  <a href="docs/images/aggregate-charts.png"><img src="docs/images/aggregate-charts.png" width="32%" alt="Aggregate results: the charts of a course's exams"></a>
  <a href="docs/images/grading-tablet.png"><img src="docs/images/grading-tablet.png" width="32%" alt="Grading on a tablet"></a>
</p>

> **Development status: alpha.** Every step works and has been tested on synthetic scans and on a few real exams. It is released for testing: expect rough edges; feedback is welcome.

## Rationale

Paper exams are still the norm for many courses, and the advent of AI recently revived them[^guardian][^axios]. But grading them is an intense process and the tools that speed it up either focus on multiple choice or send your students' work to a cloud service, which is not optimal when privacy is a concern. OCRam does the whole cycle locally:

- **Scanning** the copies is made easy. OCRam reads handwritten names and flags missing pages with clear warnings.
- **Handwritten answers** are graded on screen, one question at a time across all copies, with marks and comments that end up on each student's annotated PDF.
- **Local AI** is used for student identification, handwriting transcription and comment suggestions, all running on your computer with [Ollama](https://ollama.com). No student data goes to an online service, which matters under GDPR or FERPA.
- **Visual exam editor** built in, to prepare and store your exams and question banks. Behind the scenes, OCRam uses a light markup language ([typst](https://typst.app/)) with math and code highlighting, compiled by the Python package itself (no TeX distribution to install).
- **Grading on a tablet** is possible by pairing it with your computer via a QR code (turn it on in Settings first: it is off by default). You can then comment on answers with a stylus.
- **Corrected copies** can be exported as **PDF** or **HTML** documents and uploaded to a learning management system (e.g. Blackboard or Moodle). The HTML export has an **encryption** option that gives each student access to their own copy only.
- **Aggregate** multiple exams, assignments and quizzes to issue a final grade per student.
- **Setup Wizard** helps set up the AI tools via [Ollama](https://ollama.com/download) (see [Offline AI features](#offline-ai-features)). You can start it from OCRam's home screen or Settings.

Related tools: [Auto Multiple Choice](https://www.auto-multiple-choice.net/) (LaTeX, mature, focused on multiple choice), [R/exams](https://www.r-exams.org/) (exams generated in R, with scanning), [Gradescope](https://www.gradescope.com/) (grading by question, commercial, in the cloud).

## Features

The graphical interface of OCRam runs in your browser.

- **Create**: write your exam in OCRam's visual editor, which supports images, math formulae and code syntax highlighting.
- **Print**: numbered copies with a QR code on every page; optionally with the name and identifier (student ID or email) already printed.
- **Scan**: any copier, any page order or orientation; pages are straightened and grouped by copy, and pages that can't be recognised are flagged to re-scan.
- **Read**: multiple choice questions are read and scored, open answers cropped, students identified from the name boxes and the student ID or email (matched to the class list).
- **Grade**: by question, with marks, comments, handwriting transcriptions and suggested comments from a local AI model.
- **Export**: the summary table of the scores and grades (OpenOffice, Excel or CSV) and one annotated PDF per student, or one password-protected web page per student; the exam as printed and its results are archived in one zip file for storage.
- **Aggregate results**: several graded exams, attendance and other graded items in one table, students in rows and exams in columns, with weights and a final grade, saved as OpenOffice, Excel or CSV.
- **Calibrate**: a one-page test sheet tunes fonts, outline darkness and bubble thresholds to your printer and scanner.

## Setup

### Install
Installing needs no admin rights. Paste the following lines:

**Mac and Linux** (in the Terminal app)

```sh
curl -LsSf https://raw.githubusercontent.com/mpascucci/ocram/main/install.sh | sh
```

**Windows**, in PowerShell (Start menu, type "PowerShell"):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/mpascucci/ocram/main/install.ps1 | iex"
```

It installs [uv](https://docs.astral.sh/uv/) (a Python installer, which brings its own Python), then OCRam's latest release in an environment of its own, then an OCRam icon on the desktop and in Applications (Windows: the Start menu). On the Mac, "Applications" is your own `~/Applications` folder, which the Finder sidebar's *Applications* doesn't show: open it with Finder's Go > Home > Applications, or find OCRam with Spotlight. The internet is needed for the installation only: **the app itself works offline**.

If uv can't run on your computer (programs blocked by its administrators, for example), see [Install from the source](CONTRIBUTING.md#install-from-the-source).

Privacy note: Like *pip*, *uv* tells PyPI its version and the system's (OS, Python, CPU) when downloading packages; nothing about you or your students.

### Update

To **update**, paste the same line again.

In the app, Settings, Install and update has a *Check for updates* button that tells you whether a newer release exists and shows the line to paste (it installs nothing itself).

### Uninstall
Paste the line of `uninstall.sh` (Mac, Linux) or `uninstall.ps1` (Windows):


**Mac and Linux**
```sh
curl -LsSf https://raw.githubusercontent.com/mpascucci/ocram/main/uninstall.sh | sh
```
**Windows**
```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/mpascucci/ocram/main/uninstall.ps1 | iex"
```

It removes the icons and OCRam, and the settings folder if you say yes; your exam folders are never touched, and uv and Ollama are kept (it prints how to remove them).

### Offline AI features

Some features use language models that run offline, on your computer: reading the students' names, transcribing handwritten answers, suggesting comments and importing existing exams. Everything else works without them. To turn them on:

OCRam starts Ollama by itself (Mac and Windows) when it is installed. The home screen's setup wizard (also in Settings: **Setup wizard**) does steps 2 to 4 for you: it starts Ollama, downloads a model through it with a progress bar, and sets it for every task. By hand:

1. Install and start Ollama, the program that runs the models: [Download Ollama](https://ollama.com/download) · [Quickstart](https://docs.ollama.com/quickstart).
2. Download at least one [vision model](https://ollama.com/search?c=local&c=vision) to read handwriting. To download, open a terminal and type:
   ```sh
   ollama pull <model name>
   ```
3. Optionally, download [other models](https://ollama.com/search?c=local) for specific tasks, such as commenting answers.
4. Choose each task's model and its parameters in the application settings (the gear, top right).

**Recommended model size**: what your computer runs comfortably depends on its memory and whether a GPU is available. Larger models answer better, but more slowly, and may not load at all. The home screen's Offline AI features card gives the size for your computer, with an estimate of its speed.

| Memory | Approx model size |
|---|---|
| 8 GB | up to about 4B parameters |
| 16 GB | up to about 9B |
| 32 GB | up to about 20B |
| 64 GB or more | up to about 30B |

**One model for all tasks is faster**: Ollama keeps the current model in memory, and switching to another one means loading it first, which takes several seconds each time (longer on a small computer).

**Recommended models**: student identification by handwritten name works well even with very small models. We have successfully tested qwen3.5:2b, for example.

## How it works
OCRam's home regroups the different steps in one place:

1. **Calibrate** once per printer and scanner: print, fill-in and scan a calibration sheet.
2. **Create**: initializes a working folder for a new exam; you write the questions using the visual editor, or directly in a script (see [exam functions](ocram/docs/writing-exams.md)), proof-read, build and make the exam copies PDF. Your **existing exams can be translated** into OCRam's format with the help of your AI chatbot and a pre-filled prompt you can copy in the app.
3. **Print, then scan** the completed exams into the exam folder's `scans/`.
4. **Grade**: Read the scans, then you confirm identifications, check flags, grade by question and export the results.
5. **Aggregate** the results of different exams in one table with summary charts.

Details: [Workflow](docs/workflow.md).

## Documentation

- [Workflow](docs/workflow.md): the working folder and each step, from calibration to export.
- [Writing an exam](ocram/docs/writing-exams.md): the Typst functions, grading, answer space, building.
- [Student data](docs/student-data.md): where OCRam keeps it, where to keep working folders, what stays on your computer.
- [Design notes](https://github.com/mpascucci/ocram/blob/development-history/plan/optical_reading.md): how the layout, image processing, reading and apps were designed, and the decisions taken (the tag `development-history`, frozen on 2026-12-01).

## Privacy

Scans, class lists and results contain student data. OCRam keeps all of it in the exam's working folder on your disk and never sends it anywhere: the models run locally in Ollama, and the app runs on your computer. It contacts the internet in two cases only, both started by you: when you click *Check for updates* in Settings (one request to github.com, with no identifier and nothing from your exams or students), and when an exam you wrote imports a Typst package, which the build then downloads (the package's name and version only). Details: [Student data](docs/student-data.md). By default it listens on this computer only (`127.0.0.1`). To grade on a tablet, turn on *Tablet grading* in Settings (Tablet tab) and restart OCRam: it then also listens on the local network, closed to devices not paired; `ocram gui --local-only` keeps it on this computer whatever the setting. **Keep working folders outside cloud-synced folders**.

## AI disclosure

This software was written with an AI coding assistant (Claude Code, Anthropic), directed by the author: the design decisions, recorded in the [design notes](https://github.com/mpascucci/ocram/tree/development-history/plan), and the testing on real prints and scans are the author's. Details, and your responsibility for the grades and the student data: [DISCLAIMER.md](DISCLAIMER.md).

## Citing

If you use OCRam in your work, please cite it: Pascucci, M. *OCRam: paper exams, graded on your computer*. Zenodo. <https://doi.org/10.5281/zenodo.24756253>. This DOI always points to the latest version; each release also has its own DOI, listed on the Zenodo page. GitHub's "Cite this repository" button (from [`CITATION.cff`](CITATION.cff)) gives the reference in APA and BibTeX.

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


[^guardian]: (2026-11-11). *AI has made it ‘close to impossible’ to assess university coursework, regulator says*. The Guardian. <https://www.theguardian.com/education/2026/nov/11/ai-close-to-impossible-assess-university-coursework-regulator>
[^axios]: 2026-03-14. *Blue books make an “out of step” campus comeback in the AI era*. Axios. <https://www.axios.com/2026/03/14/ai-blue-books-colleges-jobs>