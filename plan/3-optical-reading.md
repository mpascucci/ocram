# Part 3: automatic optical reading (first pass)

Status: **implemented** (2026-10-22), see "As built" near the end; real model calls and thresholds still to be checked on the dry run. Overview in [`optical_reading.md`](optical_reading.md).

> Folder names here are those of 2026-10-22: the `work/` folder is now `build/read/` of the exam's working folder, and the identification models are chosen in the correction app's Settings (defaults `qwen3.5:2b`, then `qwen3.5:4b`). Current layout: `plan/4-gui.md`, "As built".

A fully automatic, non-interactive pass over the aligned pages: identify the student, read the multiple-choice bubbles and place error marks on them, cut out the open answers, and flag everything doubtful for review. Nothing is guessed; doubtful readings go to the GUI ([part 4](4-gui.md)), where the corrector has the last word on everything.

**Input:** `pages.csv` and aligned images from [part 2](2-image-processing.md), `<exam>.omr.csv` from [part 1](1-exam-layout.md), and the roster.
**Output:** the results store (sheets, readings, error marks, flags) and per-question answer crops.

## Roster

**Replaced 2026-10-26 by `6-identifier-roster.md`** (import dialog, `class_list.csv`, a student ID or an email as identifier). The original decisions:

A CSV or Excel (`.xlsx`, first sheet) export with the columns **`First name`**, **`Last name`**, **`Email address`** (decision 2026-10-22); other columns are ignored.

- Column names are compared ignoring case and extra spaces. If a column isn't found under its exact name, a **warning** is printed listing the columns that are there; a close match is used if there is exactly one (e.g. `First Name`, `firstname`, `Email`), and named in the warning so it can be checked. If no column fits, the tool stops with an error.
- The header row is searched in the first rows, since exports sometimes start with a title line.
- Empty rows are skipped; rows missing a name or email, and duplicate emails, are reported.
- Names are normalized for matching: upper case, accents removed (`À → A`), apostrophes and hyphens kept as optional. Emails are compared in lower case.
- Reading `.xlsx` needs `openpyxl` (added to `requirements.txt` with part 3).

## Student identification

The student writes first and last name in character boxes, in capitals, and the email user name on a line followed by a pre-printed `@example.edu`; students with another address cross out the printed domain and write theirs on a second line (part 1 §1.1, as built). **Changed 2026-10-25:** the whole address is handwritten on one line (no printed domain); the model returns `{"first_name", "last_name", "email"}` (column `id_readings.email`); the distance is the mean over first name, last name and the email's part before the @ (the domain is not counted: mostly the same for all students, it would make different students' addresses look alike); the domain detection (crossed out, other line) and `sheets.domain` are gone.

Decisions (2026-10-22): identification uses **only the local vision model** (no character model to train: no `torch`, no EMNIST). The model only **transcribes**; the match is always a deterministic distance computation; and **every match is confirmed by the instructor** in the GUI, also the clear ones. The name boxes stay on the sheet: capitals in boxes are easier to read for the model too.

### Transcription (local vision model)

- Runs on the machine through **Ollama** (`http://localhost:11434`; to decide when implementing: the official `ollama` Python client, added to `requirements.txt`, or plain HTTP with the standard library). No online service is involved; the tool refuses to run if the Ollama address is not local.
- **One call per sheet:** the input is the crop of the identification block of page 1 (name boxes, email line, alternative-domain line), from the aligned page and the layout file positions. The prompt asks for a **transcription only**, never a choice among students: the model is not given the roster, so it can't "see" a roster name that isn't written.
- Output constrained to JSON: `{"first_name": "...", "last_name": "...", "email_user": "...", "other_domain": "..."}`, empty strings for empty or unreadable fields. Thinking off, temperature 0.
- **Escalation, automatic, in two passes** (the model is never switched sheet by sheet: loading a model on CPU is slow, so each model is loaded once):
  1. **Pass 1, `qwen3.5:4b`, all sheets.** Each sheet is read on the low-resolution crop; if that gives a big mismatch with the roster (best distance above a threshold) or invalid JSON, the same model re-reads it at full resolution (300 dpi).
  2. **Pass 2, `qwen3.5:9b`, only the sheets that still failed**, after pass 1 is finished: the 9b model is loaded once and re-reads all of them at full resolution.

  The best reading of the attempts is kept; all of them are stored. Models, resolutions and the mismatch threshold are configurable.
- Domain: `example.edu` unless the printed domain is crossed out and the alternative line has ink (both measured as ink in the layout boxes `email-domain-printed` and `email-domain`, not asked to the model), in which case `other_domain` is used.
- Run time: about one call per sheet, roughly 10–30 s on this CPU, so 20–40 minutes for 60 sheets, unattended. Resumable: sheets already transcribed are skipped. Progress is shown.
- **Speed knob:** the crop sent to the model is downscaled (option, e.g. `--id-dpi 150`; image tokens, and so time, grow with the pixel count). The default is chosen on the dry run as the lowest resolution that still reads reliably.
- **Fallback (not to implement for now), if the model turns out too slow or not accurate enough:** the character-model route (a small CNN trained once on EMNIST letters, run on each name box, scored against the roster with a probabilistic edit distance; see the 2026-10-22 discussion). It works on the same boxes, so the sheet doesn't change.

### Matching

- Each **roster entry is scored** against the transcription with a normalized edit distance per field: first name, last name (upper case, accents removed, spaces/hyphens/apostrophes optional) and email user name (lower case, `.`/`-`/`_` kept). Fields left empty are left out; the score is a weighted combination.
- Deterministic: the same transcription always gives the same ranking.
- **Clear proposal:** the best student's score is good *and* clearly better than the second best (thresholds tuned on the dry run).
- The transcription, model name and distances are stored, so the GUI can show *why* a student was proposed.

### Decision and review

- Every sheet gets a **proposed** student and a ranked list of candidates; nothing is final until the instructor confirms it in the GUI (one click for a good proposal, or pick another student).
- Sheets without a clear proposal are flagged and listed first.
- Two sheets proposed for the same student → both flagged.
- Visiting students with an unusual email still match on their names.
- Roster students with no sheet are listed (absent, or a sheet that wasn't matched).

## Multiple choice

### Bubble reading

- For each bubble, measure:
  - **fill**: mean darkness of a disc slightly smaller than the bubble, so the printed outline doesn't count;
  - **outside ink**: darkness in a ring just outside the bubble, where a cross-out X extends (part 1 §1.6).
- Thresholds are **relative to the sheet** (compared with the empty bubbles on the same page), which absorbs differences in pen and scanner.
- Each bubble is classified **empty**, **filled**, **crossed out** (dark inside and strokes outside), or **ambiguous**. Raw values are stored, so thresholds can be retuned without re-scanning.

### Automatic error marks

The first pass places the same marks the corrector would (part 4), so multiple choice is scored like everything else:

- **Single answer:** if the filled bubble is wrong, an **X (1 error)** is placed on it. If nothing is filled, an X is placed on the correct bubble.
- **Mark all that apply:** an X on each wrongly filled bubble, and an X on each correct bubble left empty.
- Crossed-out bubbles count as empty.
- Any question with an ambiguous bubble, or more than one filled bubble on a single-answer question, gets no automatic marks and is flagged for review.
- All automatic marks are shown in the GUI, where the corrector can remove, move or change them (e.g. into a `~` for 0.5).

The item's score then follows the general rule, `(max − sum of errors) / max × weight`, floored at 0.

## Answer crops

- For each `answer-area` in the layout file, crop the aligned image with a small margin and save it as `crops/q3b/<sheet>_<n>.png` (`n` numbers the areas of the same item, see part 1 §1.9). Students sometimes write outside the box, so the margin is generous, and the GUI can show the full page on request. Crops are named by sheet number, not by student, so they don't need renaming when an identification changes.
- The crop's offset on the page is stored, so marks placed on a crop in the GUI can be mapped back to page coordinates for the returned PDFs.

## Answer transcription (optional)

Decision (2026-10-22): the batch can transcribe open answers with the local vision model, but **does not by default** (it is slow on CPU: roughly tens of seconds per crop, so a whole exam could take hours).

- Option `--transcribe none | all | <items>` (e.g. `--transcribe 3b,7,8a`), default `none`. Chosen on the command line only; nothing in the LaTeX source.
- Same model setup as the email (Ollama, local only, thinking off, temperature 0); the prompt asks for a literal transcription, keeping the student's errors and code indentation, `[?]` for unreadable words.
- Resumable: already transcribed crops are skipped, so the run can be stopped and restarted (e.g. overnight).
- Transcriptions are a reading aid and input for comment suggestions (part 4); no score or mark is derived from them.
- Transcriptions can also be requested later from the GUI, per answer or per item.

## Results store

A single SQLite file `work/<exam>.db` (single user, safe updates from the GUI):

- `students`: the roster;
- `sheets`: sheet number, pages, assigned student, how (auto / manual), match score;
- `items`: question, part, max, weight (from the layout file, editable);
- `readings`: sheet, bubble, fill, outside ink, class;
- `marks`: sheet, item, page, x, y (mm, page coordinates), kind (`X` = 1, `~` = 0.5), comment, source (`auto` / `manual`);
- `comments`: placed comments (sheet, item, page, x, y, text, mode `inline` / `numbered`, source `manual` / `suggested`, model and raw suggestion if suggested), and the reusable comment library per item;
- `transcriptions`: sheet, item, area, text, model, prompt version, time;
- `flags`: sheet, page, item, kind, message, resolved.

Scores are always computed from `items` and `marks`, never stored separately, so changing a weight or a mark updates everything.

## Command line

```
python -m omr scan --layout <exam>.omr.csv --work <work> <scans>            # part 2
python -m omr read --layout <exam>.omr.csv --work <work> --roster roster.xlsx [--transcribe 3b,7]
```

`read` runs on the pages `scan` produced. Re-running is safe: manual decisions (confirmed identifications, manual marks, edited max/weight, answers marked done, pages assigned or ignored) are kept, and nothing already done is redone (no repeated model calls).

## As built (2026-10-22)

Status: **implemented**, tested on synthetic sheets with a fake model (`tests/test_part3.py`); the real model calls (Ollama) have not been run yet, as agreed, and thresholds still need the dry run.

- **Modules:** `roster.py`, `items.py`, `reference.py`, `bubbles.py`, `crops.py`, `ollama.py`, `ident.py`, `read.py`; CLI `python -m omr read`.
- **Store:** same `results.sqlite` as part 2, new tables `students`, `items`, `sheets` (one per copy: `email`, `status` unidentified / proposed / confirmed, `distance`, `margin`, `clear`, `domain`, `reading_id`), `candidates` (top 10 per sheet), `id_readings` (every model attempt: model, dpi, fields, raw answer, seconds), `bubbles`, `marks`, `crops`, `transcriptions`; `flags` gained `question` and `part`. (`items.json` from part 1 was replaced by this: see Items.)
- **Items:** max/weight/bonus from the layout file; question text and solution parsed from the `.tex` source (`items.py`: questions numbered like the exam class, solutions from the solution macros, code kept verbatim). A question graded as a whole gets its parts' text; parts get the question introduction as context. Max/weight edited in the GUI (`edited = 1`) survive re-runs.
- **Blank-sheet reference:** pages of the proof-reading exam PDF rendered at 300 dpi, printed lines thickened by 2 px; ink is measured as scan darkness minus reference darkness, so outlines, labels and code backgrounds don't count and small misalignments are absorbed.
- **Bubbles:** fill = disc of radius 1.3 mm, outside = ring 2.4–3.4 mm, both relative to the sheet's lower quartile. Classes: `crossed` if outside ≥ 0.035 (with some ink inside), `filled` if fill ≥ 0.40, `empty` if fill < 0.12, else `ambiguous`. On synthetic sheets: filled ≈ 0.88, empty ≈ 0.01, crossed outside ≈ 0.10, a light stray stroke 0.06 (empty).
- **Automatic marks:** as planned; recomputed on re-runs except for items of a sheet that already have a manual mark. Flags `bubble-ambiguous`, `multiple-answers`.
- **Crops:** `crops/q<item>/c<copy>_<n>.png`, margin 4 mm horizontally and at most a quarter of the area's height vertically (inline blanks are a line apart). Made once; a page scanned later gets its crops on the next run.
- **Identification:** one model call per sheet on the identification block of page 1 (name boxes, email lines). Pass 1 `--fast` (default `qwen3.5:2b`) at `--id-dpi` (default 150), re-read at 300 dpi if the best match is worse than `MISMATCH` (0.40) or the answer isn't valid JSON; pass 2 `--strong` (default `qwen3.5:4b`) at 300 dpi on the sheets still above it, after unloading the fast model. Distance = mean over the transcribed fields of the normalized Levenshtein distance (names normalized, email user part). Clear proposal: distance ≤ 0.25 and second candidate ≥ 0.15 further. Domain: printed one unless ink over it (crossed out) and on the alternative line. Flags `id-unclear`, `id-duplicate`, `id-failed`, `id-no-page`; roster students with no sheet are listed in the summary. Confirmed sheets are never re-read.
- **`work/identification.csv`** (decision 2026-10-22: a quick check before the GUI exists), rewritten after every identification: one row per copy sorted by copy number (status, proposed student, distance, what the model read, domain, runner-up and its distance, model and dpi of the reading used, path of page 1), then the roster students with no sheet; a `check` column names the open flags (unclear, duplicate, failed, no-page, no sheet). UTF-8 with BOM so Excel shows accents.
- **Answer transcription:** `--transcribe none | all | 3b,7` (a question number selects all its parts), fast model, plain-text prompt (version stored), resumable.
- **Ollama:** standard library HTTP client (no `ollama` package); refuses non-local addresses; if Ollama isn't running, bubbles and crops are still done and identification is skipped with a note.

## Code organization

```
omr/
  layout.py qrcodes.py                   # layout file, QR text (parts 1-2)
  printing.py scanio.py align.py scan.py # part 2
  store.py                               # SQLite results store (all parts)
  roster.py items.py reference.py        # part 3 inputs
  bubbles.py crops.py ident.py ollama.py # part 3 steps
  read.py                                # part 3 pipeline
  __main__.py                            # CLI: print, scan, read, pages
tests/          # synthetic filled and "scanned" sheets, fake model
```

## Open questions

- None blocking.
