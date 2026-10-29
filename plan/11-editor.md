# Part 11: an exam editor in the generation section

**Status: plan (2026-10-29), not implemented.** To build before the first release. The user chose the simplest version (option A below): the editor reads the exam's `.typ`, lets the user add, remove, reorder and edit questions, and writes the `.typ` back. The `.typ` stays the only source.

## Why

Today an exam is written by hand in Typst (card 2, "Edit the questions in your editor, then build"). An editor in the app lowers the entry barrier for faculty who don't know Typst, and makes the planned Markdown → Typst converter (`plan/7-markdown-typst.md`) unnecessary once it covers the question kinds (option B, later).

## Options considered

| | Option | Cost | Hand edits to the `.typ` |
|---|---|---|---|
| **A** | **Question blocks** (chosen): the `.typ` split into the header, the section headings and the top-level `#question(...)[...]` calls; each question a card with its title, max and weight as fields and its body as Typst text | ~2 sessions | kept: blocks not touched are written back byte for byte |
| B | A, plus a form per question kind (options with a "correct" toggle, answer lines and solution, blanks as rows, sketch height); bodies the editor can't read back fall back to Typst text | A + 2–3 sessions | kept |
| C | The editor owns the questions (JSON) and generates the `.typ` | 3–4 sessions | lost: the `.typ` becomes an output |

C was set aside: a second data format, and a `.typ` that can no longer be edited by hand. B can come after A, on the same parser.

## Design (option A)

### The parser: `omr/editor.py`

- `parse(text) -> list[Block]`, `write(blocks) -> str`, with the invariant **`write(parse(text)) == text`** for any file: what the editor doesn't understand it keeps as is.
- Blocks, in file order:
  - `header`: everything up to the end of `#show: exam.with(...)` (imports, the exam's details). Not editable in the editor (shown read-only; Open edits it by hand).
  - `section`: a level-1 heading line `= ...`; its text is editable.
  - `question`: a top-level `#question(args)[body]`, with the `//` comment lines just above it (the template's explanations stay with their question). Fields read from `args`: the title (first positional string), `max:`, `weight:`, `bonus:`, `answer-pages:`; editing a field rewrites only `args`. The body is the text between the brackets.
  - `raw`: anything else (blank lines, `#let`, `#pagebreak()`, later `#alternatives(...)`), kept verbatim and shown as a gray "Typst code" block that can be moved but not edited.
- The scanner matches brackets and parentheses in the right **mode**: in code (the arguments) it skips strings `"..."` and comments; in markup (the body) it skips `\[` escapes, comments, inline raw `` `...` `` and raw blocks ```` ```...``` ````, and enters code again after `#`. This is the fragile part: it only has to find where a top-level call ends, not understand Typst.
- A question with parts: `max`/`weight` fields hidden (the grading is in the `#part`s of the body); the body edited as text like any other.

### The page: `/generate/edit`

- Opened by **Edit questions** in card 2, next to Open (only when the folder has a source). Orange, theme cards, the home button and the working folder in the header, like generation.
- Left, the list of blocks: section headings as dividers (editable text), questions as cards (title, max, weight, bonus, the body in a code text area, folded to its first lines until opened), raw blocks in gray. Per question: move up/down (across sections too), duplicate, remove (with confirmation).
- **Add question**: a menu of the kinds, taken from the template itself (`omr/templates/exam-template.typ`, parsed with the same parser: one source for the examples): multiple choice, mark all that apply, short answers, parts, open question, sketch, code answer. Inserted after the open question, or at the end of the section. **Add section** likewise.
- **Save** writes the `.typ` (the previous version kept once as `build/<name>.typ.bak`), then **Save and build** runs the existing build (`common`'s build step). A `BuildError` (file, line) is shown on the card of the question holding that line.
- **Preview**, right: the pages of the proof-reading exam PDF as images (PyMuPDF, already a dependency) after each build; a question card's "Show" scrolls to its page (the page of its grading record in the layout file).
- **Changed on disk**: the file's modification time is checked before Save; if the file was edited outside meanwhile, the editor asks to reload (unsaved edits shown) instead of overwriting.

### What doesn't change

Build, the layout and items files, Read, the store, the snapshot: the editor only writes the source. Once scans were read, editing is allowed as today (grading uses the snapshot); a warning in the page says the edits won't change the exam already printed.

## Steps

1. **Parser and writer** (session 1): `omr/editor.py`, `tests/test_editor.py`: the round trip on the template, the test exam (`tests/data/`) and edge cases (brackets in strings, comments, raw blocks, `\[`, nested calls, a file with no question, a broken file: an unmatched bracket makes the rest one raw block and the editor shows a warning); the operations (field edit, add, move, remove) giving the expected text.
2. **The page** (session 2): `omr/gui/editor.py` (or in `generate.py` if small), the button in card 2, Save, Save and build, the preview, the conflict check; a case in `tests/test_gui.py` (add a question, save, build).
3. Docs: `omr/docs/writing-exams.md` and `docs/workflow.md` (the editor as the first way, hand editing as the full one), the working folder's README, `CLAUDE.md` (module, page).

## Later (option B)

Forms per question kind, written in one fixed shape the parser can read back; a body in another shape stays Typst text. The question text still needs Typst for code (backticks) and math (`$...$`). Also possible later: the exam's details (title, codes, instructions) as a form, the variants (`plan/9-variants.md`: `pick`/`between`, `#alternatives`) shown in the cards.

## Risks

- The scanner's modes: a case it gets wrong could cut a question in the wrong place. The round-trip invariant and a check after parsing (every `question` block's text starts with `#question(` and ends with `]`) keep a wrong cut from being written: the editor then refuses the file and says why.
- Bodies edited as text can be broken Typst: only the build tells; the error is mapped back to the card.

## Open questions

- Text area or a code editor with Typst highlighting (NiceGUI's `ui.codemirror`, served locally: to check that it makes no network call).
- Whether Save always builds (about a second) or Build stays separate.
