# Writing an exam

Exams are [Typst](https://typst.app/docs/) documents using the OCRam style (`build/omr.typ` in each working folder, copied from `ocram/typst/omr.typ` when the folder is initialized). Typst comes with the `ocram` package (installed by pip): nothing else to install. The same source gives two PDFs: the **proof-reading exam PDF**, with answer space, identification boxes and corner markers, and the **solutions PDF**, with the solutions in red. The **exam copies PDF**, the one to print, is made from the proof-reading exam PDF: numbered copies, each page with a QR code.

No positions are hard-coded in the Python tools: when the proof-reading exam PDF is built, the style records the position of every marker, box, bubble and answer area, and the build writes them to a layout file (`build/<exam>.omr.csv`). It writes the text and solutions of every question to `build/<exam>.items.json`, shown while grading.

The generation app has an exam editor (the **Exam editor** tab of the generation section) with a **Source** view (the whole file as Typst, coloured). Its **Visual** view shows one card per question, with a form per sub-question; code the cards can't take apart is shown as a small code editor of its own. **Save** builds both PDFs (**Build on save**, on by default, in the gear's settings) and shows a Typst error with its line.

Any text editor will do for the whole file. One with a Typst preview (VS Code with the Tinymist extension, for instance) shows the pages as you type.

## Cheat sheet

The whole syntax of the questions. Every question is a `#question-block` holding one or more sub-questions:

````typst
#question-block(title: "Loops")[
  Given the following code:

  ```python
  for i in range(3):
      print(i)
  ```

  #multiple-choice[What does this code print first?][
    - #correct[`0`]
    - `1`
    - `3`
  ]

  #multiple-choice(weight: 2)[Which of these are Python loops?][
    - #correct[`for`]
    - `repeat`
    - #correct[`while`]
  ]

  #fill-gaps[A loop that never ends is an #blank[infinite] loop.]

  #open-question(lines: 4, weight: 3)[Explain recursion.][A function that calls itself, with a base case.]

  #open-question(lines: 6, ruled: false)[Simplify $(x^2 - 1)/(x - 1)$.][$x + 1$, for $x != 1$.]

  #drawing(height: 6cm)[Draw the flow chart of the loop.][Start → test → body → back to test; exit when false.]
]
````

| Function | Blocks, in order | The student gets |
|---|---|---|
| `#multiple-choice` | `[question][options]` | bubbles or boxes |
| `#fill-gaps` | `[text with #blank[answer] gaps]`, one block only; in a ``` code block a gap is `<<answer>>` | a blank line per gap |
| `#open-question` | `[question][solution]` | `lines:` ruled lines (default 2); `ruled: false`: the same space without lines |
| `#drawing` | `[question][solution]` | an empty frame, `height:` high; `grid: true` a 5 mm grid in it |

Rules:

1. Every argument is named: `title: "..."`, `lines: 4`, `weight: 2`.
2. Sub-questions go only inside a `#question-block`, after its optional intro.
3. Options are a list of `-` items. Mark the right ones with `#correct[...]`, at least one: one `#correct` makes a one-answer question, two or more make "mark all that apply".
4. `#blank[answer]` goes only inside `#fill-gaps`, one per gap. Never write `____` for a gap. Inside a ``` code block of `#fill-gaps`, a gap is `<<answer>>`, on one line.
5. `#fill-gaps` takes one block only: the answers are inside the `#blank`, don't add a second block.
6. `#correct[...]` and `#blank[...]` are never inside backticks: `` #correct[`x = 1`] ``, not `` `#correct[x = 1]` ``.
7. Points, optional: `weight: 2` on a sub-question (default 1), never on `#question-block`.
8. Code: inline in backticks, `` `x = 1` ``; a block in triple backticks with its language, ```` ```python ```` … ```` ``` ````, in the intro, a question's text or a solution.
9. Math in `$...$` is Typst math, not LaTeX: `frac(a, b)` or `a/b`, `sin(x)`, `sqrt(x)`, `x^2`, `x_1`; no backslashes.
10. Close every `[` with its `]`: each `#question-block[...]` ends with its own `]`.

## Skeleton

A new working folder starts with an empty exam, the header only (Initialize in the generation app, or `ocram init --empty`), or with one question of each kind to replace (Demo template, or `ocram init`). Its structure:

```typst
#import "build/omr.typ": *

#show: exam.with(
  course: "CP1 – Computer Programming 1",
  title: "Midterm · Fall 2026",
  short: "CP1 Midterm",          // running header text
  date: "2026-12-15",            // optional: printed after the title
  // the exam identifier in the QR codes, CP1-F26-M: capitals and digits only
  course-code: "CP1",
  term-code: "F26",
  exam-code: "M",
)

= Theory questions

#question-block(title: "Title")[
  #open-question(error-budget: 2, weight: 3, lines: 3)[Question text...][The solution.]
]
```

`date:` is optional, written `"YYYY-MM-DD"` (the Exam details card has a calendar): it is printed after the title, "MIDTERM · FALL 2026 · 15 DECEMBER 2026". `session:` is optional (the course session, a whole number such as `2`, written without quotes; the Exam details card has a field): with the user setting "Code in the title" (the switch beside the Exam Title field, on by default), the big title of page 1 is `CP1 — Title`, or `CP1-2 — Title` with a session (a course code and dash already at the front of `course:` are cut off first); off, `course:` is printed as written; it follows the course code in the exam identifier of the QR codes (`CP1-2-F26-M`), so it is locked with the codes once copies are made, and an exam without a session keeps its identifier): it is kept in the header and not printed. `code-language:` is optional too (default `"python"`; the Exam details card has a combo box): the language `` `inline code` `` and code blocks without a language are highlighted as; `"txt"`: no highlighting. `= ...` starts a section. Text is written as in Typst (in the editor's cards, Ctrl+B and Ctrl+I put the selected words in these marks): `*bold*`, `_italic_`, `` `code` ``, `$x^2$` for math, `+` for a numbered list and `-` for a bulleted one, `== Section` and `=== Subsection` for headings inside a question's text (a single `=` is the exam's own section, at the root). In Typst a single newline is a space: a line break is a backslash at the end of the line (the editor's text areas write one for each newline they hold, except beside a blank line, a list item or a heading).

The identification block has character boxes for the first and last name and a line for the student's identifier: a student ID or an email address, whichever the class list holds. The label before that line is set by the generation app when you import the class list ("Student ID" or "Email", as the list holds), so the source needs nothing. Without a class list it is "ID" or "Email", as chosen with the switch under Exam in the editor's header (remembered for new exams; locked once copies were made), so that every student writes the same kind of identifier. `id-label: "..."` in `exam.with(...)` overrides both.

Below the identification, a box of instructions for the students: a black or blue pen, how to fill in and cancel a multiple-choice answer (only if the exam has multiple choice, with a circle and a square drawn filled and crossed out), writing only in the answer spaces, not writing on the QR codes or the corner squares, handing in every page. `instructions:` in `exam.with(...)` changes it: `auto` (the default), `none` (no box), your own text (`[...]`), or the default rules followed by yours: `instructions: default-instructions[Calculators are allowed.][No phones on the desk.]`. The solutions PDF has no instructions. In the Exam editor, the Exam details card has these choices in a list; your own rules and your own text are remembered when you save, offered in your other exams, and new exams start with your rules.

## Questions

- `#question-block(title: "Loops")[...]`: a question, numbered Q1, Q2... with its bold title. It holds one or more **sub-questions**, one function per type (below): one prints no letter (the question looks like a single one), several are lettered a), b)... A `#question-block` has no points and no answer space of its own: they are on its sub-questions. Every argument is named (`title: "..."`). `skip: true` leaves the whole question out of both PDFs: not numbered, not graded, kept in the source to put back later.
- **Free content**: any Typst without answer space (text, a `#listing`, a table, `#pagebreak()`, `#v(...)`) may stand before, between and after the sub-questions. The text before the first one is the question's intro. Each run of free content stays on the page of the sub-question after it; in the texts shown while grading, it goes with that sub-question (the intro with the question, a run after the last sub-question with the last one). The Exam editor shows each run as a box (Text, table or Typst), folded to its first line; when two boxes follow each other with no sub-question between them, it writes the line `// --- (box delimiter, added by editor) ---` between them (a comment, ignored by Typst) so that they stay two boxes. Any box (Text, table or Typst) can be skipped with its eye: the editor writes the line `// --- (box delimiter, added by editor) --- (skipped)` and the box's lines after it commented out (`// `), so Typst leaves them out; the eye puts them back.
- **Free content at the root**: the same, outside any `#question-block`, between sections and questions: a section's description, the instructions of a part, a table, an image. It has no answer space and isn't shown while grading (it belongs to no question). The Exam editor shows each run of it as a **Free content** card with the same boxes (Text, table, image, Typst); **Add free content** at the end, or *Free content* in the menu of a question's + button, adds one. A sub-question there is an error.
- A sub-question never splits across pages: if it doesn't fit, it moves to the next page whole, with its answer space and the free content and heading kept with it. Only one taller than a page splits, except fill the gaps, which never splits: the build stops on one longer than a page (split it into two sub-questions).
- A sub-question outside a `#question-block`, a `#question-block` inside another, or one without sub-questions: the build stops with an error.

## Sub-questions

Every answer space comes from these four functions, so that the proof-reading exam PDF shows blank space and the solutions PDF shows the answer in red. Answer space drawn any other way is not in the layout file, so it is neither read nor cropped.

| Function | Blocks | Proof-reading exam PDF | Solutions PDF |
|---|---|---|---|
| `#multiple-choice` | `[question][options][comment, optional]` | round bubbles (one right option) or square boxes (two or more: "mark all that apply") | the right ones filled; the comment in red |
| `#fill-gaps` | `[text with #blank[answer] gaps][comment, optional]` | a line per gap | the answers in place of the gaps; the comment in red |
| `#open-question` | `[question][solution]` | `lines:` ruled lines in a frame (default 2), or `pages:` full answer pages; `grid: true` a thin gray 5 mm grid in place of the lines | the solution, with a red rule on its left |
| `#drawing` | `[question][solution]` | an empty frame to draw in, `height:` high (default 6cm), or `pages:` full empty pages; `grid: true` draws a thin gray 5 mm grid in it; `image: "images/x.png"` shows an image in it, fitted, as a background to draw on (a pale one; not with `pages:`) | the solution, with a red rule on its left |

The last block is the solution of an open question or a drawing. For multiple choice and fill the gaps the solution is already written in the question (`#correct[...]`, the answers inside `#blank[...]`): their last block is only a comment, shown in the solutions PDF, and optional. The build counts the blocks of each sub-question and stops with an error naming the expected ones.

Every sub-question takes:

- `error-budget:` — how many errors the grader can mark before the sub-question is at zero (each X costs 1, each ~ 0.5): score = max(0, (error-budget − errors) / error-budget) × weight. Default: the number of right options of a multiple choice, the number of gaps of fill the gaps (one point per gap), 1 for an open question or a drawing.
- `weight:` — default 1. Weights can add up to any number: the final score is normalized to a percentage; the build reports the total weight.
- `bonus: true` — a BONUS tag; its weight is not counted in the total, so it can push the score above 100%.
- `skip: true` — left out of both PDFs; it takes no letter (the following ones shift).
- `separate-sheet: true` — `#open-question` and `#drawing` only: answered on another sheet, graded with the manual score (below, "Answered on a separate sheet").

In the Exam editor, the gear's **New sub-question points** sets, per type, the error budget and weight written into a sub-question added with Add sub-question (empty: the default above, not written); existing sub-questions don't change.

An unknown argument stops the build with the list of the accepted ones.

### Multiple choice

```typst
#multiple-choice(weight: 2)[Which of the following is not a Python data type?][
  - `int`
  - #correct[`num`]
  - `str`
][`num` is not a type.]
```

The options are a list (`-` or `+` items, lettered A, B, C... either way); `#correct[...]` marks the right ones. One `#correct` gives round bubbles (one answer), two or more give square boxes ("mark all that apply"); there is no argument for the shape. The options go on one line if they fit, else in two columns; `columns: 3` sets the number of columns (`columns: 1`: one per line); `size: "small"` sets the options (not the question) in a smaller font (80%). Bubbles are read automatically, with error marks placed on the annotated PDF. A student who changes their mind crosses the old bubble out with a large X (the instructions explain it).

### Fill the gaps

```typst
#fill-gaps[A loop that never ends is an #blank[infinite] loop.]
#fill-gaps(weight: 3)[Write the value of each expression.
  + `7 // 2` #blank[`3`]
  + `len("ab")` #blank[`2`]
]
```

A sentence with gaps, or a list of expressions with a gap each. A gap is 5 mm of handwriting room per character of its answer, plus 5 mm, at least 1.5 cm and at most half a line (a long answer's gap stays on its line, inside the margin), rounded up to a whole millimetre, with 1 mm of space before and after it and a height of 7.5 mm, ruled or boxed (the room per character, the minimum, the rounding, the space, the height and the box: the gear of the Exam editor's tool bar); the gap that ends a list item (nothing after it but spaces) runs on to the end of the line (`#blank(width: 5cm)[...]`: that long). `#blank` is valid only in the text of `#fill-gaps`, and the text needs at least one. A `;` right after `#blank[...]` ends the Typst call and is not printed: write `#blank[x]\;`. A `#blank` can't go inside code (the build stops if it finds `#blank[` or `#correct[` in backticks): in a code block (```` ``` ````), write a gap `<<answer>>` instead, on one line:

````typst
#fill-gaps[Complete the loop.
  ```python
  for i in <<range>>(10):
      total <<+=>> i
  ```
]
````

The line of a gap is as tall as a gap; the answer is shown as code, in red in the solutions PDF. For code that uses `<<` or `>>` itself (bit shifts, C++ streams, Bash here-documents), choose another pair for that question: `#fill-gaps(gap-delimiters: ("[[", "]]"))[...]`. A gap in code must close on its line, and the code block must be directly in the text of `#fill-gaps` or in one of its list items (not inside `#listing`, a box or a table). Gaps in inline code (single backticks) are not possible: write `` `x = ` #blank[`3`] ``. In the Exam editor's card, every gap is written `<<answer>>`, in the text and in the code blocks.

A fill the gaps never splits across pages (the build stops on one longer than a page: split it into two sub-questions). In Grading it shows as one image, its whole text with the student's writing in the gaps, the gaps listed beside it with their transcription and their solution: put the X and ~ stamps anywhere on it. A stamp costs its value wherever it is, two X on one gap cost 2, and a gap can't count double by itself: a gap worth more needs two gaps (or a higher `error-budget:`).

### Open question

```typst
#open-question(error-budget: 4, weight: 6, lines: 4)[Explain the difference between `for` and `while`.][The solution.]
#open-question(lines: 6, ruled: false)[Simplify $(x^2 - 1)/(x - 1)$.][$x + 1$]

#question-block(title: "Essay")[   // pages: alone in its #question-block
  #open-question(error-budget: 8, weight: 10, pages: 2)[Write an essay on recursion.][The model answer.]
]
```

`lines:` ruled lines (default 2); `ruled: false` gives the same room without lines (to work out an expression at the student's own density; still transcribed); `grid: true` fills the same room with a thin gray 5 mm grid in place of the lines (a calculation, a small graph; still transcribed; on the answer pages too); `ruled: false` and `grid: true` exclude each other (the editor's Style: Ruled, Grid or Empty). `pages:` gives full answer pages after the question, each titled "Answer page – Question 5" (ruled, or empty with `ruled: false`), only when the open question is the only sub-question of its `#question-block`; `lines:` and `pages:` together are an error. A code answer is an open question whose solution is a code block:

````typst
#open-question(lines: 6)[Define a function `double(x)`.][
  ```python
  def double(x):
      return 2 * x
  ```
]
````

### Drawing

```typst
#drawing(error-budget: 3, weight: 6, height: 7cm)[Draw the flow chart.][Start → read `n` → ...]
```

An empty frame to draw in (a flow chart, a diagram), `height:` high, at most one page: a taller one is cut to what fits on a page with what is kept with it (the question's heading and intro, the free content before it). `pages:` gives full empty pages instead (only when it is the only sub-question of its `#question-block`). `grid: true` draws a thin gray square grid (5 mm) in the frame or the pages, to help with diagrams and graphs (not in the solutions PDF). Drawings aren't transcribed while grading: the comment suggestion looks at the drawing itself (with the transcription model), against the solution's text, so give the solution as text (an `#image(...)` in it shows in the solutions PDF, but the model doesn't see it).

### Answered on a separate sheet

```typst
#open-question(weight: 10, separate-sheet: true)[Write an essay on recursion.][The model answer.]
#drawing(separate-sheet: true)[Draw the circuit.][Two resistors in series.]
```

`separate-sheet: true` (on `#open-question` and `#drawing` only) prints no answer space: one line reading "Answer on a separate sheet" in place of the lines or the frame (the wording: the Exam editor's settings (the gear), for every exam at its next build). The answer is not read optically: in Grading the item shows no image, only its score, typed with **Manual score** (0 until it is typed; Confirm once it is). The solutions PDF shows the solution as usual. It takes no `lines:`, `ruled:`, `pages:`, `height:` or `grid:` (the build stops on them); in the Exam editor, the **Separate sheet** box of the sub-question clears them.

## Code and tables

- `` `print("hi")` ``: inline code, highlighted in the exam's `code-language:` (Python by default; set in the header). Code blocks in triple backticks take that language too; ```` ```java ```` names another one for that block, ```` ```txt ```` is plain text.
- `#listing[```python ...```]`: a code block with line numbers.
- Tables are Typst's: `#table(columns: 2, [*Input*], [*Output*], [`3`], [`9`])`, with zebra rows and rules above and below.

## More Typst

Free content (before, between and after the sub-questions) can be any Typst without answer space. In the Exam editor: **Add text** (light markup), **Add table** (a grid of cells like a small spreadsheet: cells copied from Excel, Google Sheets or LibreOffice paste into it with Ctrl+V, and its Copy button gives the table back to a spreadsheet; a caption, and a Table style section) **Add code** (a code listing with line numbers: its language and its code; written as `#listing[```python ... ```]`) or **Add Typst** (anything else, written as typed). Some useful pieces:

| What | Typst |
|---|---|
| vertical space | `#v(1cm)` |
| horizontal space | `#h(2em)` |
| code with line numbers | ``#listing[```python ... ```]`` |
| an image (a file in the working folder) | `#image("tree.png", width: 50%)` |
| an image placed, with a numbered caption | `#image-style(position: "left", caption: [A tree])[#image("images/tree.png", width: 50%)]` (below) |
| centred | `#align(center)[...]` (also `right`) |
| a table | `#table(columns: 2, [*Input*], [*Output*], [`3`], [`9`])` |
| a table with column widths | `#table(columns: (auto, 1fr), align: (left, center), ...)` |
| a table in the exam's colours, numbered | `#table-style(caption: [Results], borders: "grid")[#table(...)]` (below) |
| side by side | `#grid(columns: 2, gutter: 1em, [left], [right])` |
| a figure with a caption | `#figure(image("tree.png", width: 40%), caption: [A tree.])` |
| smaller text | `#text(size: 9pt)[...]` |
| a framed box | `#rect(inset: 6pt)[...]` |
| a page break in the exam only | `#if not solutions { pagebreak() }` |
| text only in the solutions PDF | `#if solutions [...]` |
| math, Typst's (not LaTeX) | `$x^2 + frac(a, b) + sqrt(x)$`, `$ sum_(i=1)^n i $` on its own line |

`#table-style(...)[#table(...)]` (what the table card writes) styles the table inside it in shades of the exam colour. Its arguments, all optional: `caption:` (`[text]`, printed under the table as "Table 1: text"; `auto`: "Table 1" alone; numbered across the exam), `show-caption: false` (not printed, not numbered), `first-column: true` (bold on a tint), `borders:` (`"none"`, the default: a rule above and below; `"horizontal"`; `"grid"`), `stripes: false` (no alternating rows), `header-colour: true` (the header's text in the colour), `position: "left"`, `size: "small"`, `spacing: "compact"`, `align:` (`"left"`, `"center"`, `"right"`). A `table.header(...)` row is bold on a tint and repeated on the next page. Full width: `columns: (1fr,) * 3`. A table outside it is centred, with a rule above and below and every other row tinted.

`#image-style(...)[#image("images/tree.png", width: 50%)]` (what the image card writes) places the image: `position:` (`"center"`, the default, `"left"`, `"right"`), `caption:` (`[text]`, printed under it as "Figure 1: text", numbered across the exam), `show-caption: false` (kept, not printed). The image card (Add image, in a question) starts with a placeholder, a square crossed by its diagonals (`images/placeholder.svg`); Browse copies the chosen file to the `images/` folder of the exam (PNG, JPEG, GIF or SVG), which goes into the snapshot with the exam.

Typst's own documentation (online): the [reference](https://typst.app/docs/reference/), and for layout the [guide for LaTeX users](https://typst.app/docs/guides/guide-for-latex-users/).

## Page breaks

Usually none are needed, since sub-questions never split. To force one: `#pagebreak()`. The two PDFs paginate differently (the solutions take less room): `#if not solutions { pagebreak() }` breaks in the proof-reading exam PDF only.

## Building

**Save** in the generation app's Exam editor (with **Build on save**, on by default), or `ocram build` in the working folder. Both PDFs land next to the source; the layout and items files in `build/`. Errors in the source (a misspelled function, a missing bracket) are shown with the line. **Check both PDFs after editing.**

The build is offline, with one exception: a Typst package import (`#import "@preview/cetz:0.3.0"`, from Typst Universe) makes Typst download that package from `packages.typst.org` the first time it is built (then it is cached). Only the package's name and version are sent, nothing from the exam. OCRam's style and template need no package.

## Editing after printing

Print from the generation app (Make exam copies PDF): it writes a snapshot of the exam as printed, and grading uses it. Editing or rebuilding the exam afterwards doesn't affect grading; once scans have been read, new copies are refused, since they wouldn't match.

## Changing the style

Edit the working folder's copy (`build/omr.typ`) for one exam, or the package's (`ocram/typst/omr.typ`) for new exams. Marker and QR code size and position, box sizes and paper size need no code change: the layout file follows. Exception: the **bubble size** (4 mm), since bubble reading measures ink within 1.3 mm of the centre and in a ring 2.4–3.4 mm around it (`ocram/bubbles.py`).

Print settings (font, gray levels, outline thickness) come from the printer calibration and are given to the style at each build: don't hard-code them in the style.

## Importing an exam

**Import Exam**, in the Exam editor's tool bar, rewrites an existing exam in this syntax with a language model, and appends its questions after the last one.

- **Chat**: copy the **complete** prompt (this guide's sections from the cheat sheet to the page breaks, for large online models), paste it into a chat, give the chat your exam (paste it or attach the file), and paste its answer back into the dialog. The solutions of open questions and drawings are left empty where the exam gives none, unless **Ask the model to write the solutions** is on (remembered). The syntax guide can also be downloaded as a Markdown file, to attach to a chat. The complete prompt asks for each figure an image card with the placeholder (`images/placeholder.svg`) and a caption: replace it with Browse in the image card.
- **Offline model**: a text, Markdown, LaTeX, PDF or Word file, or pasted text, converted by the local model chosen there (Ollama; the largest qwen3.5 the memory allows: 9b with 16 GB, 4b with 8 GB), with the basic prompt (the cheat sheet: its copy and download buttons are at the top right of the tab, to read it or use it in a small model's chat), in one request. Images, and the formulas of PDF and Word files, are not carried over. **Discard the model's solutions** (on by default) empties the solutions of open questions and drawings it writes (small models invent them when the exam has none); the right options and the gaps' answers stay, since the build needs them: check them.

**Check** opens a list of the questions of the answer, each with ✓ or ✗ and the reason (the build is tried with them appended; the exam is not changed): **Back** to fix the answer in the dialog, or **Append to the exam**. With the complete prompt, the chat also writes the exam's header: with **Update the exam's details** (a switch in the Chat tab, on by default), Append writes its course, title, running header and date into your exam's header (the codes of the exam identifier never change); the popup lists them. The local model is never asked for the header. **Append to exam**, beside Cancel, appends without the check. The second block of `#fill-gaps`, which models add with the answers again, is removed. **Append** adds the questions and saves (and builds): a question Save refuses is left unsaved in the editor, to fix there; code the cards can't read becomes a Typst card with its reason.
