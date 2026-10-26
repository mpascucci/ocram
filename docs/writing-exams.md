# Writing an exam

Exams are LaTeX documents using the `exam` class and the omr style (`build/latex/heading_modern.tex` in each working folder, copied from `omr/latex/heading_modern.tex` when the folder is initialized). The style produces two versions from the same source: the **proof-reading exam PDF**, with answer space, identification boxes, corner markers and page QR codes, and the **solutions PDF**, with the solutions in red.

No positions are hard-coded in the Python tools: when the proof-reading exam PDF is built, LaTeX writes the position of every marker, QR code, box, bubble and answer area to a layout file (`build/<exam>.omr.csv`), and the tools read it from there. Question texts and solutions are read from the `.tex` source.

## Skeleton

A new working folder starts from a template with one question of each kind (`omr init` or Initialize in the generation app). Its structure:

```latex
\documentclass[11pt]{exam}
\providecommand{\showSolutions}{0} % 1 = print the solutions
\input{latex/heading_modern}
\renewcommand{\examshort}{CP1 Midterm}   % running header text
\renewcommand{\coursecode}{CP1}          % course, term and exam codes: capitals and digits only,
\renewcommand{\examterm}{F26}            % the exam identifier in the page QR codes (CP1-F26-M)
\renewcommand{\examcode}{M}

\begin{document}
\examheader{CP1 – Computer Programming 1}{Midterm · Fall 2026}

\section*{Theory questions}
\begin{questions}
\tquestion{Title} \grading{2}{3} Question text...
...
\end{questions}
\end{document}
```

The identification block of the proof-reading exam PDF has character boxes for the first and last name and a line for the student's identifier, a student ID or an email address, whichever the class list holds. The label before that line is `\idlabel` ("Student ID or email" by default). The generation app sets it when you import the class list (in `build/latex/omr-identifier.tex`), so the source needs nothing; a `\renewcommand{\idlabel}{...}` after `\input` overrides it.

## Questions and grading

- `\tquestion{Title}`: a question with a bold title. Sub-questions use the exam class `parts` / `\part`.
- `\grading{max}{weight}`: right after `\tquestion{...}` or `\part`. Prints nothing; records the item's maximum points and its weight. `\grading*` marks a bonus item (its weight is not counted in the total). Every item with answer space needs one: the build warns otherwise and reports the total weight. Weights can add up to any number: the final score is normalized to a percentage, and bonus items can push it above 100%.
- A question with parts has all its answer space and grading inside the parts: no `\grading` after its `\tquestion`, no answer space before or after the parts (the build stops with an error). Introductory text without answer space is fine. If one answer covers several steps, write the steps as a list (`enumerate`), not as parts; put `\leavevmode` after `\grading` when the list starts right after the title.
- `\bonus`: a BONUS tag, e.g. `\part \bonus What is...`.

## Answer space: always through a solution macro

Every answer space goes through a solution macro, so that the proof-reading exam PDF shows blank space and the solutions PDF shows the answer in red. Answer space drawn any other way is not in the layout file, so it is neither read nor cropped.

| Macro | Proof-reading exam PDF | Solutions PDF |
|---|---|---|
| `\inlineSolution{ans}` | right-aligned 7 cm blank | the answer in place of the blank |
| `\multilineSolution[spacing]{nlines}{ans}` | `nlines` ruled answer lines | the answer paragraph |
| `\begin{codesolution}[lines] ... \end{codesolution}` | `lines` ruled answer lines (default 8) | a code block with a red left rule |
| `\shortSolution{ans}` | nothing | a short note after the item (after multiple choice) |

`\shortSolution` gives the student no space, so it is only for notes after multiple choice.

Other answer space: `\answerlines[spacing]{n}`, `\blank[width]`, `\oneLineQuestion{text}` (raw space, no solution), and `\answerpage`, a full page of answer lines for the current question or part (proof-reading exam PDF only).

## Multiple choice

- `oneparcheckboxes` (on one line) or `checkboxes`, with `\choice` and `\CorrectChoice`: one answer, round bubbles; the correct one is filled in the solutions PDF.
- `multicheckboxes`: "mark all that apply", square boxes in two columns.

Bubbles are read automatically, with error marks placed on the annotated PDF. A student who changes their mind crosses the old bubble out with a large X (the header explains it).

## Code and tables

- `\code{...}`: inline highlighted Python. The argument is verbatim (write `_` and `#` as they are). It cannot be used inside another command's argument (e.g. inside `\inlineSolution{}` or `\textbf{}`): use `\texttt{}` there, escaping as needed (`\_`, `\{`).
- `lstlisting`: Python code blocks shown to students, e.g. `[numbers=left, numberstyle=\color{accent}\sffamily\footnotesize, keepspaces]`.
- `codesolution` and `lstlisting` contents are verbatim: keep `\begin` and `\end` on their own lines and the code at column 0 (indentation is printed as it is).
- `datatable{colspec}`: a booktabs table with zebra rows; put `\midrule` after the header row.
- New Python builtins to highlight: extend `morekeywords=[2]{...}` in the style.

## Building

In the working folder, `make` builds both PDFs (`make exam`, `make solutions`, `make clean`), or use Build in the generation app. Both run latexmk with pdflatex (MiKTeX or TeX Live):

```sh
latexmk -pdf -auxdir=build -outdir=. <name>.tex                                                              # proof-reading exam PDF + build/<name>.omr.csv
latexmk -pdf -auxdir=build -outdir=. -jobname=<name>_solutions -usepretex='\def\showSolutions{1}' <name>.tex  # solutions PDF
```

**Check both PDFs after editing**: the two versions paginate differently. Answer spaces are unbreakable boxes: one that doesn't fit jumps to the next page and leaves its question behind. Add page breaks guarded by version: `\if\showSolutions0\newpage\fi` (proof-reading exam PDF only) or `\if\showSolutions1\newpage\fi` (key only). `\showSolutions` must be a single character, `0` or `1`.

## Editing after printing

Print from the generation app (Make exam copies PDF): it writes a snapshot of the exam as printed, and grading uses it. Editing or rebuilding the exam afterwards doesn't affect grading; once scans have been read, new copies are refused, since they wouldn't match.

## Changing the style

Edit the working folder's copy (`build/latex/heading_modern.tex`) for one exam, or the package's (`omr/latex/heading_modern.tex`) for new exams. Marker or QR code size and position, box sizes and paper size need no code change: the layout file follows. Exception: the **bubble size** (4 mm), since bubble reading measures ink within 1.3 mm of the centre and in a ring 2.4–3.4 mm around it (`omr/bubbles.py`).

Print settings (font, gray levels, outline thickness) come from the printer calibration, written to `build/latex/omr-print.tex` by Build: don't hard-code them in the style.
