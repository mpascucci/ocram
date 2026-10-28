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
2026-10-26 18:16 — Dependencies: pymupdf pinned below 2 (2.0 requires onnxruntime, which has telemetry; it also hung processes at exit); onnxruntime, pymupdf_layout, pymupdf4llm removed from the venv; test that no telemetry package is loaded (tests/test_offline.py)
2026-10-26 18:29 — After the Typst merge: CLAUDE.md and no_git/COMMANDS.md rewritten for Typst (building, skeleton, functions, layout, flags, offline only)
2026-10-26 18:47 — Flags tab: flags to resolve (unrecognised, duplicate page: the best scan suggested and used until confirmed) apart from warnings (missing page, scan problem: no Resolve, gone with a new scan); icons red cross / orange sign / green tick; "Use this page anyway" removed; no page previews in the app: Open (external viewer) on unrecognised pages and scan problems, the unaligned page no longer shown in the assign dialog
2026-10-26 19:04 — #blank: fixed length, half the text width, at the right end of the line (the blanks of a list line up, same images in Grading); text too long wraps, its last word kept with the blank; test exam rebuilt
2026-10-26 19:24 — #blank back to the end of the line (fixed length undone); Grading, one row per blank: images in a column of one width, those longer than 100 mm scaled down to fit
2026-10-26 19:32 — Comment suggestions: the corrector's marks no longer given to the model (describe_marks removed; prompt adjusted by the user)
2026-10-26 19:49 — Grading: Auto-generate renamed Comment; the comment is on the text of the transcription box (empty: transcribed first, into the box); GUI test with fake model answers (tests/gui_main.py)
2026-10-26 19:53 — Step commands removed (omr print, scan, read, pages, calibrate and their omr-<command> scripts): the apps do these steps with the snapshot and the calibration; the command line keeps init, build and the two apps
2026-10-26 20:12 — Comment suggestions: Variety slider in Settings (the model's temperature, 0-1, default 0.7: another comment at each click); transcription and identification stay at temperature 0
2026-10-27 08:37 — started GUI redesign plan
2026-10-27 13:58 — Ghostscript removed: two font embeddings (as built, pages as images); calibration sheet with one font column, rebuilt; an old 'ghostscript' setting loads as images
2026-10-27 14:26 — GUI redesign plan: one app with a home screen (generation or correction) added
2026-10-27 15:56 — #sketch(height:): an answer frame without lines (min of the height and one page; build warns past the bottom margin); not transcribed, comment from the drawing with the transcription model ([sketch_comment] prompt); template with a flow chart question
2026-10-27 16:12 — GUI redesign plan, step 0 decided: one app with three sections (generation, correction, calibration), only the pages at / move (/generate, /overview), one shared settings dict and Settings page
2026-10-27 16:15 — GUI redesign plan, step 0: shortcut commands kept (plus calibrate-gui), home screen with the section cards only, one working folder shared by generation and correction
2026-10-27 16:28 — One app (GUI redesign step 0): omr gui with a home screen and three sections, Generation (/generate), Correction (/scan, /overview...) and Calibration (/calibration, out of Settings); one settings dict and one working folder for all; generate-gui, correct-gui and the new calibrate-gui open the app on their section; docs updated
2026-10-27 16:40 — Home screen: Generate and Correct buttons at the bottom of their cards; calibration card without details once calibrated, a green tick after its title
2026-10-27 16:40 — Home screen: white text on the Generate and Correct buttons
2026-10-27 16:41 — Home screen: Reset button left of Calibrate (once calibrated): deletes the calibration (print.toml, with the benchmark) after a confirmation
2026-10-27 16:42 — Home screen: calibration card with an orange ! icon when not calibrated (green tick when calibrated), both twice as big
2026-10-27 16:43 — Home screen: calibration card without the 'Not calibrated: exams use the defaults' line
2026-10-27 16:52 — Generation: the Files card replaced by a Process panel on the right (always in view): working folder, exam source, compiled exam (proof-reading, solutions), class list, exam copies; each checked when done and up to date (file dates: an edited source unchecks the PDFs and the copies), a click opens it
2026-10-27 16:54 — Generation: Build button in card 2 (Exam source), disabled without a source; card 4 (Exam copies PDF) hidden without a source
2026-10-27 16:59 — Settings: exams root folder (default the home folder), where the file and folder dialogs start when nothing else is known; an Exams button in the dialogs
2026-10-27 17:01 — Folder dialogs: New folder button (a name, Create: the folder made inside the one shown, then opened)
2026-10-27 17:02 — Headers: a gear button for Settings at the right of every section's header (the Settings tab of the correction header replaced by it)
2026-10-27 17:04 — Fix: Enter in the New folder name creates the folder (the name read in the browser, the key kept from the dialog); a 'Folder created' notice
2026-10-27 17:05 — Windows: the harmless asyncio 'connection forcibly closed' (WinError 10054) error, logged when the browser drops a connection, no longer shown
2026-10-27 17:06 — New folder: the dialog stays on the folder shown, the new folder highlighted in the list
2026-10-27 17:07 — File and folder dialogs: an Update (refresh) button before Up
2026-10-27 17:21 — Generation: Start new button (card 1): forgets the working folder (in correction too; no file touched), the page and the Process panel start again
2026-10-27 17:21 — Generation: Start new moved under the Process checklist
2026-10-27 17:23 — New folder: not highlighted in the list
2026-10-27 17:35 — Correction: a Process panel on the right of every correction page (closed on Grading; checklist button in the header): working folder, exam data file, scans, read, identified, flags; each checked when done, a click opens it; Start new under it. Its drawing shared with generation's (common.process_rows)
2026-10-27 17:36 — App start: if the remembered working folder no longer exists, it is forgotten (as Start new) in generation and correction
2026-10-27 17:39 — Correction header: before any Read (no results store), the tabs other than Scan and read are greyed and not clickable
2026-10-27 17:41 — Fix: the correction tabs open as soon as Read has loaded the exam (redrawn without reloading the page)
2026-10-28 09:57 — Correction: Flags in the Process panel red (flags to resolve) or amber (warnings only); Grading blocked while flags are left to resolve (tab greyed, Overview's Grade buttons disabled, /grade shows a link to Flags)
2026-10-28 09:59 — Correction Process panel: Grading (answers graded; after the flags) and Export results (date of the scores CSV) back in the list
2026-10-28 10:06 — Export results in the Process panel amber when the results changed since the last export (fingerprint of what the export reads, meta key export_hash, written by export_all)
2026-10-28 10:13 — Test: the export fingerprint covers every table the export reads (SQLite authorizer), and a change after the export shows
2026-10-28 10:17 — Unrecognised page dialog: the copy chosen by student (searchable list 'Copy 3 · name (status)', every copy printed or scanned) instead of a copy number
2026-10-28 10:19 — Fix: the unrecognised page dialog shows the choice saved (a page filed by hand was shown as Ignore when it had no aligned image)
2026-10-28 10:22 — A page filed by hand that couldn't be aligned counts as missing (missing-page warning, saying why); a good scan of that page later sets it aside automatically
2026-10-28 10:23 — Flags: a page filed by hand and set aside for a better scan says so ('set aside: a better scan of copy N page P was found') instead of 'ignored'
2026-10-28 10:26 — Grading and the export wait for every student to be confirmed, as for the flags (grading.grading_blocked: tab, Overview, /grade, Export button, Process panel: Identified red while sheets are to confirm)
2026-10-28 10:26 — Correction: the Process panel starts closed on Overview and Results too (as on Grading)
2026-10-28 10:27 — Settings: a grey header of its own (home, title, model indicator), no longer drawn as a correction tab
2026-10-28 10:29 — Results: the export also waits until every answer is graded (grading.export_blocked; answers on pages not scanned don't count); Process panel: Export results 'after grading'
2026-10-28 10:39 — Grading: 0 points is a button left of Done (red while on; key 0) instead of a tool; it strikes the answer through (written lines struck, sketches crossed, multiple choice '0 points' in the margin), in Grading and in the annotated PDFs
2026-10-28 10:43 — Grading: after Done, a 0.4 s pause (the switch seen on) before the next answer opens; the answer images fade in when another answer opens (not the controls; not at the first or last copy)
2026-10-28 10:46 — Grading: previous on the first copy and next on the last no longer redraw the answer
2026-10-28 10:47 — Grading: d / Enter flip the Done switch on screen first (then the pause), and the status badge shows done at once
2026-10-28 10:51 — Correction: Results tab (and /results, Process panel link) blocked until every student is confirmed (grading.ident_blocked).
2026-10-28 10:52 — Grading: item selector arrows are up (previous) / down (next), like the ↑/↓ keys
2026-10-28 11:00 — Identification: confirmed sheets in one line (tick, copy, student, Show, Undo; Show opens the full card, Hide folds it); GUI redesign: open questions decided (plan/GUI_REDESIGN.md, Decisions)
2026-10-28 11:03 — Grading: the question and solution section closed by default, its arrow on the left of the title
2026-10-28 11:06 — Scan and read: the progress of Read in a dialog (opens while it runs, also when coming back to the page; Close once ended; 'Show the last run' reopens it) with a Stop button (stops at the next progress report: after the current page or sheet; what is done is kept, Read resumes)
2026-10-28 11:06 — Read progress dialog: the log in a Log section, closed by default
2026-10-28 11:08 — Read progress dialog: closes by itself 1 s after a run that ended well (failed or stopped: stays open)
2026-10-28 11:13 — Headers: fixed titles 'Exam Correction' (in place of the exam name) and 'Exam Generation' (the workflow line next to it removed)
2026-10-28 11:16 — Generation, Exam source card: a grid of ten exam colours (no free colour picker), remembered in the user settings (gui.toml exam_color), given to the style as sys.inputs accent (titles, numbers, heading band; table stripes follow it)
2026-10-28 11:17 — Generation, Exam source card: the print calibration line removed
2026-10-28 11:21 — Exam colour: 22 colours (11 hues, a light and a dark version each, red, yellow and pink included) in a selector with colour squares instead of the grid; the style writes in a darker shade of a light colour and in dark grey on it
2026-10-28 11:22 — Exam colour: a square showing the colour (with a T) opens a grid of the colours (a hue per column, light above dark), no text; black text on light colours and white on dark ones, in the grid and in the PDFs (sys.inputs accent-light)
