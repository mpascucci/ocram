2026-10-26 09:01 — Student identifier (student ID or email) instead of the email, and class list import dialog (class_list.csv, printed label \idlabel, PDFs deleted when the class list changes, the correction app reads with the printed class list) — plan/6-identifier-roster.md
2026-10-26 09:51 — Typst branch: plan decisions (Typst source only, native look, no LaTeX import); typst==0.15.0 added to the dependencies and installed
2026-10-26 10:07 — Typst branch: PDF names (proof-reading exam PDF, solutions PDF, exam copies PDF) in docs, plans, code and labels; export/<name>_copies_to_print.pdf; the proof-reading exam PDF without QR codes (plan)
2026-10-26 10:44 — Typst branch, step 1: first Typst style (omr/typst/omr.typ) and template exam (omr/templates/exam-template.typ); make_markers.py prints Typst arrays
2026-10-26 11:31 — Typst branch, steps 2-3: Python build with Typst (omr/build.py, omr build command), layout and items files from typst.query, items.py from the items file, working folders with .typ sources (no makefile, no LaTeX), QR drawn into the empty square, test exam converted to Typst, tests updated
2026-10-26 12:10 — Typst branch, step 4: calibration sheet in Typst (omr/calibration/calibration.typ, make_calibration.py with the samples from printconfig), fonts bundled with Typst (Libertinus Serif, New Computer Modern, DejaVu Sans Mono)
2026-10-26 12:24 — Typst branch: calibration warns when the sheet's QR code doesn't read; build errors with their location; docs (writing-exams, workflow, README, plan/5) rewritten for Typst
2026-10-26 13:16 — Typst branch: calibration sheet, more space around the bubbles (handwriting and text reached the ring of the first bubble in the first real calibration)
2026-10-26 13:21 — Typst branch: calibration sheet, more padding around the bubbles
2026-10-26 14:06 — Typst branch: #blank runs from just after the text to the end of the line (was a fixed 7 cm at the right margin); test exam rebuilt
2026-10-26 14:24 — Typst branch: default label of the identifier line "ID" (was "Student ID or email"), so that without a class list every student writes the same kind of identifier
2026-10-26 15:05 — Correction app, Scan and read: the Identify students switch says why it is disabled (needs a class list)
2026-10-26 15:10 — Correction app, Scan and read: the existing "No class list" message in red (replaces the hint next to the Identify students switch)
2026-10-26 15:21 — Identification without a class list (fallback): the model's readings proposed, students typed in the Identification tab with suggestions, ID optional (keyed by copy, empty in the scores); the No class list message in red
2026-10-26 15:24 — Correction app, Scan and read: card 4 split into 4. Exam scans and 5. Class list (Read is 6)
2026-10-26 15:35 — Flags, Assign dialog: the confirmation shown before the dialog closes (it crashed after Save: the closed dialog is deleted)
2026-10-26 17:02 — Flags redesign: only page flags (unrecognised, duplicate, missing page, scan problem), each with a one-line explanation, View and Resolve dialogs, resolved ones kept in green; a better scan of a page with a scan problem kept automatically; identification problems shown on the sheets, unclear multiple choice as a warning in Grading
2026-10-26 17:50 — A page filed, kept or taken back in Flags is read at once (no Read needed); Grading shows every copy: a scanned answer not read yet is read on the spot (worst case: the grading controls and Open page), a missing page says "The answer should be on a page that is missing from the scan."
