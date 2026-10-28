# Part 9: variants per copy (question order and values)

**Status: plan (2026-10-28), not implemented.** An impact estimate discussed with the user. Decided 2026-10-28: too costly for now; kept in `no_git/TODO_low_priority.md`, and mentioned in the publication as a possible future development. The two options, if ever done, go together on one shared core.

## Why

Copies that differ make copying from a neighbour useless. Two options (`no_git/TO_DO.md`, "Variants per copy"):

- **Question order**: the questions (and maybe the multiple-choice options) shuffled per copy.
- **Values in a question**: placeholders with a list of values or a range, drawn per copy, and the solution computed from them (e.g. `#let a = pick(3, 5, 7)`, `#blank[#(a * n)]`).

Both need the same costly change: copies are no longer one build.

## Where we are

Every copy is the same build: one proof-reading exam PDF, one layout file (`build/<name>.omr.csv`), one items file (`build/<name>.items.json`). About ten modules take that single `Layout`: `read`, `crops`, `export` (annotated PDFs), `scan`, `store` (`bind_exam`: one exam, one page count), `printing` (`make_print_pdf`: every copy from one PDF), `snapshot`, `build`, the GUIs `app` and `scanread`.

What helps:
- The corner markers and the QR square are at the same place on every page of every variant: alignment, QR reading and grouping pages by copy (`scan`, `align`) don't change.
- The QR code already carries the copy (`<exam id>/<copy>/<page>`): Read can find a page's variant from it.
- No backward compatibility in this phase (CLAUDE.md): no migrations.

## Design

- **Variant**: a seed given to the build as `sys.inputs` (`variant`). Few fixed variants (A–D) or one per copy is a setting of the exam, not a different code path: once the core exists, a copy is a variant with its own seed. The difference is build time (N builds: seconds for 4, a minute or two for 100 copies), proof-reading (2–4 PDFs, not 100) and grading (with few variants the corrector sees the same solution many times and can compare answers within a variant).
- **Stable item identity**: each question keeps an identity from its place in the source (`question`, `part` as today, from the source order), separate from the number printed on a copy ("Q3" on one copy can be "Q5" on another). Grades, marks, comments, the scores CSV and Grading's item list use the stable identity; the printed number is per variant.
- **One layout per copy**: `layout_for(copy)` (through the variant of the copy, recorded in `copies.csv`), wherever positions are used.
- **Page 1 identical** in every variant (identification, instructions): the identification reads the same boxes everywhere.

## Steps

### Shared core (about 4–6 sessions)

1. **Typst** (small–medium): `sys.inputs.variant`; the stable identity recorded with each question and part (`<omr>` records, items file) besides the printed number.
2. **Build** (medium): build N variants (`build.py`, the generation app's Build): each its PDF, layout and items file (`build/variants/<v>/…` or a suffix). Checks across variants: the same items with the same max and weight, page 1 identical; the solutions PDF per variant.
3. **Exam copies PDF** (small–medium): `make_print_pdf` takes each copy from its variant's PDF; `copies.csv` records the variant of each copy.
4. **Snapshot** (medium): every variant's files in the zip, `exam.json` with the variants and each one's items; `unpack` and `restore_results` restore them.
5. **Read and export** (large, the biggest part): `layout_for(copy)` in bubbles, crops, footer, missing pages and duplicates (`store.recompute_page_flags` with each copy's page count), the annotated PDFs (`export`), `check_layout`. The store's `meta` keeps the exam; the page count moves per copy.
6. **Grading** (medium): the question text and solution of the copy's variant (items per variant), the overlays from the copy's layout, the comment suggestions given the copy's solution; the item list by stable identity.
7. **Tests and demo** (medium–large): `tests/synth.py` with variants; tests of build, print, read, grading and export with variants of different page counts.

### Values (+1 session)

8. `pick(...)`, `between(...)` in `omr.typ`, drawn from the variant's seed. Typst has no random numbers: a small seeded generator in the style (Typst Universe packages download on first use: not offline). The solutions computed in the source go to each variant's items file. Values inside code blocks wait for "fill the gaps" (`no_git/TO_DO.md`).

### Question order (+1–2 sessions)

9. Questions collected and shuffled within their section (sections stay in order); parts stay in order inside their question; questions with answer pages, and forced page breaks, kept where they are. Multiple-choice options shuffled: nearly free (the layout records which bubble is correct per variant).

## Order of work

The core with **values** first: the question order stays, so layouts change little and the page count rarely does; the risky part (different page counts) can come with the order, on the same core.

## Risks

- Variants with **different page counts**: the missing-page and duplicate logic, the store's single page count. The most delicate part.
- Data format changes (a layout per copy, the snapshot): what CLAUDE.md asks to warn about. Cheaper now, without exams to keep readable, than later.
- The test exam and demo grow, the tests take longer.

## Open questions

- Few variants or one per copy as the default; where the setting lives (`exam.toml`, the generation app's card 4).
- The solutions PDF: one per variant, or one with every variant's values.
- The scores CSV: a variant column?
- Proof-reading: show one variant, all, or a summary of the values drawn.
