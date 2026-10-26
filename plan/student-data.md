# Student data: where it lives and how it is handled

Status: recommendations, to confirm. Applies to parts 2–4. Overview in [`optical_reading.md`](optical_reading.md).

## What counts as student data

- the scan PDFs (handwriting, names, emails, answers),
- the roster (names, emails),
- everything under `build/read/` (aligned page images, answer crops, the SQLite results store),
- the exports in `export/`: the scores CSV and the annotated PDFs (and `copies.csv` in `build/`, who got which named copy),
- the snapshot zip at the root of the working folder: it holds the class list (if any) and, after an export, the results store, the scores and the annotated PDFs.

Not student data, and fine to keep in this folder: the LaTeX sources, the exam PDFs, the `.omr.csv` layout files, the Python code, and synthetic test fixtures (generated from fake rosters). In a working folder they sit next to the student data, which is why the whole working folder stays outside OneDrive.

## Recommendation: a local folder outside OneDrive

Keep each exam's working folder in a local folder such as `C:\exams\<exam>\` (made by `omr init` or the generation app; layout in `omr/examfolder.py`):

```
C:\exams\CP1-F26-midterm\
    roster.xlsx                       class list (optional)
    <exam>_snapshot_<date-time>.zip   the whole exam except the scans; after an export, with the results
    scans\                            copier PDFs, as received
    export\                           exam.toml, exam copies PDF, scores CSV, correction-pdf\ (annotated PDFs)
    build\read\                       page images, crops, results.sqlite
```

Why not this OneDrive folder:

- Everything here is synced to the cloud and to every device signed in to the account.
- OneDrive keeps version history and a recycle bin, so deleted files are not really gone for weeks.
- `build\read\` is large (about 0.5 MB per page image, plus crops) and changes constantly, which makes syncing slow.

## Safeguards in the tools

- The working folder (or, on the command line, the read folder) is always chosen explicitly; there is no default inside the project folder.
- The tools warn if the working folder, the read folder or the scans are inside a OneDrive (or other synced) folder, and refuse to run if they are inside this project folder.
- Nothing is sent over the network; no online services are used (see the project constraint).

## Recommended practice

- **Disk encryption:** keep BitLocker on for the laptop (usually on by default for institutional machines).
- **Backup:** the scans are the only irreplaceable input. Keep one copy on a university-approved storage until grades are final (e.g. the copier's original email/USB delivery, or an encrypted USB drive). The grading work is in `build\read\results.sqlite`; each Export copies it into the snapshot zip, so export after grading sessions and back up the zip with the scans: together they restore everything.
- **Retention:** delete the working folder, the snapshot zip and the scans once the grade-appeal period is over, keeping only what the university requires (typically the final scores). To check: the university's retention rule for graded exams.
- **Sharing:** the annotated PDFs are returned to each student individually (e.g. via the LMS), never as a shared folder.

## To decide

- Is the university's OneDrive (institutional Microsoft 365) approved for student exam data? If the university's IT says yes, the exam folder may live in a separate OneDrive folder (not this project folder) for backup, and the warning can be turned off with an option.
- The university's retention period for graded exams.
