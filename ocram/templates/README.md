# @TITLE@ – @COURSE@ (@TERM@)

Working folder of this exam, made by `ocram init`. It holds everything for the exam: keep it **outside cloud-synced folders** such as OneDrive, Dropbox or iCloud Drive (it will contain student data: class list, scans, grades).

```
@SOURCE@                  the exam source (you edit this)
@STEM@.pdf                proof-reading exam PDF
@STEM@_solutions.pdf      solutions PDF
README.md, the class list (optional)
scans/                    the copier files
@STEM@_snapshot_<date-time>.zip   the whole exam except scans/ (archive it with scans/)
export/                   the copies to print, later the results
build/                    exam.toml (the exam's settings), the style, the layout file, the results store, page images
```

## 1. Write the exam

Edit `@SOURCE@` (Typst): in the generation app (the Exam editor tab: each question as a card) or in any text editor (one with a Typst preview, such as VS Code with the Tinymist extension): add the questions after the header (in an exam made from the demo template, replace its example questions, each showing one kind of question). Each question is a `#question-block` holding one or more sub-questions (multiple choice, fill the gaps, open question, drawing), and all the answer space is in the sub-questions; their points, `error-budget:` and `weight:`, are optional (the defaults are in the guide to writing exams). The style is in `build/omr.typ`.

## 2. Build

**Save** in the Exam editor (with **Build on save**, on by default) of the app's Create section (`ocram generate-gui`), or `ocram build` in this folder: `@STEM@.pdf` (proof-reading exam PDF), `@STEM@_solutions.pdf` (solutions PDF), and in `build/` the layout file and the question texts. Check both PDFs after each change.

## 3. Class list and exam copies PDF

In Create (`ocram generate-gui`; this folder is its working folder):

- **Class list** (optional): **Import class list** reads a CSV or Excel export of the class; in its dialog, choose the first name, last name and identifier columns (a student ID or an email address: students write it on the exam) and the label printed before the identifier line. Only those three columns are kept, in `class_list.csv`; the label goes into `build/exam.toml`. Each student then gets a copy with name and identifier printed. Changing the class list deletes the PDFs made with the old one (build and make the exam copies PDF again).
- **Make exam copies PDF**: `export/@STEM@_copies_to_print.pdf`, numbered copies (with a class list: one per student, plus copies without name). It also writes `@STEM@_snapshot_<date-time>.zip`, the whole exam as printed (the source, PDFs, class list, `export/`, `build/` with the style, layout file, and `exam.json`, which exists only in the zip); grading uses it, so editing the source afterwards does no harm; once the scans have been read, new copies are refused.

Print `export/@STEM@_copies_to_print.pdf`, not `@STEM@.pdf`: only the exam copies PDF carries the copy numbers.

## 4. Scan

On the copier: PDF, 300 dpi, grayscale (not black and white), actual size (no "fit to page", no blank-page removal), sheets in any order. Put the files in `scans/`, or anywhere and choose that folder in Scan and read (they are copied into `scans/`). Read reads each file once; a page scanned again can be added as a file of its own, and a file removed from `scans/` is left out with its pages.

## 5. Grade

In Grade (`ocram correct-gui`), tab **Scan and read**: this folder if chosen in Create, else choose it (and the scans folder, if not done yet), then **Read** (aligns the pages, reads the multiple choice, cuts out the answers, identifies the students; named copies from their copy number, the others from their handwriting with the local model, Ollama, matched to the class list the copies were printed with, or to another one imported there). Then:

- **Identification**: confirm the student of each sheet;
- **Flags**, about the scanned pages only: flags to resolve, unrecognised page (say which copy and page it is, or ignore it) and duplicate page (confirm the scan to keep, the best one suggested), with **Resolve**; resolved flags stay listed in green and can be changed. Warnings, missing page and scan problem, have no Resolve: scan the page again into `scans/` (the better scan is used automatically);
- **Grading**: question by question, X (1 error) / ~ (½ error) marks and comments on each answer;
- **Overview**: progress, item error budget and weight;
- **Results**: scores and letter grades, then **Export**: the summary table (`export/<course>_<title>_scores.ods`, `.xlsx` or `.csv`) and one annotated PDF per student in `export/correction-pdf/`, or one web page per student in `export/html/`.

The models used (transcription, comments, identification) are chosen in **Settings**.

Every step can be run again: what is done is kept.

## 6. Archive

Each Export adds the results (the results store, the scores, the annotated PDFs) to the snapshot zip, leaving the exam as printed unchanged. Keep the zip and `scans/`: unzipped here, the zip restores everything else. The grading done since the last Export is only in `build/read/results.sqlite`: export at the end of each grading session.
