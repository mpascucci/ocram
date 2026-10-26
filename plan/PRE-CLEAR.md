# Branch `typst`: notes

Branch created by the user on 2026-10-26 from `main`, to try **Markdown exam sources built with Typst instead of LaTeX**. The plan: `plan/7-markdown-typst.md` (a proposal: discuss its open questions with the user before implementing; it is a big change).

## Rules for this branch

- `CLAUDE.md` and `no_git/` (TO_DO.md...) are shared with `main` (OneDrive symlinks, outside git): **don't edit them on this branch**. Notes, decisions and progress go here. Check the branch by reading `.git/HEAD` (never run git commands: the user does all git by hand).
- CLAUDE.md still describes the LaTeX pipeline of `main`: on this branch, what is decided here and in `plan/7-markdown-typst.md` wins where they differ. When the branch is merged, CLAUDE.md is updated then.
- As on main: log each prompt that modifies the app in `plan/HISTORY.md`; no backward compatibility (no older exams); ask questions one at a time; raise doubts before implementing.

## State at the start of the branch (2026-10-26)

- `main` had just finished part 6, student identifier and class list import (`plan/6-identifier-roster.md`): the identifier line labelled `\idlabel` (`build/latex/omr-identifier.tex`), layout kind `identifier`, `class_list.csv`. The Typst style must reproduce all of it.
- Tests: 75 passed (`~/virtualenvs/omr/bin/python -m pytest`, about 3 min).
- The demo folder (`~/Downloads/omr-demo`) and the first real test folder are in an older format: to regenerate (noted in main's TO_DO).

## What was found (details in plan/7)

- `pip install typst` (0.15.0): compiler in a ~30 MB wheel (Windows, macOS arm64, Linux), 62 MB on disk, vs TeX Live 9.7 GB on this Mac. Compiles in-process in ~0.1 s.
- Positions: `metadata` records with `here().position()` (mm) read back with `typst.query(file, "<omr>", field="value")`: exact. `block(breakable: false)` moves a box that doesn't fit to the next page whole. Solutions PDF: `sys_inputs`.
- The probe was in a throwaway venv in the session scratchpad (gone). `typst` is **not** installed in `~/virtualenvs/omr`: ask the user before adding it (dependency in `pyproject.toml` and `requirements.txt`, pinned to an exact version).

## Decisions so far (with the user, 2026-10-26)

- Drop LaTeX entirely rather than keep two backends (proposal; to confirm when discussing the plan).
- LaTeX users: a one-time import of exams written with the omr macros into the Markdown source, with a report of what wasn't converted; not a second source format. Advanced needs: raw Typst blocks in the Markdown.

## Next

Discuss the open questions of `plan/7-markdown-typst.md` with the user, one at a time; then write the implementation order into the plan and start (suggested: a Typst style reproducing today's sheet first, compared with the LaTeX PDF and layout file).

## Progress

(nothing implemented yet)
