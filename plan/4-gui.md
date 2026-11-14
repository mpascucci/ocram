# Part 4: GUI (local web app)

Status: implemented (2026-10-22, revised 2026-10-24) in `omr/grading.py`, `omr/assist.py`, `omr/export.py`, `omr/snapshot.py` and `omr/gui/`; tested on synthetic sheets with a fake model (`tests/test_part4.py`, `tests/test_gui.py`). Where the code differs from this plan, see "As built" at the end. Overview in [`optical_reading.md`](optical_reading.md).

A local web app built with **NiceGUI**, for one user at a time on `127.0.0.1`. It is used to fix what the first pass flagged, and to grade every item **question by question** across all students by placing red-pen error marks on the answers. It also exports the scores and the annotated PDFs.

**Input/output:** the results store and crops from [part 3](3-optical-reading.md). The GUI only reads and writes the store; it never re-runs the image processing.

## Scoring model

- Each item (question or part) has a **max** and a **weight**, set by `\grading` in the LaTeX source (part 1 §1.4) and editable in the GUI.
- The corrector marks errors on the answer: **X = 1 error**, **~ = 0.5 error**.
- Item score = `(max − sum of errors) / max × weight`, floored at 0.
- Exam score, normalized: `score % = (sum of item scores) / W × 100`, where W is the total weight of the regular items (any number, not necessarily 100). Bonus items (`\grading*`) add their score to the sum but not their weight to W, so the score can exceed 100%. `scores.csv` has the item scores, the raw sum, and the percentage.
- Multiple-choice items arrive with automatic marks (part 3), and are reviewed like any other item.

## Screens

### Review queue

Everything flagged in parts 2 and 3, one item at a time, with the image next to the reading:

- **Unidentified sheet:** the crop of the FIRST NAME, LAST NAME and EMAIL boxes, next to the roster ranked by match score (best on top, with the score). Enter picks the top candidate; otherwise click another or search the roster by name or email. Students already assigned to another sheet are greyed out.
- **Identification check (optional):** a fast pass over the sheets that were matched automatically, crop next to the chosen name, to catch a rare wrong match.
- **Doubtful bubbles:** the question crop with each bubble's reading shown. Click the bubbles to set the answer; the automatic marks are recomputed.
- **Page problems:** missing, duplicated or out-of-order pages, failed alignment. Reassign a page to a sheet, or mark the problem as handled.

The queue shows how many items are left.

### Grading by question

The main screen.

- Pick an item (e.g. `q3b`). The solution from the solutions PDF is shown at the top, with the item's max and weight.
- Answers from all students follow one after the other (one answer per student, at readable size; an answer made of several areas is shown stacked), or one at a time with next/previous. A button shows the full page, for students who wrote outside the area.
- **Placing marks:** click on the answer to put a mark at that spot. The active tool is X or ~, switched with keys `1` and `2` (or a toolbar). Marks are drawn in red on an SVG layer over the image (NiceGUI `interactive_image`); click a mark to delete it, or drag it to move it.
- **Comments:** a separate **comment tool** (next to X and ~): click on the page where the comment belongs, a comment text box opens; type the text, pick one from the item's saved comments, or fill it with **Suggest comment** (see below). Comments are saved for reuse in the same item. Each comment has a display mode, chosen by the corrector per comment (see "Comments in the returned PDF").
- The item score of each answer updates live (`3.5 / 4 → 8.75 pts`).
- An answer can be marked as **done** with no errors (full points) in one key press; progress shows how many answers are done.
- **Names hidden by default**; a toggle shows them.
- Filters: not done yet, by score, by comment.

### Handwriting transcription and comment suggestions

Decisions (2026-10-22). Both use the local vision model through Ollama (models chosen in Settings, see As built), run only when the corrector asks, and never set a score: marks are always placed by the corrector.

- **Transcribe** (button on an answer): transcribes that answer's crop(s) now (a few seconds to tens of seconds on CPU) and shows the text next to the image. Stored, so it's done once.
- **Transcribe this item for all students** (button on the item): runs in the background while the corrector keeps grading; transcriptions appear as they're ready. Answers already transcribed (e.g. in the batch, part 3) are skipped.
- **Suggest comment** (button in the comment text box): asks the model for a short comment addressed to the student, given the question text and reference solution (from `build/exam.json` of the snapshot, parsed from the `.tex` source by `omr/items.py`), the transcription (made first if missing), and the marks the corrector has placed on that answer. The suggestion is only **inserted as text in the comment box**; the corrector edits it and saves it, or discards it. Nothing reaches the student without being saved by the corrector.
- Default prompt: English, neutral and concise (one or two impersonal sentences, e.g. "The loop condition never becomes false."), explaining the error rather than giving the full solution. The prompts are in `omr/prompts.toml`, so tone and language can be changed.
- The model, the prompt version and the raw suggestion are stored with the comment, for traceability.

### Overview

Table of students × items with scores, totals, and status (done, ungraded items, open flags). Editing an item's max or weight here updates all scores. Buttons to export.

## Exports

- **`scores.csv`**: one row per student: first name, last name, email, the score of each item, raw sum, and percentage (normalized, see Scoring model). Ready for the gradebook.
- **Annotated PDFs**, one per student, to return the graded work: the original scanned pages, with each mark drawn in red where it was placed, the comments (below), the item score in the margin next to each answer, and a summary of all scores on the first page. Marks and comments are stored in page coordinates (part 3), so they're drawn on the original scan with the inverse of the alignment transform. Built with PyMuPDF.

### Comments in the returned PDF

The corrector chooses the display mode of each comment (a default per item can be set):

- **Inline:** a PDF text annotation at the spot where the comment was placed: small red text in a box, readable on the page and printable (also stored as a real PDF annotation, so viewers show it as a comment).
- **Numbered:** a small stamp `[1]`, `[2]`, … at the spot, numbered in reading order across the student's pages, with the full text on a **feedback sheet** appended at the end of the student's PDF. The sheet lists, per item: the score (`3.5 / 4 → 8.75 pts`), then the numbered comments of that item. Good for longer explanations or crowded pages.

Both modes can be mixed in the same PDF. The feedback sheet is only added if the student has at least one numbered comment; the score summary stays on the first page.

## Staying offline

- NiceGUI binds to `127.0.0.1` only; no tunnels, no cloud features.
- Turn off anything that loads from the internet (NiceGUI serves its own assets locally; check the browser's network tab that nothing leaves the machine).

## Launch

```
omr-correct-gui                                  # or python -m omr correct-gui
omr-correct-gui --work <exam folder>/build/read  # a given read folder
```

Opens the browser on `http://127.0.0.1:8080/scan` (`--port`, `--no-browser`; `--model`, `--ollama-url` for the local model).

## As built

Differences from the plan above, as of 2026-10-24 (decisions taken with the user; this section describes the current state).

### Working folder and snapshot

- Each exam has a **working folder** (`omr/examfolder.py`; made by `omr init` or Initialize in the generation app). Its root keeps what the teacher opens: `<name>.tex`, `<name>.pdf` and `<name>_solutions.pdf`, the class list (optional), `makefile`, `README.md`, the snapshot zip, `scans/`, `export/`, `build/`.
  - `export/`: `exam.toml` (source, class list, `copies_made`), `<name>_copies_to_print.pdf`, the scores CSV (`<course code>_<title and term>_scores.csv`, e.g. `CP1_Midterm_Exam_Fall_2026_scores.csv`), `correction-pdf/` (one annotated PDF per sheet, drawn on the aligned page images).
  - `build/`: the style (`latex/heading_modern.tex`), the layout file, LaTeX auxiliary files, `copies.csv`, `read/` (the results store `results.sqlite`, page images, crops, `exam/`). LaTeX runs in `build/` on `../<name>.tex`; the PDFs are then moved to the root.
- **Snapshot** (`omr/snapshot.py`): `<name>_snapshot_<date-time>.zip` at the root, the whole exam except the scans; its entries are paths of the working folder, so unzipping it there restores everything.
  - **Make exam copies PDF** writes a new one: the root files, `export/` (`exam.toml`, the exam copies PDF) and `build/` except `read/`, plus `build/exam.json`, written only in the zip, not in the folder (creation time, heading, pages, copies, the list of these entries, every item's text, solution, max and weight).
  - **Each Export** (Results tab) rewrites it, copying those entries unchanged (same bytes) and adding or replacing only `build/read/results.sqlite`, the scores CSV and `export/correction-pdf/`.
  - **Read** unpacks the exam as printed into `build/read/exam/` and grades only from it (items from `exam.json`), so editing or rebuilding the exam after printing changes nothing; the store records the snapshot (`meta.snapshot`). Without a store in `build/read/`, Read takes the last exported one from the zip, and writes missing page images again with the recorded transforms (identical pixels: marks keep their place) and missing crops.
  - A new print replaces the snapshot until scans have been read (store, or results in the zip), then is refused.
- (Removed on 2026-11-14, plan 17 section 8: only the current layout is read.) Older folders still work: files at the root (layout file, `copies.csv`, `latex/`) are found there; a root `exam.toml`, `work/` or `processing/`, a snapshot in `export/`, and `export/exam_info/` are moved where they now belong. Folders without a snapshot are read with a layout file of the folder.

### The two apps

- **Exam generation** (`omr/gui/generate.py`, orange, `omr-generate-gui` or `python -m omr generate-gui`, port 8081), one page: 1. working folder (folder browser of this computer; refused inside the project, OneDrive warning); 2. exam source: choose a `.tex` of the folder or, for a folder without one, **Initialize** (the source from `omr/templates/exam-template.tex`: course code and title, exam (Midterm, Final, Partial, Quiz, In-class assignment, optional number), term (Fall, Spring, Summer) and year, file name following them; the codes in the source (`\coursecode`, `\examterm`, `\examcode`: the QR exam identifier, e.g. `CP1-F26-M`) and in `exam.toml`, the running header from them; the style in `build/latex/`, `makefile`, `README.md`, `export/exam.toml`, `scans/`; files already there are kept, none overwritten); 3. class list (optional, CSV/Excel, copied into the working folder); 4. **Build proof-reading and solutions PDFs**, and **Make exam copies PDF** (`export/<name>_copies_to_print.pdf`; with a class list, one copy per student with name and email printed, then N copies without name; `build/copies.csv` records copy → student), which writes the snapshot. A step panel shows progress and the log; a file list links what the teacher opens; the snapshot line says when it was made and whether new copies can still be made.
- **Exam correction** (`omr/gui/app.py`, blue, `omr-correct-gui` or `python -m omr correct-gui`; opens on Scan and read, with the working folder chosen last time). Tabs: Scan and read, Overview, Identification, Flags, Grading, Results, Settings. The header shows, on every tab, what the local model is doing (a job over many answers, one answer, or the identification of Read), with progress and Cancel; one model request at a time, the buttons that use the model are disabled meanwhile.
  - **Scan and read** (`omr/gui/scanread.py`): 1. scanning advice; 2. working folder; 3. a summary of the exam (from the snapshot: course and title, when it was made, pages, graded items, total weight, copies; class list; scans; sheets already read), with buttons to open the folder and `scans/`; 4. a scans folder chooser (files copied into `scans/` if elsewhere) and a class list file chooser (copied into the working folder); 5. **Read** = part 2 on the new scan files, then part 3, with the exam of the snapshot and the identification models of Settings. Copies listed in `copies.csv` are confirmed from their copy number (`read.apply_printed`; a decision taken in the GUI is kept), so only the copies without name go to the model.
  - **Overview**: progress cards; a compact items table, page wide: Item | Max | Weight | Graded (✅ when all graded) | Transcribed (green when all transcribed, – without written answers) | Grade | Question, with divider rows for LaTeX sections (orange) and questions with parts (blue); max and weight editable. **Transcribe all / Comment all** run the local model over every item and student in the background.
  - **Identification** and **Flags** are separate pages rather than one review queue. The student list of a sheet does not offer the students already confirmed on another sheet.
  - **Flags last until their cause is gone** (2026-10-25; no "Resolved" button): a page not recognised (one flag, `unrecognised`, with the reason: QR code not readable, not a page of this exam, no corner markers, no copy number) or scanned twice (`duplicate`), until the user files it under a copy and page or ignores it with **Assign** (dialog: open the scan file, header and footer crops, copy and page pre-filled from what the identification model read on the footer during Read ("Copy 17 · page 3/7", since 2026-10-25; "Read the footer" asks again), else the neighbouring pages or the missing ones, the chosen copy's student and pages, Ignore this page; ignored pages listed below the flags, can be taken back); a missing page, until it is scanned or assigned; an ambiguous bubble or several answers, until the answer is marked done in Grading. Assigning or ignoring invalidates what was read from that page (bubbles, automatic marks, crops, transcriptions; for page 1 the identification unless confirmed): the next Read reads it again.
  - **Scans folder = the truth**: Read takes every file in `scans/` (subfolders included), known by content (SHA-256); the files read before and no longer there (deleted, or edited: a new file) are forgotten with their pages. Pages not recognised are read again at each Read (the QR reader improves: several crop margins, blurs and scales).
  - **Grading**: one answer at a time, previous/next (`←`/`→`), previous/next item beside the item selector. An item made of several blanks shows one row per blank: prompt | answer | solution (`items.areas`). Answer images at a fixed scale, shrunk to fit the window. Keys listed in a dialog by `h` (shortcuts off while it is open) (or the link "Press H to show keyboard shortcuts"); `↑`/`↓` previous/next question (the page's own scrolling by these keys is blocked outside text boxes; not Shift+arrows, which select text, nor Ctrl/Cmd+arrows, taken by macOS and the browsers' back/forward); keys with Ctrl, Cmd or Alt are left to the browser. Tools: X, ~, Comment, 0 points, Erase (keys `1`/`x`, `2`, `c`, `0`, `e`; Enter or `d`: the Done switch (not Space, which scrolls the page): on marks the answer graded, off takes it back; the footer's "Open the next answer when done" setting, on by default, opens the next answer). Beside each answer, left to right: the editable transcription with **Transcribe**, then a comment box (a draft saved in the store) with **Auto-generate** (transcribes first if needed, then asks the comment model). The shortcuts are off while their list is shown; a clicked button gives the focus back at once, so they work right after a click. The prompts (`omr/prompts.toml`) are read when the app starts: edit them, then restart (decided 2026-10-25: no reload on change). "For all students: Transcribe / Comment" in the question panel, hidden for items without written answers. The comment dialog has Add and Add and save (saved comments offered as chips). The footer sets the image size on screen and the open-next setting. **Open page** (one button per page of the item) writes the page as scanned to a one-page PDF (`build/read/gui/pages/`, from the scan PDF, turned upright; the aligned image for image scans) and opens it in the OS viewer: viewers can't be told which page to show. Crops of answer boxes (taller than 10 mm: answer lines, code) go 9 mm further down than the box, where students go on writing, without reaching the next answer area; inline blanks keep a margin of at most 4 mm. A crop whose rectangle changed is cut again at the next Read. Only filter: "answers to grade". Dragging a mark and the full-page button are not implemented.
  - **Results**: the sheets table (identification, percentage, answers left to grade), **Export** (to `export/`, then into the snapshot; warnings for unconfirmed identifications and answers not yet graded), Open export folder.
  - **Settings**: one group per use of the local model, each with a model (dropdown of `ollama list`), a timeout (seconds) and a max answer length (tokens, Ollama's `num_predict`): answer transcription (`qwen3.5:4b`, 120 s; also the image size sent to the model: original, 1/2, 1/3), comment suggestions (`qwen2.5-coder:3b`, 10 s), student identification (`qwen3.5:2b`, then `qwen3.5:4b` for the sheets it can't match). Remembered in the user settings file (`omr/gui/settings.py`: `%APPDATA%\omr\gui.toml` on Windows, `~/.config/omr/gui.toml` elsewhere); `--model` overrides the transcription model for one session. A model call that times out is reported (one answer) or skipped and counted (jobs).
- All model prompts are in `omr/prompts.toml` (transcription, identification, comment), loaded by `omr/prompts.py`.

## Open questions

- None blocking.
