# Writing an exam

Exams are [Typst](https://typst.app/docs/) documents using the omr style (`build/omr.typ` in each working folder, copied from `omr/typst/omr.typ` when the folder is initialized). Typst comes with the `omr` package (installed by pip): nothing else to install. The same source gives two PDFs: the **proof-reading exam PDF**, with answer space, identification boxes and corner markers, and the **solutions PDF**, with the solutions in red. The **exam copies PDF**, the one to print, is made from the proof-reading exam PDF: numbered copies, each page with a QR code.

No positions are hard-coded in the Python tools: when the proof-reading exam PDF is built, the style records the position of every marker, box, bubble and answer area, and the build writes them to a layout file (`build/<exam>.omr.csv`). It writes the text and solutions of every question to `build/<exam>.items.json`, shown while grading.

The generation app has an exam editor (the **Exam editor** tab of the generation section): each question a card and a **group** of sub-questions: its title, an intro, then the sub-questions, each with its own max, weight and bonus (the group has no points), lettered a), b)... when there are several (they are the question's parts; a single one is a part too, printed without its letter). **Add sub-question** picks its type: Short answers (each blank a numbered line with its prompt and answer, the blank to the end of the line), Open question (`#answer`: the lines, the model answer), Drawing (`#sketch`: the height, the expected drawing), Multiple choice (the options with the correct one, one line or one per line), Mark all that apply (any number correct, in 1 to 4 columns); types mix freely in a group. A sub-question holds its text, its one answer, a Note after multiple choice, and Typst for anything else (a `#listing`, a blank in a sentence), kept as written; sub-questions and their elements are dragged to reorder. A long question (pages) is a group of its own. **Custom question**, first in the menu of new questions, is only a title: add its sub-questions; a question written by hand in another shape shows its elements (and its grading) instead; the fields take `code`, *bold*, _italic_ and $math$, everything else is written as typed, and `\$`, `\*`, `\_` give the characters themselves; one written by hand in another shape stays Typst text); questions added from the template's kinds, moved, duplicated and removed; section headings edited; **Save** with **Build on save** on (the switch beside it) builds both PDFs and shows a Typst error on its question. The exam details (the `exam.with(...)` header) and any other Typst code are kept as they are: edit them in the **Source** view (the Visual / Source switch in the tool bar: the whole file as Typst, coloured), which also opens by itself when the cards can't show the file or the build fails. The file is the same: you can switch between the editor and a text editor at any time.

Any text editor will do for the whole file. One with a Typst preview (VS Code with the Tinymist extension, for instance) shows the pages as you type.

## Skeleton

A new working folder starts from a template with one question of each kind (`omr init` or Initialize in the generation app). Its structure:

```typst
#import "build/omr.typ": *

#show: exam.with(
  course: "CP1 – Computer Programming 1",
  title: "Midterm · Fall 2026",
  short: "CP1 Midterm",          // running header text
  // the exam identifier in the QR codes, CP1-F26-M: capitals and digits only
  course-code: "CP1",
  term-code: "F26",
  exam-code: "M",
)

= Theory questions

#question("Title", max: 2, weight: 3)[
  Question text...
  #answer(lines: 3)[The solution.]
]
```

`= ...` starts a section. Text is written as in Typst: `*bold*`, `_italic_`, `` `code` ``, `$x^2$` for math, `+` for a numbered list and `-` for a bulleted one.

The identification block has character boxes for the first and last name and a line for the student's identifier: a student ID or an email address, whichever the class list holds. The label before that line is set by the generation app when you import the class list ("Student ID" or "Email", as the list holds), so the source needs nothing. Without a class list it is "ID", so that every student writes the same kind of identifier. `id-label: "..."` in `exam.with(...)` overrides it.

Below the identification, a box of instructions for the students: a black or blue pen, how to fill in and cancel a multiple-choice answer (only if the exam has multiple choice, with a circle and a square drawn filled and crossed out), writing only in the answer spaces, not writing on the QR codes or the corner squares, handing in every page. `instructions:` in `exam.with(...)` changes it: `auto` (the default), `none` (no box), your own text (`[...]`), or the default rules followed by yours: `instructions: default-instructions[Calculators are allowed.][No phones on the desk.]`. The solutions PDF has no instructions.

## Questions and grading

- `#question("Title", max: 4, weight: 10)[...]`: a question with a bold title, its maximum points and its weight. The grading prints nothing. Weights can add up to any number: the final score is normalized to a percentage. `bonus: true` marks a bonus item (a BONUS tag; its weight is not counted in the total, so it can push the score above 100%). `skip: true` (also on `#long-question`) leaves the question out of both PDFs: not numbered, not graded, kept in the source to put back later (the editor's skip button on each question card).
- `#long-question("Title", max: 8, weight: 10, pages: 2, lines: true)[question text][model answer]`: a question answered on full pages after it (an essay, a long proof, a large drawing). `pages`: how many answer pages (each titled "Answer page – Question 5"); `lines: false` makes them empty frames, read as drawings (not transcribed, like a `#sketch`). The question text has no answer space of its own and no parts; the model answer, in the second brackets (optional), shows in red in the solutions PDF, which has no answer pages.
- `#part(max: 1, weight: 2)[...]`, inside a question: a sub-question, lettered a), b)... (a question's only part has no letter: the question looks like a single one, graded as Q3; the exam editor writes every sub-question so) A question with parts has no `max` and `weight` of its own and all its answer space inside the parts: the build stops with an error otherwise. Introductory text before the parts is fine. If one answer covers several steps, write the steps as a list (`#enum(numbering: "a)", [...], [...])`), not as parts.
- Every item with answer space needs `max` and `weight`: the build warns otherwise, and reports the total weight.
- A graded question, or a part, never splits across pages: if it doesn't fit, it moves to the next page whole, with its answer space. A question with parts may split between parts.

## Answer space

Every answer space is one of these, so that the proof-reading exam PDF shows blank space and the solutions PDF shows the answer in red. Answer space drawn any other way is not in the layout file, so it is neither read nor cropped.

| Function | Proof-reading exam PDF | Solutions PDF |
|---|---|---|
| `#answer(lines: 3)[...]` | ruled lines in a frame | the answer, with a red rule on its left |
| `#blank[...]` | a blank from just after the text to the end of the line (`width: 5cm`: that long) | the answer in place of the blank |
| `#sketch(height: 6cm)[...]` | an empty frame to draw in (a flow chart, a diagram), that high | the answer, with a red rule on its left |
| `#note[...]` | nothing | a short note (after multiple choice) |
| `#long-question(..., pages: 1)[...][...]` | full answer pages after the question, ruled or (`lines: false`) empty | the model answer, with a red rule on its left |

A code answer is an `#answer` whose solution is a code block:

````typst
#answer(lines: 6)[
  ```python
  def double(x):
      return 2 * x
  ```
]
````

`#sketch` keeps the height you give it, up to one page: a question never splits, so a taller sketch is cut to what fits on a page below the start of its question. What follows the sketch in the same question isn't counted: if it runs past the bottom margin, the build warns; make the sketch shorter. Sketches aren't transcribed while grading: the comment suggestion looks at the drawing itself (with the transcription model), against the solution's text, so give the solution as text (an `#image(...)` in it shows in the solutions PDF, but the model doesn't see it).

`#note` gives the student no space, so it is only for notes after multiple choice.

## Multiple choice

- `#choices([`int`], [`float`], correct[`num`], [`str`])`: one answer, round bubbles on one line (`inline: false`: one per line); `correct[...]` is the right one, filled in the solutions PDF.
- `#checkboxes(correct[...], [...], ...)`: "mark all that apply", square boxes in two columns (`columns: 3` to change).
- A question (or a part) holds at most one `#choices` or `#checkboxes`, and then no other answer space (`#answer`, `#blank`, `#sketch`): the build stops otherwise. For several, use parts.

Bubbles are read automatically, with error marks placed on the annotated PDF. A student who changes their mind crosses the old bubble out with a large X (the header explains it).

## Code and tables

- `` `print("hi")` ``: inline Python, highlighted. Code blocks in triple backticks are Python by default; ```` ```txt ```` for plain text.
- `#listing[```python ...```]`: a code block with line numbers.
- Tables are Typst's: `#table(columns: 2, [*Input*], [*Output*], [`3`], [`9`])`, with zebra rows and rules above and below.

## Page breaks

Usually none are needed, since questions never split. To force one: `#pagebreak()`. The two PDFs paginate differently (the solutions take less room): `#if not solutions { pagebreak() }` breaks in the proof-reading exam PDF only.

## Building

**Save** with **Build on save** on in the generation app's Exam editor, or `omr build` in the working folder. Both PDFs land next to the source; the layout and items files in `build/`. Errors in the source (a misspelled function, a missing bracket) are shown with the line. **Check both PDFs after editing.**

## Editing after printing

Print from the generation app (Make exam copies PDF): it writes a snapshot of the exam as printed, and grading uses it. Editing or rebuilding the exam afterwards doesn't affect grading; once scans have been read, new copies are refused, since they wouldn't match.

## Changing the style

Edit the working folder's copy (`build/omr.typ`) for one exam, or the package's (`omr/typst/omr.typ`) for new exams. Marker and QR code size and position, box sizes and paper size need no code change: the layout file follows. Exception: the **bubble size** (4 mm), since bubble reading measures ink within 1.3 mm of the centre and in a ring 2.4–3.4 mm around it (`omr/bubbles.py`).

Print settings (font, gray levels, outline thickness) come from the printer calibration and are given to the style at each build: don't hard-code them in the style.
