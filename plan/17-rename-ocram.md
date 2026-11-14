# 17. Rename: `omr` → OCRAM

**Status: planned 2026-11-14, every decision of section 2 confirmed by the user that day (9-11 and the step 1 corrections added the same day, on the branch `rename-ocram`). Steps 0-5 done on the branch `rename-ocram` (2026-11-14), merged into `main` the same day; section 5 done (the notes); the checks of section 6 done by the user. Section 8 done on the branch `remove-fallbacks` (2026-11-14, tag `last-reads-old-folders` on `a26730a`): the six fallbacks and the older shims, all at once (the user's choice).**

The app takes its final name before the first release: **OCRAM, "Offline Correction, Reading And Marking"**. Until now the package, the commands and the app were called `omr`. No exam is graded between now and the December 2026 finals, so the app may change now. The rename comes before the other release work (README, docs, screenshots), so that those are written once, with the final name.

## 1. What "omr" is today (survey of 2026-11-14, tracked files)

117 of 176 tracked files contain "omr": 605 lines in `omr/`, 514 in `tests/`, 161 in `plan/`, the rest in `README.md`, `docs/`, `pyproject.toml`, `dev_gui.py`, `dev_inspector.py`, `requirements.txt`. Redo the counts at the start of the session (`git grep -ic omr`); they are a baseline, not a specification.

The string has six different meanings. **Each occurrence belongs to exactly one, and the class decides what happens to it**:

| Class | What | Examples | Size | Decision |
|---|---|---|---|---|
| A | The Python package and its imports | the folder `omr/`, `from omr...` (384 lines), `import omr` (23), `"omr"` in `sys.modules` checks, `include = ["omr*"]`, the package-data key | large, mechanical | **renamed** |
| B | The commands | `omr`, `omr-init`, `omr-build`, `omr-gui`, `omr-generate-gui`, `omr-correct-gui` (`[project.scripts]`, `omr/run.py`, `tests/test_cli.py`), `python -m omr` (22 lines) | small | **renamed** |
| C | The product's name in text | GUI title and home label (`gui/main.py`), messages ("differs from omr's", "made by an older omr"), docstrings and comments ("omr works offline"), `README.md`, `docs/`, `omr/docs/writing-exams.md`, `omr/templates/README.md`, the `pyproject.toml` description | medium, needs reading | **renamed** |
| D | Names written into exam working folders, snapshots and exam sources | `build/omr.typ` (and `#import "build/omr.typ": *` in every exam source), `<name>.omr.csv`, the Typst labels `<omr>`, `<omr-visual>`, `<omr-sub>`, `<omr-code>`..., the metadata keys `omr-text`, `omr-solution`, `omr-kind`..., the counters and states `omr-question`, `omr-part`... | 46 + 74 + 38 lines and the style | **kept** |
| E | Internal front-end names | about 80 CSS classes `omr-*` (`omr-cell`, `omr-sheet`, `omr-compact`...), the JS events `omr_save`, `omr_stamp`, `omr_swipe`, `omr_background`, `omr_fullscreen`, ids in the exported HTML pages (`omr-payload`, `omr-password`) | about 400 lines | **kept** |
| F | Names on the user's machine | the settings folder `~/.config/omr/` (`%APPDATA%\omr\`) with `gui.toml` and `print.toml` (the printer calibration), the variable `OMR_CONFIG`, the test variables `OMR_GUI_TEST_*`, the tablet cookie `omr_tablet`, the demo folder `omr-demo`, the venv `~/virtualenvs/omr`, `omr.egg-info/` | small | **mixed** (decisions 5 and 6) |

## 2. Decisions (all confirmed by the user, 2026-11-14)

1. **Spelling.** `ocram` for the package, the commands and anything typed; **OCRAM** in prose and in the GUI. Never "Ocram".
2. **Classes A, B, C: renamed.** `omr/` → `ocram/`; commands `ocram`, `ocram-init`, `ocram-build`, `ocram-gui`, `ocram-generate-gui`, `ocram-correct-gui`; `python -m ocram`; `name = "ocram"` in `pyproject.toml`. No alias of the old commands.
3. **Class D: kept as it is.** These are internal build files, and the shorter name is better (the user); "omr" reads there as the generic term, optical mark recognition: `build/omr.typ` is the OMR style, `.omr.csv` the OMR layout. The package's own copy stays `ocram/typst/omr.typ`. Existing exam sources and working folders need no change for the rename.
4. **Class E: kept as it is.** An internal prefix nobody sees; renaming 400 lines of CSS and JS strings buys nothing and can break styling silently (no test sees a missing class).
5. **Class F, the settings folder: renamed, no fallback, a fresh start.** New: `~/.config/ocram/` (`%APPDATA%\ocram\`). The old `omr` folder is not read, not copied, not deleted: the app starts with default settings and no printer calibration, and the user calibrates again. `OMR_CONFIG` → `OCRAM_CONFIG`; `OMR_GUI_TEST_*` → `OCRAM_GUI_TEST_*`.
6. **Class F, the rest.** Cookie `omr_tablet` → `ocram_tablet` (sessions are in memory: nothing to migrate). Demo folder default `omr-demo` → `ocram-demo` (the user deletes the old demos). The venv (`~/virtualenvs/omr`, `%USERPROFILE%\venvs\omr`) and the project folder (`~/Dev/optical-exams`) **stay**.
7. **The other files of `plan/` are not touched**: they are history, written when the app was called `omr`. This file is the record of the name change. `plan/HISTORY.md` gets its usual line.
8. **The `TEMPORARY` fallbacks are removed before the first release** (the user: no real exam is left to grade with the current version, so nothing needs backward compatibility). It is a **separate task, after the rename** (section 8): not mixed into the rename's commits.
9. **Download names shown to the user are class C, renamed** (2026-11-14): `omr-calibration.pdf` → `ocram-calibration.pdf` (`gui/calibration.py`), `omr-syntax.md` / `omr-syntax-basic.md` → `ocram-syntax.md` / `ocram-syntax-basic.md` and the heading "The omr exam syntax" (`convert.py`, strings only, no files; `tests/test_convert.py` follows). The calibration sheet's exam id `omr-calibration` (its QR code `omr-calibration/1`, `calibration.typ`, its `.omr.csv`, `tests/test_calibration.py`) is printed and read back from paper: **kept**, like class D.
10. **The HTML export's format tag `omr-html-1`** (`export/protect.py`, `export/shell.js`): **kept**, an internal format name; pages already exported stay readable.
11. **Temporary folder prefixes** `omr-index-`, `omr-import-`, `omr-cal-`, `omr-print-` (only given to `mkdtemp`, nothing looks for them): **renamed** `ocram-…`, in step 4.
12. **The style `ocram/typst/omr.typ` is not changed by the rename, not even its comments** (2026-11-14): the app compares a folder's `build/omr.typ` with it byte for byte (`gui/generate.py`, `old_style`), so any edit would make every existing working folder warn "style differs". Its comments naming `omr/...` paths are fixed with the first real change of the style.

## 3. Rules for the session

- The project's rules apply (`CLAUDE.md`): on the branch `rename-ocram` only, Claude may `git mv`, stage and commit (never push), reading the staged diff before each commit; never start the app; edit with the Edit tool, never a script in a heredoc; ask before running the whole test suite at the start, and say why (here: the baseline the rename is checked against).
- **A branch**: ask the user to create `rename-ocram` before the first change. Off `main`, `CLAUDE.md` and `no_git/` are not edited, except `no_git/BRANCH_RENAME_OCRAM.md` (the branch's notes). The notes that name `omr` (section 5) are updated after the merge.
- **Moving the folder**: Claude runs `git mv omr ocram`. Do not copy and delete file by file.
- **Mechanical replacement is allowed for class A only**, with a pattern anchored on Python syntax (`from omr.`, `from omr import`, `import omr`), and the diff read afterwards. Classes B, C and F are edited occurrence by occurrence. Classes D and E are not touched: if a replacement changes one of them, undo it.
- **No change of behaviour**: no refactoring, no rewording beyond the name, no reformatting. A commit that mixes the rename with anything else can't be reviewed.
- When unsure which class an occurrence belongs to, stop and ask (one question at a time).

## 4. Steps (one commit each; the suite green before the next)

0. **Baseline.** Record the test result on `main` (number passed) and the counts of section 1.
1. **The package (class A).** Move `omr/` → `ocram/`. Update the imports in `ocram/`, `tests/`, `dev_gui.py`, `dev_inspector.py` (its `HERE / "omr"`), the `sys.modules` checks in `tests/test_gui.py` and `tests/test_pick_path.py`, and `pyproject.toml` (`name`, `include`, the package-data key, the script targets `ocram.__main__:main`, `ocram.run:...`), and the `omr/...` paths and `omr.<module>` names in comments, docstrings and docs (only that token; the product name in the same sentence waits for step 4; not in the style, decision 12). Check every place the package is named in a string (grep `["']omr[."']`, the anchored pattern misses them): `tests/test_offline.py` (`walk_packages(..., 'omr.')`), the `sys.modules["omr...."]` lookups in `tests/test_gui.py`, `module == "omr.run"` in `tests/test_cli.py`, `monkeypatch`/`patch` targets, `import_module`, logger names, package-data lookups (`PACKAGE_DIR`, `importlib.resources`), subprocess calls with `-m omr`. `.gitignore`: `!omr/export/` → `!ocram/export/` (it keeps the package's export code tracked despite the `export/` rule; left as it is, new files there are silently ignored). Then Claude uninstalls the old distribution first (`~/virtualenvs/omr/bin/python -m pip uninstall -y omr`: the name changes, so `pip install -e .` would not remove it), reinstalls (`~/virtualenvs/omr/bin/python -m pip install -e .`), deletes the stale `omr.egg-info/` and lists the venv's `bin/`. The commands are still called `omr*` until step 2: the launchers made now point to `ocram.*` and must stay. Suite.
2. **The commands (class B).** `[project.scripts]`, `ocram/run.py`, `ocram/__main__.py` (the program name in the help and the error messages), `tests/test_cli.py`, every `python -m omr` and `omr <command>` in messages and docs. Reinstall again (same distribution: pip replaces the `omr*` launchers by the `ocram*` ones); list `bin/` to check that no `omr*` launcher is left. Suite.
3. **The user's machine (class F).** The settings folder (no fallback: the two `path()` functions, `gui/settings.py` and `printconfig.py`, and their docstrings), the variables, the cookie, the demo folder default. Suite.
4. **The name in text (class C).** GUI title and labels, messages, docstrings, comments, `README.md`, `docs/workflow.md`, `ocram/docs/writing-exams.md`, `ocram/templates/README.md`, the description in `pyproject.toml`, `requirements.txt` comments, the download names and temporary folder prefixes (decisions 9 and 11). Where the text means a class D name (`build/omr.typ`, `.omr.csv`), it stays. Suite (some tests assert on messages).
5. **Final check** (section 6), then `plan/HISTORY.md`: one line, and this file's status.

## 5. After the merge (on `main`; the notes, not the app)

- `CLAUDE.md`: the package name, the commands, the paths `omr/...`, the reinstall command, the demo folder. The venv paths stay.
- `no_git/`: `COMMANDS.md` (the user's cheatsheet), `ARCHITECTURE.md`, `TO_DO.md`, `GUI-USER-CHECKS.md`, `PRE-CLEAR-FIRST-PROMPT.md`; `.computer_info.md` (the dev command). Older dated notes are history: leave them.

## 6. How to know it is finished

- The whole suite passes with the same number of tests as the baseline.
- `git grep -nwi omr` (whole word) leaves only: class D names, the venv paths, `plan/`, the comments of `ocram/typst/omr.typ` (decision 12), and prose where "OMR" means optical mark recognition. Read the whole remaining list; it is the review.
- `git grep -n "omr-"` leaves only class D and class E names, the calibration sheet's id `omr-calibration` (decision 9) and the format tag `omr-html-1` (decision 10, still the same in `protect.py` and `shell.js`), and no command.
- No stray joined lines from the edits: `grep -nE "\S {6,}\S"` on the files with chained NiceGUI calls that were touched.
- `ocram --help` and `python -m ocram --help` answer; `omr` no longer exists in the venv.
- A demo folder made by `python tests/synth.py --out <new folder>` builds.
- **The user's checks in the app** (added to `no_git/GUI-USER-CHECKS.md` after the merge): the title and home screen say OCRAM; the app starts with default settings and asks for a calibration (expected: a fresh start), and the settings land in `~/.config/ocram/`; a working folder made before the rename still opens (class D was kept: it should, until the fallbacks go); a new exam builds and its copies are read.

## 7. Risks

- **A class D or E name renamed by a too-wide replacement**: an old folder stops opening, or a style disappears, and no test fails. This is the main risk; it is why the replacement is anchored and those classes are frozen.
- **The stale editable install**: old launchers and `omr.egg-info` make the old name appear to work.
- **The Windows work PC**: its venv needs the same reinstall, and it too starts with fresh settings (`%APPDATA%\ocram\`). Not testable from the Mac: a check for the user.
- **The calibration is lost on purpose** (decision 5): calibrate the printer and scanner again before building the next real exam, since the print settings are part of the build.

## 8. Then, separately: removing the `TEMPORARY` fallbacks

Decided with the rename (decision 8), done after it, in its own commits. The six fallbacks are listed in `no_git/TEMPORARY-FALLBACKS.md` and marked `TEMPORARY` in the code (`store/__init__.py`, `store/schema.py`, `examfolder.py`, `snapshot.py`, `export/htmlexport.py`, `export/bundle.py`; two tests in `tests/test_snapshot.py`).

- **Consequence**: working folders and snapshots made before 2026-11-13 may no longer open in the new version (an older `exam.toml` place, absolute layout paths, stores without the `marks` columns, old export fingerprints, an exam key kept only in the store). To open one again (a grade contested later), run the last version that reads them: the user tags that commit before the removal.
- One fallback at a time, the suite between them; the tests that cover an old form are removed with it. Then `no_git/TEMPORARY-FALLBACKS.md` is emptied and the "Real exams" paragraph of `CLAUDE.md` is rewritten by the user's rule of the day (the finals of December 2026 will be real exams again: new fallbacks start from there).
