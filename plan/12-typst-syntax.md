# Part 12: typst syntax update (one function per sub-question type)

**Status: planned 2026-10-30 (the user), not started.** Settled in conversation; nothing is implemented. Replaces "option B" of `plan/11-editor.md` and settles "Question kinds declared, not guessed" (`no_git/TODO_low_priority.md`). Comes before the randomization proof of concept (`plan/9-variants.md`), so the shuffle is written once on the new functions.

## Why

Today every sub-question is a `#part(max:, weight:)[text + answer]` and its type is guessed from its answer (`#answer`, `#blank`, `#sketch`, `#choices`, `#checkboxes`). The editor, the build's checks and the items file all re-derive the type. With one function per type the type is declared, the points sit on the sub-question, and `#question` becomes a pure group.

## The syntax

```typst
#question-group(title: "Loops")[
  Intro text for the whole group (optional).

  #multiple-choice[Which loop runs at least once?][
    - `for`
    - #correct[`do-while`]
    - `while`
  ][
    The note, for the solutions PDF (optional).
  ]
  #fill-gaps(weight: 2)[Write the value of each expression.
    + `7 // 2` #blank[`3`]
    + `len("ab")` #blank[`2`]
  ]
  #open-question(max: 3, weight: 2, lines: 4)[Explain recursion.][The solution.]
  #drawing(max: 2, weight: 1, height: 6cm)[Draw the stack.][The expected drawing.]
  #fill-gaps(weight: 1)[A loop that never ends is an #blank[infinite] loop.]
]

// a type function alone: an implicit group of one, no letter, no title needed
#multiple-choice[What is 2 + 2?][
  - 3
  - #correct[4]
  - 5
]
```

Trailing blocks, always in this order: **[text][answer][note]**. The answer block is the options (a list) for `#multiple-choice`, the solution for `#open-question` and `#drawing`; the note is only for `#multiple-choice`. The user's choices, 2026-10-30: lists with `#correct[...]` for the options (not comma-separated values: Typst needs brackets or quotes there); the solution a trailing block, not `solution:`.

- **`#question` is renamed `#question-group(title: ...)`**: no points, no answer space of its own, an optional intro, then sub-questions. `#part` is removed. **Strict (the user, 2026-10-30)**: the intro comes first (text, `#listing`, anything without answer space), then only type functions; text between or after the sub-questions is a build error (it belongs in the next sub-question's text).
- **Types**: `#multiple-choice` (replaces `#choices` and `#checkboxes`: the shape follows the number of `correct[...]` options, one → round bubbles, two or more → square boxes in columns ("mark all that apply"), none → a build error; no flag, the user's choice 2026-10-30; a mark-all with a single correct option prints as one answer), `#open-question` (replaces `#answer`), `#drawing` (replaces `#sketch`), `#fill-gaps` (new; replaces `#short-answers`, merged 2026-10-30: a list of expressions with a `#blank` each is a fill-gaps question, a sentence with gaps too). `#essay` (renamed from `#long-question`, otherwise as it is: its pages come after the question's block; it is never a sub-question: the build rejects an `#essay` inside a `#question-group`, the user, 2026-10-30). `#note` becomes the optional third block of `#multiple-choice` (solutions PDF only). `bonus:` is on every type function; `skip:` on groups, standalone calls, `#essay` and also on sub-questions (the user, 2026-10-30): a skipped sub-question prints and records nothing and takes no letter, the following letters shift (a group left with one prints without a letter); the exam writer checks the lettering.
- **Defaults** (the user, 2026-10-30): no weight on a group, `weight:` on every type function (standalone or in a group) defaulting to 1; `max:` defaults on `#multiple-choice` to the number of `correct[...]` options (1 point each, as 1 point per gap in `#fill-gaps`), is required on `#open-question` and `#drawing`, and does not exist on `#fill-gaps`.
- **Letters**: a sub-question gets its letter a), b)... when its group has more than one, none when alone.
- **A standalone call** (a type function at the top level) is an implicit group of one: the Qn box and its text, no letter. Its `title:` is optional (a bold title if given); on a sub-question inside a group `title:` is silently ignored (the user, 2026-10-30). **Every argument is named, on every function (the user, 2026-10-30), the title included**: `#question-group(title: "Loops")`, `#essay(title: "Essay", ...)`.
- **How the style knows** (prototype checked 2026-10-30, in the scratchpad, outside the project): *not* a state flag with counters stepped inside a `context` (tried first: the question counter shifted, the layout didn't converge and the group sizes came out wrong). Instead every function places a fixed marker (`metadata` labelled `<omr-mark>`: group start, group end, sub-question; nothing for a skipped one) and numbers and letters are derived when displayed: a `context` queries all the markers, finds the one just placed, and walks them (depth → group or standalone; question number; letter and group size). Worked on a standalone call, a group of 3 with one skipped (a, b, c), a group left with one (no letter), numbering continuing across both; no layout problem. Options read from the block's `list.item` children (children of the block are `list.item`s, not a `list`); anything else panics with a clear message ("options block: only list items are allowed, found text").
- **`#blank`** is valid only inside `#fill-gaps` (the build rejects it elsewhere).

## `#fill-gaps`, an autonomous type

- **Points**: no `max:`. 1 point per gap; the gaps have none of their own. `weight:` and `bonus:` as on the other types. Score = the number of gaps minus the sum of the grader's error marks (X = 1, ~ = 0.5), never below 0 (the stamps X and ~ are errors that are subtracted, as in the other types: confirmed by the user, 2026-10-30).
- **Reading**: the transcription model gets only the single gap crops (as for blanks now). Grading lists the transcriptions under the crop with each gap's solution beside it (gap 1: `infinte`, solution `infinite`...: one list, the user's choice) so the grader compares them (the user, 2026-10-30); the comment suggestion uses them too.
- **Grading display** (the user, 2026-10-30): the grader sees the **scan crop of the whole text block** (printed text and the student's handwriting in the gaps), not the transcription, and marks it with the usual stamps (X = 1 error, ~ = 0.5), placed anywhere on the crop; no per-gap buttons, and the app does not know which gap has the error (the score rule is under Points). The annotated PDF is like the other types' (the user, 2026-10-30): the stamps on the text block, no solutions listed. Needs one more recorded area per question: the text block's position (a new layout kind next to the gaps' areas).
- **Editor** (the user, 2026-10-30, option A): its own card, the tool row of the others (title, weight, bonus, skip), one text area with light markup in which a gap is written `[[answer]]` (``In Python, a loop that never ends is an [[infinite]] loop``); a "Make gap" button wraps the selected text; the line "3 gaps, 3 points" below; lists written as lines starting with `+`. The brackets are enough (no preview line); the answers inside `[[...]]` are coloured (syntax highlighting): the text field is a small `ui.codemirror` with its own highlight for `[[...]]` and the light markup, not a plain text area (cost: auto-sizing, and "Make gap" reads the selection through JS). On save `[[x]]` becomes `#blank[x]`, read back the other way; a `#blank` with arguments (`width:`) stays as Typst text. Not chosen: the text with `___` and a separate list of answers.
- **Gaps in code blocks** (`raw` text can't hold a `#blank`): the same `[[answer]]` mark written inside the code block (the user, 2026-10-30), replaced by an answer area of the code line's height; the solutions PDF shows the code with the answers in red. Stage 2. **Fallback for languages that use `[[`** (Python nested lists, Bash, Lua): a named argument `gap-delimiters: ("{{", "}}")` on `#fill-gaps` sets the marker for that question (default `("[[", "]]")`); the editor reads and writes the question's own delimiters. Not chosen: a backslash escape.

## Stages

**Stage 1: the syntax update, `#fill-gaps` for text gaps** (~2.5 sessions)
1. The style (`omr/typst/omr.typ`): `question-group`, the type functions, the markers (`<omr-mark>`) and the numbers and letters derived from them, `#fill-gaps` with the text-block area and gap areas (accepting `gap-delimiters` already, so stage 2 doesn't change the syntax); `skip:` on sub-questions, `bonus:` and the defaults of `max:` and `weight:` on every type function; the template (`omr/templates/exam-template.typ`: one of each type, a group, a standalone call) and `tests/data/` midterm rewritten by hand and rebuilt (positions may move: copy the outputs there).
2. The build (`omr/build.py`) and items file (`omr/items.py`): records from the functions' declared type, `choice_errors` replaced by structure checks (`#blank` outside `#fill-gaps`, text between or after the sub-questions of a group, an options block that is not a list, `#multiple-choice` with no `correct`, answer space outside type functions), the fill-gaps item (max = gaps, text block area).
3. The editor parser (`omr/editor.py`): a block is a `#question-group` or a standalone type call; `group`/`write_group` over the new functions (one sub-question written standalone, several as a group; two → wrap, back to one → unwrap); the cards (`omr/gui/editor.py`) incl. the fill-gaps card (the question's `gap-delimiters` read and written); round trip `write(parse(text)) == text` kept.
4. Grading and reading for fill-gaps: the whole-text crop with the usual X and ~ stamps placed anywhere on it, the list of transcriptions with the solutions beside them, the score rule (gaps minus errors), `assist` (gap crops only), the annotated PDFs (`export`), the Compare view.
5. Tests (about 70 references to `#question`/`#part`/`#choices`... in `tests/`), docs (`omr/docs/writing-exams.md`, `docs/workflow.md`, `README.md`, `CLAUDE.md`: Functions table, Exam file skeleton), `plan/HISTORY.md`.

**Stage 2: gaps in code, polish** (separate from stage 1: the user's choice, 2026-10-30; no rework, Grading, scoring and the export are written once in stage 1) (~1 session): the marker in code blocks, the solutions PDF, the editor card for it, tests, docs.

No halfway point inside stage 1: the style, build, editor and tests move together. No backward compatibility (CLAUDE.md): `#question`, `#part`, `#choices`, `#checkboxes`, `#answer`, `#sketch`, `#long-question` (now `#essay`), a standalone `#note` (now the third block of `#multiple-choice`) and `#blank` outside `#fill-gaps` are removed, no aliases, no migration; the user's midterm folder gets "Update the style" and its source rewritten by hand.

## Costs and risks

- The markers' `query` cost grows with the number of questions (each display walks all the markers): fine at exam size, to measure on a long exam.
- A graded sub-question never splits across pages (today's rule for `#question` and `#part`) must move to the type functions; check both PDFs after the style changes (the solutions PDF changes the pagination).
- The fill-gaps text block area must be measured like the sketch's `<omr-start>` markers (`here().position()` gotcha: put `record(...)` first inside the box).
- Hand-written exams in the old syntax stop building (no migration).

## Open points

- Fill-gaps loses `max:` independent of the gap count (1 point per gap): a row that should count double needs two gaps. The per-row Grading view of short answers goes with the whole-text crop.
- Variants (`plan/9-variants.md`): `pick`/`between` and the option shuffle are written on these functions after this update.
