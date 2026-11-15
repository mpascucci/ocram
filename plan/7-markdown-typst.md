# Part 7: Markdown exam sources, Typst instead of LaTeX

**Status (2026-11-15): done.** The Typst build was implemented on the branch `typst` and merged on 2026-10-26: LaTeX dropped, the build by the `typst` Python package (`plan/HISTORY.md`, 2026-10-26). Markdown sources: not done (imported exams go through the conversion, `13-conversion.md`). First status: **proposal (2026-10-26), to discuss again before implementing.** A big change: the whole build moves from LaTeX to Typst.

**Decided 2026-10-26 (supersedes the proposal below where they differ):** LaTeX is dropped completely. The source is Typst only for now (`<name>.typ` with the omr macros, built directly). Markdown is postponed: later, a converter Markdown → Typst working on source files only; the Markdown conventions below are a sketch for then. So open questions 1–3 are settled or postponed (math is Typst's syntax; no Markdown parser now). Macros in Typst style (named arguments, grading as options of `#question`/`#part`), not copies of the LaTeX macros; nothing convoluted to imitate LaTeX. No LaTeX import tool (proposal 3 dropped): the test exam, the template and the user's midterms are converted by hand once. The look is native Typst, refined iteratively, not a copy of the LaTeX sheet; the order of work is in `no_git/BRANCH_TYPST.md`.

## Why

Not all faculty know or want to learn LaTeX (`no_git/TO_DO.md`, Markdown sources). A Markdown source converted to LaTeX would still need LaTeX installed (TeX Live 9.7 GB on the Mac; MiKTeX or TinyTeX smaller, but they download packages during the first build, which can fail behind a proxy). Typst does what LaTeX does for omr and installs with pip.

## Findings (2026-10-26, a probe in a throwaway venv)

- `pip install typst` (the `typst` package, 0.15.0): the compiler inside a wheel, ~30 MB, for Windows (win_amd64), macOS (arm64) and Linux; 62 MB on disk. No system install. Default fonts included: Libertinus (the current style's), New Computer Modern Math, DejaVu Sans Mono.
- Compiles in-process from Python, ~0.1 s for a two-page test: no latexmk, no makefile, no auxiliary files.
- **Positions for the layout file:** an element records its page and position (`here().position()`, in mm) in a `metadata` with a label; `typst.query(file, "<omr>", field="value")` returns them as JSON. They matched the boxes drawn in the PDF exactly.
- An unbreakable block (`block(breakable: false)`) that doesn't fit moves to the next page whole, like the answer spaces now.
- Math, code highlighting (Python), tables, bold/italic: built in.
- The solutions PDF from the same source: `sys.inputs` (`typst.compile(..., sys_inputs={"solutions": "1"})`).
- Fonts embedded as CID/TrueType (not Type 1 as pdfTeX does): the printer problems the calibration found may be different.

## Alternatives considered

| Option | Install | Positions | Math, code | Verdict |
|---|---|---|---|---|
| **Typst** | pip only | built in, exact | yes | chosen for the proposal |
| ReportLab / PyMuPDF Story | none new | exact (we draw everything) | no real math; our own layout engine | too much work, plain results |
| HTML + headless Chromium | ~150 MB browser | JavaScript measuring, fragile with page breaks | yes (KaTeX) | heavy, fragile |
| WeasyPrint | Pango/GTK system libraries | internal APIs only | no math | no |
| Markdown → LaTeX | LaTeX still installed | as now | as now | no rewrite, but the install remains |

## Proposal

1. **Source:** `<name>.md` at the root of the working folder, Markdown with a few exam conventions (sketch below). Converted by the package to `build/<name>.typ`, which imports the omr Typst style (package data, copied into `build/` like the LaTeX style now). LaTeX is dropped entirely (no two backends: every change to the style would be done twice).
2. **Raw Typst for advanced needs:** a fenced block ```` ```typst ```` passes its contents through (a figure, a complex table), like raw HTML in Markdown. To decide: also accept a whole source written in Typst with the omr macros (`<name>.typ`), for advanced users.
3. **Import of LaTeX exams (one-time):** existing exams written with the omr macros (`\tquestion`, `\grading`, the choice environments, the solution macros, `codesolution`, `lstlisting`, `datatable`, `\code`, math) are converted to the Markdown source once, with a report of what wasn't converted (custom macros, packages, TikZ: "check by hand"). Not a second source format converted at every build: LaTeX users would expect any LaTeX to work. It converts the test exam (`tests/data/`) and the user's own midterms too.

### Markdown conventions (sketch, the template's questions)

````markdown
---
course: CP1 – Computer Programming 1
exam: Midterm · Fall 2026
codes: CP1 F26 M
---

# Theory questions

## Multiple choice {max=1 weight=2}
Which of the following is not a Python data type? Mark one.

( ) `int`
( ) `float`
(x) `num`
( ) `str`

> Note: num is not a type; int and float are.

## Mark all that apply {max=2 weight=3}
Which of these values are `True` when converted with `bool()`?

[x] `1`
[ ] `0`
[x] `"False"`

## Short answers {max=3 weight=3}
1. `7 // 2` [[3]]
2. `"ab" * 2` [[ "abab" ]]

## Lists
Consider the list `nums = [10, 20, 30]`.

### {max=1 weight=2}
What does `nums[-1]` return?

::: answer lines=1
`30`, the last element.
:::

# Problems

## Function definition {max=4 weight=10}
Define a function `double(x)` that returns twice its argument.

```python answer lines=6
def double(x):
    return 2 * x
```
````

| Markdown | Meaning (today's macro) |
|---|---|
| front matter | `\examheader`, `\coursecode`/`\examterm`/`\examcode`, `\examshort` |
| `#` | section |
| `##` | question (`\tquestion`) |
| `###` | part (`\part`) |
| `{max= weight=}`, `{... bonus}` | `\grading`, `\grading*` |
| `( )` / `(x)` | single-answer choices (`\choice` / `\CorrectChoice`) |
| `[ ]` / `[x]` | mark all that apply (`multicheckboxes`) |
| `[[...]]` | inline blank (`\inlineSolution`) |
| `::: answer lines=N` | ruled lines, the solution in the solutions PDF (`\multilineSolution`) |
| ```` ```python answer lines=N ```` | `codesolution` |
| ```` ```python ```` | code shown to students (`lstlisting`) |
| `> Note:` | `\shortSolution` |
| Markdown table | `datatable` |
| `$...$` | math (Typst math syntax, not LaTeX's: to decide, see open questions) |

## What changes

- **Style:** `omr/latex/heading_modern.tex` (522 lines) rewritten as a Typst module: header, identification boxes and `\idlabel`, bubbles, answer areas and frames, ArUco markers, footer, the student/key versions, the `metadata` records of every position, the grading rows. The page QR code of the proof-reading exam PDF stamped by Python after compiling, as the exam copies PDF already does (Typst has no built-in QR code).
- **Converter:** Markdown → Typst (a Markdown parser, e.g. `markdown-it-py`, pure Python, or our own for the conventions above).
- **Layout file:** written by Python from `typst.query` (same `.omr.csv` columns), not by the style.
- **Build:** `typst.compile` in-process (proof-reading exam PDF, solutions PDF); the generation app's Build, `gui/common.build`, the makefile and the latexmk instructions go.
- **Items:** question texts and solutions read from the Markdown (`items.py` parses the `.tex` today): simpler.
- **Print settings / calibration:** `printconfig` writes Typst settings instead of `omr-print.tex`; the calibration sheet rebuilt in Typst; the font tests (built for pdfTeX's Type 1 embedding) checked again on the real printer.
- **Template, test exam, tests, docs:** the template in Markdown; the test exam converted (with the LaTeX import); `docs/writing-exams.md` rewritten for Markdown; CLAUDE.md.
- **Dependencies:** `typst` pinned to an exact version (Typst is 0.x and may break between versions).

## Risks

- Typst is young (0.x): breaking changes between versions (pinned), fewer users than LaTeX.
- Exams in LaTeX don't build any more: imported once (proposal 3).
- The calibration findings (fonts, outlines) were measured with pdfTeX output: to measure again.
- Typography and look change slightly (same fonts, different engine).

## Open questions (to discuss)

1. Accept a whole Typst source (`<name>.typ`) as an advanced option, or only Markdown with raw Typst blocks?
2. Math in Markdown: Typst syntax (`$sum_(i=1)^n$`) or LaTeX syntax (`$\sum_{i=1}^n$`, converted; needs a math converter, e.g. the `tex2typst` approach)? Faculty who write math know LaTeX's.
3. Markdown parser: `markdown-it-py` (a dependency, robust) or our own (only what the conventions need)?
4. The exact conventions: points syntax, blanks, answer blocks, the note after multiple choice, page breaks (`---`?), answer pages (`\answerpage`).
5. Where the source is edited: any text editor (as now), or a preview in the generation app?
6. Order of work: a Typst style reproducing today's sheet first (checked against the LaTeX PDF and layout file), then the Markdown converter, then the LaTeX import.
