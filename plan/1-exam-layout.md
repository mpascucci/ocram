# Part 1: exam layout (markers, QR codes, coordinates)

**Status (2026-11-15): implemented, now in the Typst style `ocram/typst/omr.typ`** (LaTeX dropped on 2026-10-26, `7-markdown-typst.md`). First status: **implemented** (2026-10-22) in `latex/heading_modern.tex`; both exams updated. See "As built" at the end for where the implementation differs from this plan. Overview in [`optical_reading.md`](optical_reading.md).

All changes go into `latex/heading_modern.tex`, so every exam gets them with at most small edits to the exam files.

**Output of this part:** the proof-reading exam PDF, plus a side file `<exam>.omr.csv` with the position of every box, bubble and answer area, and the grading parameters of each question. Parts 2 and 3 read both.

## 1.1 Student identification: handwritten, in character boxes

Students identify themselves by handwriting only. Part 3 reads it automatically when it can; otherwise the corrector picks the student from the roster in the GUI (part 4).

The page 1 header replaces the NAME and DATE lines with three rows of **character boxes**, one capital letter or digit per box:

```
FIRST NAME  ┌─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┐
            │J│A│N│E│ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │
            └─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┘
LAST NAME   ┌─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┐
            │D│O│E│ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │
            └─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┘
EMAIL (40 boxes, label above the row so it fits the text width)
┌─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┐   ┌─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┬─┐
│J│A│N│E│.│D│O│E│2│6│ │ │ │ │ │ │ │ │ │ │ │ │ │ │ @ │J│O│H│N│C│A│B│O│T│.│E│D│U│ │ │ │
└─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┘   └─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┴─┘
Write in CAPITALS, one character per box, starting from the left.
```

- **Field lengths:** 20 boxes for each name (to be checked against the roster's longest entries) and **40 for the email**: 24 for the user name, the pre-printed `@`, and 16 for the domain.
- **Box size:** the text width is 164 mm (A4, 2.3 cm margins), so 40 boxes plus the `@` means boxes about **3.9 × 6 mm**, with the label above the row. The name rows use the same box size for consistency. Thin light-grey borders, so they're easy to remove from the crop. If 3.9 mm proves too narrow on the dry run, the email row may extend a little into the side margins (the corner markers aren't in the way).
- **Email:** the `@` is pre-printed between the user-name and domain boxes. Students of the university write `FIRST.LAST26` and `EXAMPLE.EDU`; visiting students write whatever their address is. Allowed characters: `A–Z`, `0–9`, `.`, `-`, `_`.
- Spaces in compound names: leave one box empty.
- Emails are matched case-insensitively, so capitals are fine.
- The **running header** of the other pages keeps a plain "Name: ____" line, for a human only. Pages after page 1 are attached to the student by position (part 2), not by reading.

Why three fields: the roster has first name, last name and email, so all three can be compared with what's written. Each field alone can be badly written; together, they pick out one student from 30–60 with high confidence (part 3).

## 1.2 Alignment markers on every page

Print **four ArUco markers** (small black-and-white square codes, about 1 cm) in the page corners, outside the text area. Part 2 uses them to undo rotation, shift and scale. Generate them as vector graphics in LaTeX (TikZ from the marker bit patterns) or as small PDF images produced once by a Python script and committed under `latex/`.

- Use a small dictionary (e.g. `DICT_4X4_50`) and keep a white quiet zone around each marker.
- Marker IDs encode the corner, which gives a second check on orientation.
- Keep markers at least 8–10 mm from the paper edge, so the copier doesn't crop them.

## 1.3 Page identification

Print a small **QR code in the footer of every page**, holding e.g. `CP1-F26-midterm|v1|p3` (course, exam, version, page). Part 2 uses it to know which page it is looking at, even if pages are scanned upside down, out of order, or from different stacks.

LaTeX generates the QR code itself (the `qrcode` package), so nothing extra is needed at build time. About 1.5 cm is enough for a short string at 300 dpi.

## 1.4 Grading parameters, hidden in the source

Each graded item (a question, or a part of a question) has a **maximum number of points** and a **weight**. They are written in the LaTeX source but **not printed** in the PDF:

```latex
\tquestion{Loops} \grading{4}{10}
Write a loop that ...

\begin{parts}
\part \grading{2}{5} ...
\end{parts}
```

- `\grading{max}{weight}` prints nothing; it only writes a line to `<exam>.omr.csv` with the current question and part numbers.
- If a question has parts, each part is graded separately; otherwise the question is.
- The final score of an item is `(max − sum of errors) / max × weight`, floored at 0 (part 4). The weights of the regular items can add up to any total W; the exam score is normalized: `score % = (sum of item scores) / W × 100`. Bonus items (`\grading*`) add their score to the sum but their weight is not part of W, so the score can exceed 100% (decision 2026-10-22).
- The build prints a warning for any answer area or multiple-choice item that has no `\grading`, and the total of the weights.
- `max` and `weight` can be changed later in the GUI (e.g. after seeing that a question was too hard), without recompiling.

## 1.5 Positions written by LaTeX

Rather than measuring positions by hand or detecting them in the scan, **have LaTeX write them out while compiling**:

- Use `\pdfsavepos` (or `zref-savepos`) inside the macros that draw boxes, bubbles and answer spaces: the identification boxes, the checkbox characters, `\multilineSolution`, `\inlineSolution`, and the new answer pages (§1.7).
- Each macro writes a line to `<exam>.omr.csv`. Proposed columns:

  | column | meaning |
  |---|---|
  | `page` | physical page number |
  | `question`, `part` | exam class counters (`3`, `b`) |
  | `kind` | `firstname`, `lastname`, `email-user`, `email-domain`, `choice`, `multichoice`, `answer-area`, `grading` |
  | `label` | choice letter, or box position for identification boxes |
  | `x`, `y`, `w`, `h` | in mm from the top-left corner of the page |
  | `correct` | `1` for `\CorrectChoice`, else `0` |
  | `max`, `weight` | for `grading` rows |

- Also write the marker centres and the page size, so part 2 doesn't need to hard-code them.
- Counters must be frozen when the macro runs (`\edef`), while positions are only known when the page is shipped out (non-immediate `\write`). Standard pattern, but needs care.

Why this way:

- The layout file is produced by the same `make` that produces the PDF, so it can't drift apart from the sheet.
- Any new question type that uses the macros is covered for free.
- **Positions must come from the build of the proof-reading exam PDF**, because the solutions PDF has a different layout. The student build still knows which choice is correct (`\CorrectChoice` is in the source), so it writes the correct choices into the layout file too. The makefile keeps the `.omr.csv` next to the PDF (it would otherwise be removed with the aux files).

## 1.6 Bubble style and corrections

- Keep the round markers (`\ding{109}`, set by `\checkboxchar` in `heading_modern.tex`), slightly larger (about 4 mm), with a thin, light outline, so a filled bubble differs clearly from an empty one.
- **Corrections: cross out, fill the new one.** Instruction line on page 1: *"Fill the circle completely with a dark pen. To change an answer, draw a large X over the old circle, extending beyond it, and fill the new one."* The "beyond it" part is what lets part 3 tell a crossed-out bubble from a filled one (ink outside the circle).
- The "mark all that apply" square boxes (`\squarebox` in `multicheckboxes`, currently 7 pt ≈ 2.5 mm) get the same treatment: about 4 mm, light outline. They are read the same way as the circles.
- Leave some white space around each bubble (no text touching it), so ink around it can be measured.

## 1.7 Answer pages instead of separate sheets

Problems currently "answered on a separate sheet" get **answer pages inside the exam**: a new macro (e.g. `\answerpage`) produces a ruled page with markers and page QR, registered in the layout file as the answer area of the current question. No loose sheets: these pages are scanned and grouped like any other.

## 1.8 Code answers need space in the proof-reading exam PDF

Today `codesolution` is **omitted entirely** from the proof-reading exam PDF, and the space for writing the code comes from the page layout or from separate sheets. With optical reading, every answer must land in a registered answer area, so:

- `codesolution` gets an optional size, e.g. `\begin{codesolution}[12]` = 12 lines. In the student build it draws a ruled (or lightly gridded) answer box of that height and registers it as an `answer-area`; in the solution build it prints the code as today.
- Questions whose answer is long use `\answerpage` (§1.7) instead.
- An `answer-area` row is also written by `\answerlines`, `\blank` and `\oneLineQuestion`, so raw answer space is covered too.

## 1.9 Several answer areas in one item

An item can contain several answer areas (e.g. a part with three `\inlineSolution` blanks, or code that continues on an answer page). The layout file keeps them all, tagged with the same question and part; part 3 crops each one and the GUI shows them stacked as a single answer.

## Checks

- Both builds still compile; the solutions PDF looks the same as before apart from the new header elements (the identification boxes can be left empty in it).
- The `.omr.csv` boxes, drawn back onto the rendered PDF by a small script, land exactly on the boxes, bubbles and answer areas.
- `\grading` prints nothing in either PDF.

## To add (decided 2026-10-22, not yet implemented)

- ~~Copy number in the page QR~~: done in part 2 (`python -m omr print`), no LaTeX change needed.
- ~~`<exam>.items.json`~~: replaced in part 3 by parsing the `.tex` source in Python (`omr/items.py`), stored in the results store. Original idea, written by the student build next to the `.omr.csv`: for each item (question, part), the question text and the reference solution, taken from the solution macros (`\inlineSolution`, `\multilineSolution`, `\shortSolution`, `codesolution`, `\CorrectChoice`) as raw text. Used by the GUI to show the solution and by comment suggestions (part 4). `codesolution` contents are verbatim, so they need the listings/verbatim capture route rather than a macro argument.

## Open questions

- Name field length (20): check against the roster's longest names.
- `max` and `weight` values in both exams are placeholders to be reviewed (they happen to sum to 100, which is no longer required).

## As built

- **CSV columns:** as proposed, plus a `bonus` column. Extra row kinds: `page` (paper size, once per page), `marker` (label = ArUco ID: 0 top-left, 1 top-right, 2 bottom-right, 3 bottom-left; x/y/w/h of the whole marker), `qr` (label = encoded text), `footer` (since 2026-10-25: the box of "3 / 7", which the exam copies PDF covers with "Copy 17 · page 3/7"). `grading` rows have no page or position. `question` is empty for the identification boxes, `part` is empty for answer space outside `parts` (e.g. an `enumerate` before `\begin{parts}`, which is then a separate item of the question).
- **Markers:** DICT_4X4_50, 10 mm, 10 mm from the paper edges, drawn with rules from bit patterns produced by `omr/make_markers.py`. **QR:** 14 mm (11 mm before 2026-10-25), bottom right next to the marker, text `\examid/<page>` (before 2026-10-25: `\examid|v\examversion|p<page>`, still read); `\examid` is built from `\coursecode`, `\examterm`, `\examcode` (e.g. `CP1-F26-M`: capitals, digits, `-` and `/` keep the QR in alphanumeric mode, 21×21 modules, 0.67 mm each); older sources set `\examid` themselves. A page filled with answer lines ends at 259 mm, the QR starts at 273 mm. Checked on rendered pages: all markers detected (centres within 0.1 mm of the CSV), all QR codes decoded.
- **Identification:** a full-width tinted instruction line ("Write in CAPITAL LETTERS: one letter per box, starting from the left") before the name fields; first and last name side by side in 20 boxes of 3.9 × 6 mm (labels above). The email is **not** in boxes (decision 2026-10-22, since it is read by the local vision model in part 3): `EMAIL` + a 105 mm line + `@` + the pre-printed domain (`\emaildomain`, default `example.edu`), and below it "Not a example.edu address? Cross out … and write your domain here: @ ____". Layout rows: `email-user` and `email-domain` (lines, with 8 mm of writing room above), `email-domain-printed` (box of the printed domain, to detect a cross-out). The header still costs about 2.4 cm more than before, so the proof-reading exam PDFs are longer (no separate sheets). **Changed 2026-10-25:** no pre-printed domain (it differs from one user of the software to another, and the model reads a whole handwritten address well): `EMAIL` + one line taking the rest of the width, row `email`; `\emaildomain`, `email-user`, `email-domain` and `email-domain-printed` are gone (older layouts are no longer read: no real exam had been run).
- **Solutions PDF:** keeps the old NAME/DATE line and has no markers or QR, so its pagination is unchanged.
- **Bubbles:** 4 mm circles (squares for `multicheckboxes`), grey 0.4 pt outline, drawn with `pict2e`. The instruction line about bubbles is printed only if the exam uses multiple choice (read from the previous run's aux file).
- **Answer areas:** `\answerlines` (and so `\multilineSolution`) is now one unbreakable box covering the writing room above each line, registered as one area. A thin gray frame is drawn on its edges (2026-10-23), so that students keep their writing inside the crop; it is drawn over the box, so positions are unchanged. Inline blanks register 6 mm above and 1.5 mm below the line.
- **Code answers (§1.8):** ruled lines like the other answers, default 8. **Bonus:** `\grading*{max}{weight}`, weight left out of the total.
- **Answer pages (§1.7):** `\answerpage` is implemented and tested, but the exams don't use it: a long code answer fits in a `codesolution[lines]` box under its own part, which crops per part and is simpler to grade; `\shortSolution`-only parts that need a written answer get a one-line `\multilineSolution`.
- **Build:** `\grading` warnings and the total weight are printed as `Package omr Warning` at the end of the log.
