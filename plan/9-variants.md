# Part 9: variants per copy (question order and values)

**Status: plan (2026-10-28, revised 2026-10-29), not implemented; postponed to after the first release, only if needed (2026-11-05).** An impact estimate discussed with the user. Decided 2026-10-28: too costly for now. Revised 2026-10-29: the user wants it before the first release, as a **reduced version** (below: few variants, values and a question bank first, the same page count in every variant); detecting answer areas on the scan was considered and set aside. The full plan below stays as the reference for what comes later (question order, one variant per copy).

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

## Proof of concept (decided 2026-10-29): variants with one layout

The first thing to build, before the first release (the user's choice; after the tablet, `plan/10-tablet.md`). The cheapest randomization: **2–4 variants whose layouts are identical**, every answer area and bubble at the same place; only the texts and solutions differ.

What it avoids: Read, crops, flags, the store and the annotated PDFs keep the one layout file: the core steps 1, 5 and most of 6 (stable identities, `layout_for(copy)`, page counts) aren't needed.

What fits:
- **Values** drawn per variant: `pick(3, 5, 7)`, `between(10, 20)` in `omr.typ`, from a seeded generator of the style (`sys.inputs` `variant`); the solutions computed in the source. Answer spaces of fixed size, so the values don't move them.
- **Multiple-choice options shuffled** per variant (`#choices`, `#checkboxes`): the bubbles stay where they are, only which one is correct changes.

What doesn't (waits for the full core): the question bank, question order, anything that moves an answer area or changes the page count.

Steps:
1. **Typst** (small–medium): `sys.inputs.variant`, a seeded generator, `pick`, `between`, the shuffled options (correct per variant in the `<omr>` records).
2. **Build** (medium): N variants (a setting in `exam.toml`, `variants = 2`; generation app card 4), each its proof-reading and solutions PDF and items file, one layout file; **the check**: the layouts of all variants identical in positions (a small tolerance, e.g. 0.1 mm), otherwise a `BuildError` naming the question or area that moved and the variants; the correct bubbles per variant in the layout file (a column per variant, or one file of answers per variant).
3. **Exam copies PDF** (small): each copy from its variant's PDF (in turn A, B, A, B…), the variant in `copies.csv`.
4. **Snapshot** (small): every variant's PDFs and items file in the zip, `exam.json` with the variants.
5. **Read and Grading** (small–medium): multiple choice checked against the copy's correct bubbles; Grading shows the copy's text and solution (items per variant); comment suggestions given the copy's solution; the variant shown in the answer header; the copies of an item sortable by variant.
6. **Tests and demo** (small–medium): `tests/synth.py` with 2 variants; tests of the check (a value that moves an area stops the build), print, Read with shuffled options, Grading's solution per copy.

Size: about 1.5–2 sessions. Later, the reduced version below grows from it (the question bank, per-copy layouts).

Open: the proof-reading of N variants (every PDF, or the first plus a list of the values drawn); a variant column in the scores CSV.

## Revised 2026-10-29: the reduced version

### Detecting answer areas on the scan: set aside
The user's idea: markers or codes next to each answer area, found on the aligned scan, instead of positions known in advance (with the question's own position as the offset when its text is the same on every copy). Set aside because:
- each variant's build already records every position exactly (answer areas, bubbles, the correct choices), as the single build does today: detection would solve a problem the build has solved, and add errors (writing over a code, scan noise, a missed area is a missed answer);
- an area found still has to be tied to its question and, for multiple choice, to that variant's correct bubbles: a code per area, and the solutions per variant from the build anyway;
- it saves none of the costly parts: stable question identities, items and solutions per variant, the snapshot, Grading, different page counts; the modules still take positions per copy, built or detected.
The intuition holds: a question with the same text has the same layout relative to its top; the build records it.

### Limits that make it cheaper
1. **Few variants (A–D)**, not one per copy: 4 builds, 4 proof-reading PDFs; the corrector compares answers within a variant. One per copy later, on the same core.
2. **Values and the question bank first, question order later**: the questions keep their place in the exam.
3. **The same page count in every variant**: the build checks it and stops (the variant, the page that overflows) otherwise; the teacher shortens a question or adds a page break. This removes the most delicate part (Risks: page counts in Read, flags, the store).

### Question bank: equivalent questions
The source holds more questions than are printed: a **slot** of equivalent questions (e.g. two algebra questions with different expressions), one of which each variant prints.

Syntax (proposed):
```typst
#alternatives(
  question("Simplify", max: 2, weight: 3)[$ (x^2 - 1)/(x - 1) $ #answer(lines: 2)[$x + 1$]],
  question("Simplify", max: 2, weight: 3)[$ (x^2 - 4)/(x + 2) $ #answer(lines: 2)[$x - 2$]],
)
```
- `#alternatives(...)` is one slot: one item for grading (its number, its place in the exam); each variant prints one of them (by the variant's seed, or alternative *i* in variant *i* when there are as many as variants: a setting, to decide).
- **Equivalence, checked by the build**: the same max and weight, the same parts (count, each part's max and weight); otherwise a `BuildError` at the `#alternatives`. The answer space may differ (lines, kind): positions come from each variant's build.
- The stable identity of the slot is its place in the source (as for any question); the alternative printed is recorded per variant (layout, items file) and per copy (`copies.csv` through the variant).
- **Grading**: the slot is one item; each copy shows its alternative's text and solution; the copies of the item sorted by alternative, so answers to the same question come together. The comment library per alternative.
- **Results**: the mean score per alternative (a line in the Results tab, maybe in the export): to see whether two alternatives were equally hard.
- The solutions PDF per variant shows the alternative printed; the proof-reading of the bank: every alternative once (a "bank" PDF with all the alternatives of each slot, built with `sys.inputs` `bank: true`), so none goes unchecked.
- Values (`pick`, `between`) inside an alternative work as anywhere else.
- Not now: "pick 3 of these 5 different questions" (not equivalent: different items for grading).

### Steps of the reduced version
Core steps 1–4 and 6–7 below, with step 5 simpler (the page count is the same everywhere: only positions per copy); step 8 (values); and:

10. **Question bank** (medium): `#alternatives` in `omr.typ` (the choice by seed, the records of the slot and of the alternative printed), the equivalence check in `build.py`, the bank PDF, Grading sorted by alternative, the mean per alternative in Results; tests (an exam with a slot of two alternatives, two variants).

Size: about 4 sessions for the core with values, about 1 more for the bank: **about 5**. Question order later, +1–2 (more if it breaks the same page count).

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

- Question bank: the alternative of each variant by seed, or in turn (alternative *i* in variant *i*); a slot with fewer alternatives than variants (they repeat).
- Question bank: is the bank PDF enough for proof-reading, or the solutions of every alternative in it too.

- Few variants or one per copy as the default; where the setting lives (`exam.toml`, the generation app's card 4).
- The solutions PDF: one per variant, or one with every variant's values.
- The scores CSV: a variant column?
- Proof-reading: show one variant, all, or a summary of the values drawn.
