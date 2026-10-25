# Part 4 (GUI): implementation progress

Working log so the work can be resumed in a new session. Read `plan/4-gui.md` first (design), then this file. Tick items as they are done; note anything half-done under "Current state".

> Log of the first GUI round (2026-10-22), kept for history: commands and folders have changed since (two apps, working folder with `build/`, `export/` and the snapshot zip). The current state is in `plan/4-gui.md`, "As built".

## Decisions for this round (2026-10-22, user)

- Scope of the first GUI: **review + grade + export**. `print`, `scan`, `read` stay on the command line.
- NiceGUI may be installed in the venv (`%USERPROFILE%\venvs\omr`).
- Real model calls allowed while testing, **only `qwen3.5:4b`**, only on demo data (`~/Downloads/omr-demo`).
- Scoring: weights add up to any total W; `score % = sum(item scores) / W × 100`, bonus items add their score but not their weight (can exceed 100%). Item score = `(max − errors) / max × weight`, floored at 0; X = 1 error, ~ = 0.5.
- Comments: comment tool places a comment anywhere; mode per comment `inline` (text annotation on the page) or `numbered` (`[n]` stamp + feedback sheet at the end, only if the student has numbered comments). "Suggest comment" only fills the text box; English, neutral, concise.

## Plan (in order)

1. [x] Install `nicegui` (3.18.0), add to `requirements.txt`.
2. [x] `omr/grading.py`: store additions (`comments`, `comment_library`, `answers_done`, `items.comment_mode` in `store.py` SCHEMA_GRADE), scores, mark/comment CRUD, confirm identification, resolve flags; mark kind `0` = no points for the item (blank answer). `omr/assist.py`: transcribe / suggest comment (Ollama). Tests `tests/test_part4.py` (reuse the part 3 fixture).
3. [x] `omr/export.py`: `scores.csv`, annotated PDFs (aligned pages, see Current state), marks, item scores in the right margin, total on page 1, inline comments (FreeText annotations, printable), numbered `[n]` + feedback sheet. Tests in `tests/test_part4.py`; output checked visually.
4. [x] `omr/gui/app.py` + `python -m omr gui --work <work> [--port 8080] [--no-browser]`; overview page.
5. [x] Identification page (crop + ranked candidates + whole roster searchable, confirm / undo, "confirm all clear proposals") and Flags page (page image, resolve, link to grading).
6. [x] Grading page: item select, question + solution, answers one by one (crops; multiple-choice items show the bubbles region), click to place X / ~ / comment, erase tool, "No points", "Done & next", live score, names hidden toggle, keyboard shortcuts.
7. [x] Model buttons: Transcribe (answer), Transcribe item for all (background, progress in the item panel), Suggest (comment dialog). Not yet tried with the real model.
8. [x] Overview: progress cards, items table (max/weight/comment mode editable live), sheets table, Export button (`work/export/`).
   GUI tests: `tests/test_gui.py` (NiceGUI user simulation via `tests/gui_main.py`): pages open, confirm clear proposals, click → X, done & next.
9. [x] Docs: `COMMANDS.md`, `README.md`, `CLAUDE.md`, `plan/4-gui.md` "As built".

## Current state

- Steps 1–8 written; GUI tests (5) cover pages, confirm clear proposals, click X + done, comment dialog + erase, item max edit, resolve flag, export button. Dialogs remove themselves when closed (`open_once`).
- Test gotcha: `user.find("Save")` also matches the label "Saved comments…" and the simulated click picks the lowest id: use `user.find(kind=ui.button, content="Save")`.
- Done since: step 9 (docs). Still open: trying the model buttons with the real model.
- Scratch copy of the demo for GUI testing: `<scratchpad>/gui-demo` (copy of `~/Downloads/omr-demo`; don't modify the user's demo).
- Design choice for exports (deviation from plan/4-gui.md): annotated PDFs are drawn on the **aligned** page images (straightened, upside-down pages fixed), not on the raw scans through the inverse transform: same content, nicer for students, and page coordinates map directly.
