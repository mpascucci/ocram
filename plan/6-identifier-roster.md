# Part 6: student identifier and class list import

**Done (2026-10-26).**

Two items of `no_git/TO_DO.md` done together (decided 2026-10-26): the class list is imported through a dialog that picks the identifier column, and the sheet asks for that identifier instead of always an email. They can't be done separately: a class list holding student IDs would never match sheets that ask for an email.

## Decisions (2026-10-26)

- **Identifier:** each student is known by an identifier, a student ID or an email address, whichever the class list has. In the code, the docs and the layout file the field is called `identifier`.
- **Matching:** unchanged in spirit (`ident.rank`): the distance is the mean over first name, last name and identifier. For the identifier, both the reading and the class list value are cut at the `@` if they have one (only the part before it counts, as today for emails), then compared in lower case without spaces.
- **Printed label:** the sheet says what the class list holds. A macro `\idlabel` (default `Student ID or email`) prints the label before the handwritten line. The roster dialog proposes a label from the chosen column (`Student ID` for an ID column, `Email` for an email column), editable. The generation app writes it to `build/latex/omr-identifier.tex` (`\renewcommand{\idlabel}{...}`), loaded by the style if present like `omr-print.tex`; the exam source is not edited, and a `\renewcommand{\idlabel}` in the source still wins.
- **Original file not kept:** the class list chosen (CSV or Excel) is read once; only `First name`, `Last name`, `Identifier` are written to `class_list.csv` at the root of the working folder (`exam.toml`: `roster = "class_list.csv"`). The original file is not copied (fewer personal data). The snapshot takes it with the other root files, as now.
- **Replacing a class list in the generation app** (risk raised by the user: import a list, make the exam copies PDF, import another list, close the app; the folder then holds list B while the exam copies PDF, `build/copies.csv` and the snapshot hold list A): allowed, after a confirmation that names what goes ("This replaces the class list. The exam PDF, the solutions PDF and the exam copies PDF are deleted and must be made again. If copies were already printed, cancel and keep the current list."). On confirmation `<name>.pdf`, `<name>_solutions.pdf` and `export/<name>_copies_to_print.pdf` are deleted and `copies_made` is reset, so no PDF made with the old list (or the old label) is left to print by mistake, even after the app is closed. Make exam copies PDF writes a new snapshot with the new list. This replaces a separate check of the label at print time.
- **Correction app: the snapshot's class list by default.** Read matches against the class list in the snapshot (the one the copies were printed with), not the folder's. If the folder's `class_list.csv` differs from it, Scan and read shows both (number of students, file) and asks which to use; another list stays possible there (a late enrolment, a corrected spelling), with a confirmation, and the choice is recorded in `exam.toml` (`read_class_list = 'folder'`; not in the results store as first planned: the choice must be possible before the first Read, which creates the store), so later Reads use the same list.

## The import dialog (`gui/common.py`, shared by both apps)

Opened by Browse/Use in the generation app's card 3 and in Scan and read's card 4 (the two choosers become one function).

- **Header row:** a number, pre-set by the guess (the header is searched in the first 10 rows, as now).
- **Preview:** a table of the first 8 rows under the header.
- **Columns:** three selectors, First name, Last name, Identifier, listing the header's names, pre-set by `guess_columns`. Identifier: an ID column first (`ID`, `Student ID`, `Student number`, `Matricola`…), an email column only if there is none.
- **Label:** the printed label, proposed from the identifier column (generation app only; in the correction app the sheets are already printed).
- **Text:** "Students write this identifier on the exam to be recognised: a student ID or an email address, for example."
- **Live checks:** number of students; rows skipped (a missing value) and duplicate identifiers, as now.
- **Excel with several sheets:** a sheet selector (today only the first sheet is read).
- Cancel / Save. Save writes `class_list.csv` and `exam.toml`, and in the generation app `omr-identifier.tex`.

## Changes by module

- `roster.py`: `read_table(path, sheet)` (the current reader, public); `guess_columns(rows) -> (header row, {field: column})`; `write_roster(students, path)`; `Student.email` → `Student.identifier`; `normalize_identifier` (cut at `@`, lower case, no spaces). `load_roster` reads `class_list.csv` only (the column guessing moves to `guess_columns`, for the dialog).
- `latex/heading_modern.tex`: `\idlabel`, the line labelled with it, layout kind `identifier` (was `email`); loads `latex/omr-identifier.tex`. Rebuild the test exam in `tests/data/` and the template demo.
- `prompts.toml` `[identification]`: "IDENTIFIER: a student ID or an email address, handwritten on a line"; JSON field `identifier` (`ident.py` schema).
- `ident.py`, `read.py`, `grading.py`, `export.py`, `printing.py`, GUI pages: `email` → `identifier`. `copies.csv`: column `identifier`.
- `store.py`: columns `email` renamed `identifier` (`students`, `sheets`, `candidates`, `id_readings`) in the schema (no migration: no older exams, see CLAUDE.md).
- `export.py` scores CSV: the identifier column is headed with the label printed on the sheet (e.g. `Student ID`; decided 2026-10-26), so it reads clearly in a spreadsheet. The label is also saved in `exam.toml` (`id_label`), which the snapshot carries; without one, `Student ID or email`.
- Docs: `docs/workflow.md`, `docs/writing-exams.md` (`\idlabel`), CLAUDE.md, `plan/3-optical-reading.md` (Roster section points here), `omr/templates/README.md`.

## Calibration sheet

The identifier sample becomes a student ID (decided 2026-10-26): label `STUDENT ID`, the truth `MARYANNE.OCONNOR26@GMAIL.COM` replaced by `S26104578` (a letter and eight digits, like many student numbers; 1, 4 and 7 are the digits most often confused in handwriting), in `calibrate.TRUTH` (key `identifier`) and `omr/calibration/calibration.tex`; the sheet rebuilt with `make_calibration.py`; `tests/test_calibration.py` updated.

## Tests

- `guess_columns`: ID preferred to email; email alone; title line above the header; no column found.
- `write_roster` / `load_roster` round trip.
- Matching: an ID roster against an ID reading; an email reading against an email roster (part before the `@`); an email reading against an ID roster.
- GUI (simulated user): the dialog in both apps (columns pre-set, Save writes `class_list.csv`); replacing a list in the generation app deletes the three PDFs and resets `copies_made`; the correction app reads with the snapshot's list and asks when the folder's differs.
- The test exam and calibration checks still pass.
