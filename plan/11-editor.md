# Part 11: an exam editor in the generation section

**Status: option A done (2026-10-29, Mac), to try in the app.** `omr/editor.py`, `omr/gui/editor.py`, `tests/test_editor.py`, `test_gui.py` (`test_exam_editor`). Differences from the design below, decided with the user: **no page preview** (the rule of no full-page previews in the app; but on 2026-10-29 the user asked for one, the editor's exception: a panel beside the cards shows the last proof-reading exam PDF built, in the browser's PDF viewer (an iframe of `/generate/edit/pdf`, reloaded after each build), open by default, its border dragged (`gui.toml` `editor_split`), hidden by the tool bar's button (`editor_preview`); a Build on save switch in the tool bar (`editor_build_on_save`, off by default); right of it a Student copy / Solutions switch, the PDF in the preview (`editor_solutions`; switching saves and builds first when the edits aren't built); Ctrl+S (⌘S) saves, also in a text field): each question's page button opens it and says the question's first page (from the layout file, when it is newer than the source); the bodies in a plain monospace text area (no `ui.codemirror`); Save in a tool bar (Save and build, a second button, removed on 2026-10-29: the Build on save switch right of Save) under the header that doesn't scroll (the file name on its right; Open PDF, removed on 2026-10-29: the preview shows the PDF). A file the parser can't take apart (a bracket left open) is refused, with its line, and opened in the text editor instead. The user chose the simplest version (option A below): the editor reads the exam's `.typ`, lets the user add, remove, reorder and edit questions, and writes the `.typ` back. The `.typ` stays the only source.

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
  - `question`: a top-level `#question(args)[body]`, with the `//` comment lines just above it (the template's explanations stay with their question). Fields read from `args`: the title (first positional string), `max:`, `weight:`, `bonus:`, and for a `#long-question(args)[body][solution]` (2026-10-29) `pages:` and `lines:`; editing a field rewrites only `args`. The body is the text between the brackets; a long question's model answer, in its second brackets, has a text area of its own.
  - `pagebreak` (2026-10-29): a line `#if not solutions { pagebreak() }` (the proof-reading exam PDF only, the default when added) or `#pagebreak()` (both PDFs); a card with a switch "Also in the solutions PDF", added from the + menus or Add page break, moved and removed like the others.
  - `raw`: anything else (blank lines, `#let`, later `#alternatives(...)`), kept verbatim and shown as a gray "Typst code" block that can be moved but not edited.
- The scanner matches brackets and parentheses in the right **mode**: in code (the arguments) it skips strings `"..."` and comments; in markup (the body) it skips `\[` escapes, comments, inline raw `` `...` `` and raw blocks ```` ```...``` ````, and enters code again after `#`. This is the fragile part: it only has to find where a top-level call ends, not understand Typst.
- A question with parts: `max`/`weight` fields hidden (the grading is in the `#part`s of the body); the body edited as text like any other.

### The page: `/generate/edit`

- A tab of the generation section, **Exam editor**, next to **Generate** (the cards; called Steps until 2026-10-29), in the section's header (disabled until the folder has a source; at first an Edit questions button in card 2, made a tab on 2026-10-29). Orange, theme cards, the home button and the working folder in the header, like generation. Leaving with unsaved edits (a tab, home, closing the window): the browser asks.
- Left, the list of blocks: section headings as dividers (editable text), questions as cards, raw blocks in gray. A question folded shows only its number, its kind (`editor.kind`: Multiple choice, Mark all that apply, Short answers, Parts, Open question, Drawing, Essay, Text) its title and the start of its body (no hover text, 2026-10-29); opened, a toolbar (max, weight, bonus, an essay's pages and lines, the PDF, move, duplicate, add, remove), then the title and the body in a text area (2026-10-29). Per question: move up/down (across sections too), duplicate, remove (with confirmation). Every block but the header also dragged by its handle (2026-10-29; the browser's drag and drop, mouse only: the editor is used on the PC), dropped before the card it lands on when moving up, after it when moving down (`editor.move_to`); a drag folds every question.
- **Add question**: a menu of the kinds, taken from the template itself (`omr/templates/exam-template.typ`, parsed with the same parser: one source for the examples): multiple choice, mark all that apply, short answers, parts, open question, sketch, code answer. Inserted after the open question, or at the end of the section. **Add section** likewise.
- **Save** writes the `.typ` (the previous version kept once as `build/<name>.typ.bak`), then, with Build on save, runs the existing build (`common`'s build step). A `BuildError` (file, line) is shown on the card of the question holding that line.
- Preview (2026-10-29: the last build in a side panel, the browser's PDF viewer; see the status above): also, per question, a page button that opens the PDF and names the question's first page.
- **Changed on disk**: the file's modification time is checked before Save; if the file was edited outside meanwhile, the editor asks to reload (unsaved edits shown) instead of overwriting.

### What doesn't change

Build, the layout and items files, Read, the store, the snapshot: the editor only writes the source. Once scans were read, editing is allowed as today (grading uses the snapshot); a warning in the page says the edits won't change the exam already printed.

## Steps

1. **Parser and writer** (session 1): `omr/editor.py`, `tests/test_editor.py`: the round trip on the template, the test exam (`tests/data/`) and edge cases (brackets in strings, comments, raw blocks, `\[`, nested calls, a file with no question, a broken file: an unmatched bracket makes the rest one raw block and the editor shows a warning); the operations (field edit, add, move, remove) giving the expected text.
2. **The page** (session 2): `omr/gui/editor.py` (or in `generate.py` if small), the button in card 2, Save, Save and build, the preview, the conflict check; a case in `tests/test_gui.py` (add a question, save, build).
3. Docs: `omr/docs/writing-exams.md` and `docs/workflow.md` (the editor as the first way, hand editing as the full one), the working folder's README, `CLAUDE.md` (module, page).

## Later (option B)

**Source view** (2026-10-29): a Visual / Source switch in the tool bar, in place of Open the source; Source edits the whole file in `ui.codemirror` (bundled with NiceGUI: no network), coloured by `editor.highlight` (CodeMirror has no Typst mode: mark decorations from the scanner, comments, strings, raw, math, functions, keywords, parameters, numbers, headings, escapes); it opens by itself when the cards can't show the file (a bracket left open) or the build fails (the error line marked); back to Visual only once the text can be taken apart.

**Started 2026-10-29, kind by kind** (the user). Decided: the fields take light markup (`` `code` ``, `*bold*`, `_italic_`, `$math$`, lists; `\$ \* \_ \`` the characters), everything else escaped when written (`editor.escape`/`unescape`; a field holding more than that, `#listing` for instance, keeps the body as Typst text). Done: **multiple choice** (`editor.choice_form`/`choice_body`: the text, the options with one correct (a radio), dragged by a handle and removed, Add option, On one line / One per line, the note; Save refuses fewer than two options or none correct; written as text, `#choices(...)`, `#note[...]`); **mark all that apply** (2026-10-29: the same form, `multi`, a checkbox per option, any number correct, a Columns select 1–4 in place of the layout toggle, `#checkboxes(..., columns: n)` written only when not 2; `editor.block_form`, `FORM_KINDS`); **short answers** (2026-10-29: `editor.blank_form`/`blank_body`: the text, then the blanks, a prompt and an answer per row, dragged and removed, Add blank; written `+ prompt #blank[answer]`, one per line; no width (the user: the blank ends its line, a width only shortens the line), a body with `width:`, text after a blank or a blank mid-sentence stays Typst text; Save refuses no blank or a blank without an answer). Next: the element editor below, in place of a form per kind (the user, 2026-10-29).

### Element editor (planned 2026-10-29, done 2026-10-30: replaces the per-kind forms)

**Status (2026-10-30):** steps 1 and 2 done: `editor.elements`/`write_elements`/`element_form`/`form_text`/`allowed`/`element_problems`, the card's element list (`omr/gui/editor.py`: `element_list`, `element`, `part_element`; rows dragged within their own list); `block_form`, `form_body` and `FORM_KINDS` removed; tests `test_elements*`, `test_allowed`, `test_exam_editor_elements`. Docs done. An answer or drawing written on several lines is shown dedented and written back on its own indented lines when edited.

**Why.** The forms so far are per kind (`editor.kind` guesses it from the body), so a question of another shape, a question with parts or a mixed one (a sketch and lines) stays Typst text as a whole. Since the build checks each item's integrity (`build.choice_errors`, 2026-10-29: one `#choices` or `#checkboxes` and nothing else, or any written answer spaces), the editor can instead give every question the same card: **a list of elements**, each with its own small form, parts holding elements of their own. The kind no longer matters for editing (the folded card's badge stays, as a summary). The user chose this over continuing kind by kind (about the same cost; parts would need it anyway).

**Elements** (top-level in a question's body, or in a part's):

| Element | Typst | Form |
|---|---|---|
| Text | markup between the calls | a text area, light markup (as the forms' fields) |
| Lines | `#answer(lines: n)[model answer]` | lines, the model answer |
| Short answers | `+ prompt #blank[answer]` lines | the form done on 2026-10-29 (prompt, answer per row) |
| Drawing | `#sketch(height: 6cm)[expected drawing]` | the height (cm), the expected drawing |
| Multiple choice | `#choices(...)` | the form done (options, the correct one, layout) |
| Mark all that apply | `#checkboxes(...)` | the form done (options, the correct ones, columns) |
| Note | `#note[...]` | a text field (solutions PDF only) |
| Part | `#part(max:, weight:, bonus:)[...]` | max, weight, bonus, then its own elements (one level: no parts in parts) |
| Typst | anything else (`#listing`, a blank mid-sentence, a `#let`, a call with arguments the forms don't know) | a monospace text area, kept byte for byte |

A text segment the light markup can't hold (`editor.unescape` → None) is a Typst element, not the whole body: the fallback is per element.

**The card.** Opened: the tool row as now (max and weight hidden when the question has parts), the title, then the elements, each a row with a drag handle, a small label (Text, Lines...), its form and a remove button; under the list (and under each part's), **Add** with the elements allowed there:
- an item (a question without parts, or a part) without answer space: everything (Part only at the question's level and only if the question has no answer space of its own);
- an item with multiple choice: Text, Note, Typst;
- an item with written answer space (Lines, Short answers, Drawing): Text, Lines, Short answers, Drawing, Note, Typst;
- a question with parts: Text, Part, Typst (the text before or between the parts).
So the editor can't write what the build refuses; the build check stays for hand edits and Typst elements. Elements are dragged within their list (the question's or a part's), not across. Adding the first Part to a question moves its max and weight to the part.

**Essay** (`#long-question`) keeps its card (pages, Lines / Blank, the model answer); its text is elements too (Text, Typst: no answer space).

**Parser** (`omr/editor.py`): `elements(body) -> list[Element]` and `write_elements(list) -> str` with **`write_elements(elements(body)) == body`** (the indentation, blank lines and spacing between elements kept in the elements, as the blocks keep theirs); the scanner already finds where a top-level call ends in markup. A `#part` recursed into once. `choice_form`/`blank_form` become the forms of their elements; `kind()` stays for the badge only. An element edited is written in its fixed shape; the others untouched.

**New questions**: the + menu keeps the template's examples, one per kind (`omr/templates/exam-template.typ`, the one source), each opening as a card with its elements filled in, a starting point to add to or trim; at the top a **Custom question** (the user, 2026-10-29): a title, max and weight, one empty Text element, to build a mixed question from scratch.

**What doesn't change**: the style, the build, reading, the store; Source view; Save, Build on save, the error on its card.

**Steps**
1. Parser and writer of elements, with the round trip on the template, the test exam (`tests/data/`, parts with choices, blanks and lines) and edge cases; the rules of the Add menu as a function (`allowed(elements, level)`) tested alone. About half a session.
2. The card: element rows, the forms of Lines, Drawing, Note, Part (the choice and short-answers forms moved in), Add with the rules, drag within a list; `tests/test_gui.py` cases (a part added, an element moved, a Typst element kept). About 1–1.5 sessions.
3. Docs (`writing-exams.md`, `docs/workflow.md`, `CLAUDE.md`), this plan's status.

**Not now**: a blank in a sentence as an inline field (a Typst element meanwhile); dragging elements between parts; parts in an essay.

### Question groups (planned 2026-10-30, done 2026-10-30: replaces the element editor's card)

**Status (2026-10-30):** done: `editor.group`/`write_group`/`Sub`/`new_sub`/`SUB_TYPES`, `allowed` levels `sub` and `intro`; the card's `group_view` (`omr/gui/editor.py`; a question that isn't a group keeps the element list); Custom question a title only; the presets without the question with parts; tests `test_groups*`, `test_exam_editor_groups`; docs. Empty elements (a Text just added) write nothing.

**The user's model** (2026-10-30): every `#question` is a **group** of sub-questions, as many as wanted, each of one type with its own points; shown lettered a), b)... (the parts); a group with one sub-question shows no letter and looks like a single question. Groups have **no points of their own**. The "question with parts" kind becomes obsolete: any question gets a second sub-question.

**Sub-question types**: Short answers (`#blank` rows), Open question (`#answer` lines), Drawing (`#sketch`), Multiple choice (`#choices`), Mark all that apply (`#checkboxes`). Mixing types in a group is fine, multiple choice and mark all that apply included (each sub-question is its own item). **Long question** (`#long-question`, pages) stays a group of its own, not mixable (its pages come after the question's block: Typst can't break a page inside a block).

**Nothing changes outside the editor**: the Typst syntax, the build, its integrity check (per item), reading, grading, the store. A question with parts already is a group of separately graded items; a plain question is a group of one. The editor writes:
- one sub-question: a plain `#question("Title", max:, weight:, bonus:)[text + answer]` (its points written on `#question`, shown in the card as the sub-question's); **changed 2026-10-30 (option A, the user: points never on the group)**: one sub-question is a `#part` too, the style printing a question's only part without its letter and recording it without one (item Q3); one function per type (option B) later, `no_git/TODO_low_priority.md`;
- several: `#question("Title")[intro #part(max:, weight:, bonus:)[text + answer] ...]`;
- from several back to one: a plain question again (the letter goes).

**The card**: the group's title, an optional intro (Text, Typst elements), then the sub-questions, each a box: its letter (none when alone), its type, max, weight, bonus, its text (Text, Typst elements: a `#listing` for instance), its answer form (the forms of the element editor: options, blanks, lines and model answer, height and expected drawing), a Note after multiple choice; dragged within the group, removed (the bin). Under them **Add sub-question** → a type. One answer per sub-question: the Add menu inside a sub-question offers only Text, Typst (and Note with multiple choice).

**New questions** (+ menu): one preset per type (from the template: Multiple choice, Mark all that apply, Short answers, Open question, Drawing, Long question) and Custom question (a group with one empty Open question? to settle); "Question with parts" leaves the menu (the template keeps a question with parts as the example of a group, renamed).

**Parser** (`omr/editor.py`): `group(body)` over `elements`: the intro (the elements before the first part), then the sub-questions (each part's elements; a plain question's whole body is one sub-question with the question's max, weight, bonus); `write_group` the reverse (one sub-question: plain; several: parts). A sub-question its type from its answer element. Round trip byte for byte while nothing is edited.

**Hand-written questions that don't fit** (lines and a drawing in one part, two answers in one sub-question, Typst between the parts, intro text after a part): shown with the extra content as Typst elements in their sub-question (or the intro); they still build. A question the group can't show at all stays editable in Source.

**Steps**: 1. `group`/`write_group` and the conversions (one ↔ several), tests on the template and the test exam (about half a session). 2. The card (the sub-question boxes, Add sub-question, drag, points per sub-question; the element editor's forms reused) and `test_gui.py` (about half a session to one). 3. The template's presets, docs (`writing-exams.md`, `docs/workflow.md`, `CLAUDE.md`).

**Skip** (2026-10-29): `skip: true` on `#question` / `#long-question` leaves it out of both PDFs (the style returns nothing: not numbered, nothing recorded); a skip button in the opened card's tool row, the card then gray and without a number (the following ones numbered as in the PDFs). Card colours: questions the section's orange border, skipped gray, sections blue (light blue card), page breaks a white border.


Forms per question kind, written in one fixed shape the parser can read back; a body in another shape stays Typst text. The question text still needs Typst for code (backticks) and math (`$...$`). Also possible later: the exam's details (title, codes, instructions) as a form, the variants (`plan/9-variants.md`: `pick`/`between`, `#alternatives`) shown in the cards.

## Risks

- The scanner's modes: a case it gets wrong could cut a question in the wrong place. The round-trip invariant and a check after parsing (every `question` block's text starts with `#question(` and ends with `]`) keep a wrong cut from being written: the editor then refuses the file and says why.
- Bodies edited as text can be broken Typst: only the build tells; the error is mapped back to the card.

## Open questions

- Decided 2026-10-29: a plain text area (`ui.codemirror` maybe later, after checking it makes no network call); Save and Save and build separate.
- Later: the source edited outside while the page is open with nothing unsaved is read again by itself (done); with unsaved edits, Save asks (Reload, Overwrite, Cancel).
