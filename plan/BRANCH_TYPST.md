# Branch `typst`: notes

Branch created by the user on 2026-10-26 from `main`, to try **Markdown exam sources built with Typst instead of LaTeX**. The plan: `plan/7-markdown-typst.md` (a proposal: discuss its open questions with the user before implementing; it is a big change).

## Rules for this branch

- `CLAUDE.md` and `no_git/` (TO_DO.md...) are shared with `main` (OneDrive symlinks, outside git): **don't edit them on this branch**. Notes, decisions and progress go here. Check the branch by reading `.git/HEAD` (never run git commands: the user does all git by hand).
- CLAUDE.md still describes the LaTeX pipeline of `main`: on this branch, what is decided here and in `plan/7-markdown-typst.md` wins where they differ. When the branch is merged, CLAUDE.md is updated then.
- As on main: log each prompt that modifies the app in `plan/HISTORY.md`; no backward compatibility (no older exams); ask questions one at a time; raise doubts before implementing.

## State at the start of the branch (2026-10-26)

- `main` had just finished part 6, student identifier and class list import (`plan/6-identifier-roster.md`): the identifier line labelled `\idlabel` (`build/latex/omr-identifier.tex`), layout kind `identifier`, `class_list.csv`. The Typst style must reproduce all of it.
- Tests: 75 passed (`~/virtualenvs/omr/bin/python -m pytest`, about 3 min).
- The demo folder (`~/Downloads/omr-demo`) and the first real test folder are in an older format: to regenerate (noted in main's TO_DO).

## What was found (details in plan/7)

- `pip install typst` (0.15.0): compiler in a ~30 MB wheel (Windows, macOS arm64, Linux), 62 MB on disk, vs TeX Live 9.7 GB on this Mac. Compiles in-process in ~0.1 s.
- Positions: `metadata` records with `here().position()` (mm) read back with `typst.query(file, "<omr>", field="value")`: exact. `block(breakable: false)` moves a box that doesn't fit to the next page whole. Solutions PDF: `sys_inputs`.
- The probe was in a throwaway venv in the session scratchpad (gone). `typst` is **not** installed in `~/virtualenvs/omr`: ask the user before adding it (dependency in `pyproject.toml` and `requirements.txt`, pinned to an exact version).

## Decisions so far (with the user, 2026-10-26)

- **LaTeX dropped completely on this branch** (confirmed): no second backend; `main` keeps the LaTeX pipeline if this doesn't work out.
- **The source is Typst for now** (confirmed): `<name>.typ` written with the omr Typst macros. Markdown comes later, as a separate converter Markdown → Typst working only on source files (it writes the `.typ`; the build knows only Typst). Its special syntax is defined then, not now.
- **Typst style in general** (confirmed): macros designed the Typst way (named arguments, e.g. `#question("Title", max: 4, weight: 10)[...]`, grading as options of the question/part, `bonus: true`), not imitations of the LaTeX macros; no convoluted paths to reproduce what LaTeX did. The sheet's function (identification, markers, positions, layout file) stays; its implementation follows Typst.
- **Look: native Typst, not a copy of the LaTeX sheet** (confirmed): don't reproduce today's layout exactly; build the sheet with what Typst does naturally and refine it iteratively with the user. Only the functions the reading needs are kept (identification, bubbles, answer areas, markers, QR code, footer, positions).
- **Order of work** (agreed): 1. Typst style with the template exam (iterated on the look); 2. build in Python (`typst.compile`, layout file from `typst.query`, latexmk/makefile/`omr-print.tex` go, `printconfig`); 3. `items.py` from the `.typ`, generation app, `omr init`, snapshot; 4. hand conversions (test exam, midterms), calibration sheet, tests, docs.
- **Markers and QR code** (agreed): the ArUco markers (DICT_4X4_50, IDs 0–3, 10 mm, 10 mm from the edge) drawn by the Typst style as squares in the page foreground, bit patterns printed as Typst arrays by `make_markers.py`, positions recorded like every element. The QR code: the style leaves an empty 14 mm square and records it; Python draws the code there with segno after compiling (`<exam id>/<copy>/<page>`, in the exam copies PDF only): no white cover any more. The footer "3 / 7" from Typst's page counter; the exam copies PDF stamps "Copy 17 · page 3/7" over it as now.
- **PDF names** (the user's, 2026-10-26): proof-reading exam PDF, solutions PDF, exam copies PDF; always used. Written into CLAUDE.md (section PDF names) from this branch, an exception the user asked for (shared with main). Files: `<name>.pdf`, `<name>_solutions.pdf`, `export/<name>_copies_to_print.pdf` (renamed on this branch).
- **The proof-reading exam PDF has no QR codes** (the user's, 2026-10-26), like the solutions PDF: QR codes only in the exam copies PDF (Typst leaves the empty recorded square; Python draws the codes only there). Its markers, boxes and bubbles stay (it is what the copies are made from).
- **No LaTeX import tool** (confirmed): the existing LaTeX exams (the test exam in `tests/data/`, the template, the user's midterms) are converted to Typst by hand once, as part of this work.

## Next

Open questions settled (5, editing: any editor, e.g. VS Code's Typst extension; a preview in the app later). Start step 1 once `typst` is in `~/virtualenvs/omr` (pinned, user's approval asked).

## Progress

- 2026-10-26: `typst==0.15.0` added to `pyproject.toml` and `requirements.txt`, installed in `~/virtualenvs/omr`.
- 2026-10-26: the three PDF names used across docs, plans, code comments, CLI help and the apps' labels (not in the LaTeX files and makefile, which go); `_to_print.pdf` renamed `_copies_to_print.pdf`; Build button "Build proof-reading and solutions PDFs". Tests: 75 passed. Not done: `no_git/COMMANDS.md` (branch rule).

## To bring to main (the user's, 2026-10-26)

Redone on `main` (not cherry-picked), once the user has committed `typst` and switched: the three PDF names (rename script kept in the session scratchpad: `rename_pdfs.py`), `export/<name>_copies_to_print.pdf`, and the proof-reading exam PDF without QR codes (LaTeX style records the QR square without drawing it; `printing.py` stops covering it with white); CLAUDE.md's PDF names section without the "on the `typst` branch" notes. Then the user merges `main` into `typst`.
