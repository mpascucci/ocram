# @TITLE@ – @COURSE@ (@TERM@)

Working folder of this exam, made by `omr init`. It holds everything for the exam: keep it **outside OneDrive** (it will contain student data: class list, scans, grades).

```
@TEX@                     the exam source (you edit this)
@STEM@.pdf                proof-reading exam PDF   } built in build/,
@STEM@_solutions.pdf      solutions PDF        } moved here
makefile, README.md, the class list (optional)
scans/                    the copier files
@STEM@_snapshot_<date-time>.zip   the whole exam except scans/ (archive it with scans/)
export/                   exam.toml, the copies to print, later the results
build/                    LaTeX, the layout file, the results store, page images
```

## 1. Write the exam

Edit `@TEX@`: replace the example questions (each shows one kind of question). Every answer space goes through a solution macro, every graded question or part has `\grading{max}{weight}`, and a question with parts has all its answer space inside the parts. The style and macros are in `build/latex/heading_modern.tex`.

## 2. Build

```sh
make            # @STEM@.pdf (proof-reading exam PDF), @STEM@_solutions.pdf (solutions PDF), build/@STEM@.omr.csv (layout),
                # then removes the LaTeX auxiliary files (kept in build/ meanwhile)
make exam       # proof-reading exam PDF only
make solutions  # solutions PDF only
make clean      # remove the auxiliary files
```

or **Build proof-reading and solutions PDFs** in the generation app (`omr generate-gui`). Check both PDFs after each change.

## 3. Class list and exam copies PDF

In `omr generate-gui` (this folder is its working folder):

- **Class list** (optional): **Import class list** reads a CSV or Excel export of the class; in its dialog, choose the first name, last name and identifier columns (a student ID or an email address: students write it on the exam) and the label printed before the identifier line. Only those three columns are kept, in `class_list.csv`; the label goes into `build/latex/omr-identifier.tex`. Each student then gets a copy with name and identifier printed. Changing the class list deletes the PDFs made with the old one (build and make the exam copies PDF again).
- **Make exam copies PDF**: `export/@STEM@_copies_to_print.pdf`, numbered copies (with a class list: one per student, plus copies without name). It also writes `@STEM@_snapshot_<date-time>.zip`, the whole exam as printed (the source, PDFs, class list, `export/`, `build/` with the style, layout file, and `exam.json`, which exists only in the zip); grading uses it, so editing the source afterwards does no harm; once the scans have been read, new copies are refused. `export/exam.toml` records when the copies were made (`copies_made`).

Print `export/@STEM@_copies_to_print.pdf`, not `@STEM@.pdf`: only the exam copies PDF carries the copy numbers.

## 4. Scan

On the copier: PDF, 300 dpi, grayscale (not black and white), actual size (no "fit to page", no blank-page removal), sheets in any order. Put the files in `scans/`, or anywhere and choose that folder in Scan and read (they are copied into `scans/`). Read reads each file once; a page scanned again can be added as a file of its own, and a file removed from `scans/` is left out with its pages.

## 5. Correct

In `omr correct-gui`, tab **Scan and read**: choose this folder (and the scans folder, if not done yet), then **Read** (aligns the pages, reads the multiple choice, cuts out the answers, identifies the students; named copies from their copy number, the others from their handwriting with the local model, Ollama, matched to the class list the copies were printed with, or to another one imported there). Then:

- **Identification**: confirm the student of each sheet;
- **Flags**: pages not recognised or scanned twice (**Assign**: say which copy and page, or ignore the page), missing pages, doubtful bubbles (they clear when the answer is marked done in Grading); a flag stays until its cause is gone;
- **Grading**: question by question, X (1 error) / ~ (½ error) marks and comments on each answer;
- **Overview**: progress, item max and weight;
- **Results**: scores, then **Export**: the scores (`export/<course>_<title>_scores.csv`) and one annotated PDF per student in `export/correction-pdf/`.

The models used (transcription, comments, identification) are chosen in **Settings**.

Every step can be run again: what is done is kept.

## 6. Archive

Each Export adds the results (the results store, the scores, the annotated PDFs) to the snapshot zip, leaving the exam as printed unchanged. Keep the zip and `scans/`: unzipped here, the zip restores everything else. The grading done since the last Export is only in `build/read/results.sqlite`: export at the end of each grading session.
