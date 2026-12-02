# Student data

Where OCRam keeps student data, and where you should keep it.

## What counts as student data

Everything in an exam's working folder that comes from the students or names them:

- the scans in `scans/` (handwriting, names, identifiers, answers);
- the class list, `class_list.csv` (names, identifiers such as student IDs or email addresses);
- `build/read/`: the results store, the page images and the answer crops read from the scans;
- `build/copies.csv`: which student got which named copy;
- the exports in `export/`: the scores, the annotated PDFs, the HTML pages and their passwords (`export/html_access/passwords.csv`);
- the snapshot zip at the root of the folder: it holds the class list and, after an export, the results;
- the tables made by Aggregate results.

The exam source, the proof-reading exam PDF and the solutions PDF are not student data, but they sit in the same folder, so the whole folder is handled as student data.

## Keep working folders local

Put each working folder on your own disk, for example `~/Exams/<year>/<exam>/`, and:

- **not inside the OCRam project folder** (a clone of the repository): its files can end up shared or published by mistake. OCRam refuses such a folder.
- **not in a cloud-synced folder** (OneDrive, Dropbox, iCloud Drive, Google Drive...): everything in it is copied to the cloud and to every device signed in to the account, deleted files stay in the version history and the recycle bin, and `build/read/` is large. OCRam warns about OneDrive folders (on the command line, `--allow-synced` silences the warning); it does not recognise the other services, so check yourself. If your institution approves a synced folder for exam data, follow its rules.

To archive an exam, keep the snapshot zip and `scans/` (see [Workflow](workflow.md)); both are student data, so store them as such.

## Nothing leaves your computer

- The vision and language models run locally in Ollama. OCRam accepts only a local Ollama address (`localhost`, `127.0.0.1`, `::1`).
- OCRam uses no online service and has no telemetry; its dependencies are chosen for this, and a test fails if one of them would load a package that reports usage. Two exceptions, both of your choosing. The first: the *Check for updates* button in Settings (Install and update) makes one request to github.com, with no identifier and nothing from your exams or students; it never runs by itself, and nothing is downloaded or installed. The second: an exam source that imports a Typst package (`#import "@preview/..."`) makes the build download it from Typst Universe (the package's name and version only; see [Writing exams](../ocram/docs/writing-exams.md), Building).
- The app runs on your computer. By default it listens on `127.0.0.1` only. If you turn on *Tablet grading* in Settings (Tablet tab, off by default; it applies at the next start), it also listens on the local network, so that a tablet can be paired for grading (plain HTTP: use a trusted network); `--local-only` keeps it on `127.0.0.1` whatever the setting.
- What you send to the students (annotated PDFs, HTML pages) is your choice: the HTML pages are encrypted by default (see [Workflow](workflow.md), HTML pages for the students).
