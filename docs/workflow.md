# Workflow

From a blank folder to annotated PDFs. Each step can be re-run safely: what is done is not redone, and manual decisions are kept.

## The working folder

Each exam has its own **working folder**, anywhere on your computer, outside cloud-synced folders (it will hold student data). It is created by `ocram init <folder>` or Initialize in the generation app:

```
my-exam/
├── midterm_CP1-F26.typ                 the exam source (you edit this)
├── midterm_CP1-F26.pdf                 proof-reading exam PDF
├── midterm_CP1-F26_solutions.pdf       solutions PDF
├── class_list.csv                      class list (optional): first name, last name, identifier
├── README.md                           the steps, from writing to grading
├── midterm_CP1-F26_snapshot_<time>.zip the exam as printed (everything but the scans)
├── scans/                              the scanned copies
├── export/                             the exam copies PDF, scores, annotated PDFs, HTML pages
└── build/                              exam.toml (the exam's settings), the style, the layout file, the question texts, the results store, page images
```

Archive an exam by keeping the snapshot zip and `scans/`: unzipped in the folder, the snapshot restores everything else.

All the steps are done in one app in the browser, `ocram gui`: its home screen leads to Create, Grade (`ocram generate-gui`, `ocram correct-gui` open it on one of them) and Aggregate results (the scores of several graded exams in one table, below), and holds the printer and scanner calibration. Create and Grade each remember their own working folder: you can prepare one exam while grading another.

## 0. Calibrate (once per printer and scanner)

Calibration (the Printer and scanner calibration card of the home screen, its Calibrate button): name the printer and scanner, download the one-page test sheet, print it, fill it in as it asks, scan it and read it. It finds the fonts your printer handles, whether its QR code reads back, the outline darkness that survives scanning and the bubble thresholds for your pen and scanner, and benchmarks the local identification models on your handwriting. The settings are saved for your user (`%APPDATA%\ocram\print.toml` on Windows, `~/.config/ocram/print.toml` elsewhere) and used by Build, Make exam copies PDF and Read.

## 1. Create

Create (`ocram generate-gui`, orange):

1. Choose a folder with no exam source (empty, or with just the class list) and **Initialize** it: course code and title, exam, term. This writes the exam source (an empty exam, the header only; or, with **Demo template**, one example question of each kind to replace; on the command line `ocram init` writes the examples, `ocram init --empty` the empty exam), the folder's own copy of the style in `build/` and a `README.md`.
2. Write the questions, in the app (the **Exam editor** tab: the questions as cards, each a group of sub-questions with their own points (multiple choice, one answer or mark all that apply by the options ticked correct; fill the gaps, open question, drawing), lettered when there are several; code the cards can't take apart, a bracket left open, in a small code editor of its own, with the reason; or the whole file in its Source view; **Import Exam** turns an existing exam, Word, PDF or text, into questions with a language model: a chat model given the copied prompt, or the local model) or in any text editor (see [Writing an exam](../ocram/docs/writing-exams.md)), import the class list (a CSV or Excel export: choose its first name, last name and identifier columns, a student ID or an email address, and the label printed on the sheet), and build the proof-reading exam PDF and the solutions PDF (**Save** in the Exam editor, with **Build on save**, on by default, in the gear's settings; card 2 has **Open editor**), or `ocram build` in the folder.
3. **Make exam copies PDF**: numbered copies, optionally one per student with the name and identifier already printed, plus copies without a name. Each page gets a QR code with the exam, copy and page numbers (the proof-reading exam PDF has only an empty square there). This also writes the snapshot of the exam as printed: grading uses it, so later edits to the source do no harm. Choose **One-sided** or **Two-sided** printing first: two-sided ends a copy that has an odd number of pages with a blank page, so each copy starts on a new sheet. The PDF asks the print dialog for the same, but not every viewer follows it: check the dialog.

## 2. Print

Print `export/<exam>_copies_to_print.pdf`, **not the proof-reading exam PDF**: only the exam copies PDF carries the copy numbers that group scanned pages.

## 3. Scan

Scan the completed exams on the copier, 300 dpi grayscale PDF, in any order and orientation, into the folder's `scans/` (or anywhere: Scan and read copies them there).

## 4. Grade

Grade (`ocram correct-gui`, blue):

1. **Scan and read**: pages are straightened and grouped by copy, multiple choice is read and marked, answers are cropped, and students are identified, from the copy number for copies printed with a name, otherwise from their handwriting with the local vision model (matched to the class list the copies were printed with; another one can be imported there, e.g. for a late enrolment).
2. **Flags**, about the scanned pages: an **unrecognised page** (say which copy and page it is, or ignore it; when its QR code can't be read, the model reads its printed footer, "Copy 17 · page 3/7", and suggests where it belongs), a **duplicate page** (confirm the scan to keep: the one without a scan problem and best aligned is suggested). Resolved flags stay listed, in green. Two warnings have no Resolve, only a new scan clears them: a **missing page** (scan it again and add the file to `scans/`, keeping the old one) and a **scan problem** (a page straightened only approximately: scan it again, and the better scan is used automatically). A first page filed or chosen here is identified at once by the local model. Unclear identifications are shown on the sheets in Identification, and unclear multiple-choice readings as a warning on the answer in Grading.
3. **Identification**: confirm or correct the proposed students, grouped as missing identification data, unclear match, good match and perfect match (Confirm all for the perfect ones). Without a class list (a last resort), you type each student's name, starting from what the model read; the ID is optional then, and stays empty in the scores if the student wrote none.
4. **Grade**, question by question: X marks (1 point) and ~ marks (0.5), comments, with transcriptions of the handwriting and suggested comments from the local model (sketches: no transcription, the comment from the drawing itself; fill the gaps: the whole text in one image, stamps anywhere on it, each gap's transcription listed beside its solution). Also on a tablet: see [Grading on a tablet](#grading-on-a-tablet).
5. **Results**: the score distribution, the letter grades, by a fixed scale or on a curve (A from a hard threshold, F below another, then each letter a share of the other students), the default of Settings or the exam's own, set here and kept in `exam.toml` and the sheets.
6. **Export**: three tabs. *Documents*: the summary table (OpenOffice `.ods`, Excel or CSV; a workbook can have a sheet of letter grades and a Charts sheet, statistics and charts, and open when done), the annotated PDFs, one per student (the percent score and the letter grade if chosen), and the bookmarked answers PDF, to `export/`; each export leaves the other documents as they were; the choices are remembered. *HTML*: a web page per student (below). *Statistics*, when recorded. Each export also adds the results to the snapshot.

### Grading on a tablet

- **Turn it on first**: *Tablet grading* in Settings, Tablet tab (off by default: the app then listens on this computer only). It applies at the next start, so restart OCRam after switching it on.
- **Pairing**: click the tablet button in the Grading header (with the switch off, it says where to turn it on) and scan its QR code with the tablet (or open the address shown under it). Devices not paired can reach the app only while that dialog shows a code. Pairing lasts until the app stops; Revoke ends it earlier. `--local-only` (e.g. `ocram correct-gui --local-only`) keeps the app on this computer only, with no tablet, whatever the setting.
- **Network**: the tablet and the PC must be on the same network, with the port (8080) open. The connection is plain HTTP, so use it on a trusted network.
- **What the tablet shows**: Grading only, with larger buttons and icons. The footer is a row of icons: an eye (hide confirmed), a person (names), full screen, a double arrow (larger crops), fast forward (open the next answer on confirm).
- **Marking**: marks are placed with the finger or the pen. With the finger tool a tap does nothing, to look without marking. The zoom tool opens the answer at full width (pinch with two fingers to enlarge it); the page itself has no pinch zoom or pull-to-refresh.
- **Moving around**: two fingers swiping sideways change the answer (left: the next one), up or down change the item (up: the next one).
- **Writing on an answer**: the pen tool opens the answer in a dialog for writing over it with the stylus, in red ink. Fingers don't write: one finger moves the view, two zoom. A fine eraser and undo work until Save; afterwards, Grading's eraser removes the saved handwriting whole.
- **One grader**: Grading is open on one device at a time, the last one that opened it; the other shows a lock with **Grade here**, which takes it back with the marks made meanwhile.
- **Home screen icon**: the browser menu's **Add to Home Screen** makes an icon (blue, a sheet with a check mark) that opens Grading full screen. The browser doesn't propose the install by itself, because the connection is plain HTTP.
- To see the tablet layout on the PC: `/grade?touch=1`.

### HTML pages for the students

Instead of the annotated PDF, each student can get a web page with their corrected exam: a summary at the top (name, total, the percent and the letter grade if chosen), then the questions one after another, each with the image of the annotated answer and the text of its comments. Only students whose identification is confirmed are exported; the others (not confirmed, absent, typed without an identifier, two with the same file name) are listed in the report with the reason, and nothing is guessed.

- **One file per student** in `export/html/`: self-contained (no network, nothing to install), opened from the disk after downloading it from Moodle or a shared folder. The file name is the **student ID**, as `first-name_last-name_id.html` (the student finds their own file in a shared folder; the names are then public to whoever sees the folder) or a **token** (random, the list of names shows nobody).
- **Password**: by default each page is encrypted and asks for a 6-character password (capitals, digits and a few symbols, typed in any case, spaces ignored). The passwords are derived from a secret key made when the copies are first printed (`build/exam.key`, kept in the exam's snapshot, which is where Grading and Export read it), so exporting again gives the same ones. Each exam copy prints its own password in the top right of page 1 as "Copy ID: XXXXXX" (nothing says what it is: tell the students on the day of the exam to write it down; Reading ignores it). They are also listed in `export/html_access/passwords.csv` (kept on your computer, never uploaded: send each student theirs by email or in class) and shown in the app (Passwords: hold Show to see one, Copy to put it on the clipboard). The Export tab warns when ID file names are chosen without a password.
- **Key**: if the key is lost (an exam made before it was kept in the snapshot and whose results store is lost), a new export makes a new key and the passwords already given out stop working; the app asks before doing it.
- **Size**: a page over 10 MB is reported (Moodle and SharePoint limit files); the images are the lever.
- **What it does not do**: a student who opens their page can take a screenshot, use the browser's developer tools, or give the password away. The page makes copying awkward (one image per question, no right-click menu, nothing printed); it does not prevent it. The password keeps out a classmate who finds the file, not a determined attacker with the file and a lot of computing power, because the password is short so that it can be typed: do not publish the files, give them only to the students (or to a host that controls access).
- The pages are not kept in the snapshot zip (export again to rebuild them, with the same passwords).

The local models (identification, transcription, comments) are chosen in Settings (from the home screen, or the correction tabs).

## 5. Aggregate results (several exams)

Aggregate results (green, on the home screen) joins the percent scores of several exams, each from its own working folder, in one table: students in rows, exams in columns (N/A where a student has no score), with a weight per exam and a final grade. Only exams whose grading is complete can be added. The table is saved as OpenOffice, Excel or CSV; it holds student data, like the other exports.

## Try it without real exams

`tests/synth.py` makes a demo working folder with fake filled-in scans: the template exam, 3 copies, 2 with the name printed and 1 with the name handwritten.

```sh
python tests/synth.py --out ~/ocram-demo
ocram correct-gui      # Scan and read: choose ~/ocram-demo, then Read
```

## Student data

Scans, class lists, results and snapshots contain student data. Keep working folders on your own disk, outside cloud-synced folders. The tools refuse a working folder inside the OCRam project and warn about OneDrive locations. All processing, including the vision models, runs on your computer: no student data is sent anywhere (the two network requests you can start are listed in the Student data page). Details: [Student data](student-data.md).
