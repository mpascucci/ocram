# GUI redesign

Status: draft plan (2026-10-27), to discuss with the user before any code. From `no_git/TO_DO.md` ("Better GUI design: improve design (with cards?)").

Scope: the look and the layout of the two NiceGUI apps (`omr/gui/`), not what they do, plus (added 2026-10-27, the user's request) **one app with a home screen** in place of the two. No other new features, no change to the store, the snapshot or the steps; every button and label keeps its job.

## Where we are

Both apps are NiceGUI 3 pages built straight from Quasar/Tailwind classes, page by page, with no shared look:

- **Header**: a coloured bar (correction blue `bg-blue-8`, generation `ORANGE` via `ui.colors`), the exam name, then the tabs as plain white links, the active one underlined (`app.header`). On the right, the model indicator (spinner, text, bar, Cancel/Hide).
- **Pages**: a column of full-width `ui.card`s, each with a numbered `text-lg font-bold` title and a grey `text-sm` explanation (generation: 1. Working folder … 4. PDFs, Files; Scan and read: 1. Scan … 5. Class list …). Other pages (Overview, Identification, Flags, Grading, Results, Settings) mix cards, bare rows, a hand-made CSS grid (Overview's item table) and expansions.
- **Repeated by hand**: the folder chooser row (input `w-[40rem]` + Browse + Use) in both apps; status lines (icon + coloured label); card titles; explanation texts; dialogs (`ui.dialog` + `ui.card` with ad-hoc widths); fixed widths in `rem`/`w-NN` everywhere.
- **What's weak**: long pages of equal cards where nothing stands out (the next action looks like everything else); explanations as long as the controls; no visible progress through the workflow (the steps are numbered but not marked done/next); tabs give no hint of what needs work (open flags, unconfirmed sheets); fixed widths overflow or leave holes at other window sizes; no dark mode; the two apps only share colours by accident.

Tests (`tests/test_gui.py`, 100+ checks) find elements by kind and by text (`should_see("…")`, `find(kind=ui.button, content="Add and save")`): the redesign keeps the texts of buttons and labels, or updates the tests in the same step.

## Goals

1. **One look for both apps**, defined once: colours, card style, titles, status lines, choosers, dialogs. Each app keeps its colour (generation orange, correction blue) so they can't be confused.
2. **Show the next action**: in a workflow page, the step to do now stands out, steps done are compact (one line with a green tick and a summary, expandable), steps not yet possible are greyed with the reason.
3. **Tabs that tell what needs work**: counts on the tabs (Identification: sheets to confirm; Flags: flags to resolve; Grading: answers left).
4. **Less text on screen**: one short line per card; the longer explanation behind an info icon (tooltip) or in the docs.
5. **Fluid widths**: a centred content column with a max width; inputs grow to fill their row instead of fixed `w-[40rem]`.
6. **One app** (added 2026-10-27): a single NiceGUI app with a home screen, from which the user goes to exam generation or exam correction (section 0 below).
7. Keep it simple: Tailwind/Quasar classes and NiceGUI elements only, no new dependency, no build step, offline (no web fonts or CDN: NiceGUI serves its assets locally).

## Proposal

### 0. One app with a home screen (added 2026-10-27)

The user's request: the two apps become one, with a unified home screen from which the user goes to generation or correction.

Now: two servers, two commands (`omr generate-gui`, port 8081, title "Exam generation"; `omr correct-gui`, port 8080, "Exam grading"), each with its own `/` page; `generate.py` must not import `app.py` because the correction pages would register in the generation app too. The print calibration lives in the correction app's Settings although the generation app's Build and Make exam copies PDF use it.

Proposed:
- **One server, one command**: `omr gui` (`python -m omr gui`, port 8080, title "omr"), opening the home screen. `generate-gui` and `correct-gui` stay as shortcuts that start the same server and open `/generate` or `/correct/scan` (or are removed: open question 8).
- **Routes**: `/` the home screen; `/generate` the generation page; the correction pages under `/correct` (`/correct` Overview, `/correct/scan`, `/correct/ident`, `/correct/flags`, `/correct/grade`, `/correct/results`); `/settings` shared (models, display, calibration: used by both sides). The rule "generation must not import `app.py`" goes: one module (`gui/main.py`) imports both and registers every page; the per-app `ui.run` calls become one.
- **Home screen**: two large cards, **Generate an exam** (orange: new exam or open a working folder, build, class list, exam copies PDF) and **Correct an exam** (blue: scan, read, identify, grade, export), each with one line of what it does and a button; below, the **recent working folders** (new: `gui.toml` keeps only the last one, `exam_dir`; it would keep a short list), each with its state (no PDFs yet / built / copies made / scans read / exported) and a button to the side where its next step is; a small status line for the local model (Ollama reachable, models present) and the print calibration (saved or not), with links to Settings.
- **Header**: the same everywhere: the app name (link to home), the section (Generation / Correction) in its colour, the exam open; the correction tabs only in correction. Each section keeps its colour (orange, blue) so they can't be confused.
- **Working folder**: one "current exam" for the session, chosen on the home screen or in either section, and kept when switching (generate, then correct the same exam without choosing it again). Today each app has its own (`generate.STATE`, `app.setup(work)`): they become one state in `gui/common.py`.
- **Tests**: `tests/gui_main.py` and `tests/gui_generate_main.py` become one entry point; paths in `test_gui.py` change (`/ident` → `/correct/ident`...).
- **Docs**: `README.md`, `docs/workflow.md`, `COMMANDS.md`, `CLAUDE.md`, `pyproject.toml` (`[project.scripts]`: reinstall after), `omr/run.py`.

### 1. A shared theme module: `omr/gui/theme.py`

Small functions used by every page instead of repeating classes:

- `apply(app: "generate" | "correct")`: `ui.colors(...)` (primary, secondary, positive, negative, warning, plus a neutral surface), a page background (light grey, so white cards stand out), the base font size, one `ui.add_css` with the few global rules (the compact table rules of Overview move here).
- `page()`: context manager, the centred content column (`max-w-6xl mx-auto w-full p-4 gap-4`); the Grading page asks for full width.
- `card(title, icon=None, status=None, hint=None)`: context manager; a card with a header row (icon, title, status chip on the right, an info icon with `hint` as tooltip) and a body.
- `step(n, title, state, summary="", hint=None)`: a workflow card; `state` is `done` (collapsed to one line: tick, title, summary, an Edit/Show toggle), `current` (open, primary border, the main button filled), `todo` (open), `blocked` (greyed, the reason in place of the body).
- `status(kind, text)`: the icon + text line (`ok`, `warning`, `error`, `info`), replacing the hand-written rows.
- `stat(title, value, link=None, tone=None)`: the Overview tiles.
- `dialog(title, width="md")`: dialog + card with a title row and a footer row for the buttons (Cancel flat on the left of the main action), widths `sm`/`md`/`lg`/`xl` instead of `w-[36rem]`, `w-[40rem]`, `max-w-5xl`…
- `folder_chooser(label, value, on_use)`: the input + Browse + Use row (the input grows), shared by both apps (moves from the two copies; `gui/common.py` keeps `pick_path`).

`gui/common.py` keeps the logic (choosers, checks, background steps, the build); `theme.py` only the look. The generation app imports `theme`, never `app.py` (as now).

### 2. Header and navigation

- Correction app: the tabs become a `ui.tabs`-like row of buttons in the header (or Quasar `q-route-tab` look), the active one with a light underline bar, each with an icon and a **badge**: Identification (sheets not confirmed), Flags (flags to resolve, red; warnings not counted), Grading (answers left). Badges refresh with the existing timers (no new polling).
- Left: the app name and the exam name (smaller, second line), so one knows which exam is open.
- Right: the model indicator, unchanged in function, shown as a compact chip (spinner + text), the bar under it; Cancel/Hide as now.
- Generation app: same header; instead of tabs, the workflow line "working folder → exam source → class list → PDFs" becomes a small stepper with the current step highlighted.

### 3. Pages

- **Generation (one page)**: the four steps as `step` cards (state from what the folder holds: folder chosen, source exists, class list or explicitly none, PDFs built and up to date, copies made). Files: a side card on wide screens (right column, `lg:` grid), below otherwise; each file a row with icon, name, Open.
- **Scan and read**: the same `step` cards (Scan advice: collapsed by default once a folder has scans; Working folder; This exam as a key/value card; Scans; Class list; Read). The Read result (pages, sheets, flags) as stat tiles under the Read button, with links to Identification and Flags.
- **Overview**: the stat tiles in one row (`stat`), coloured when there's work (open flags red, sheets to confirm orange, all graded green). The model buttons (Transcribe all, Comment all) in a "Local model" card. The items table: a `ui.table`/`ui.aggrid` is tempting but the hand-made grid works and edits in place: keep it, restyle (row height, section and question rows, a progress bar in Graded instead of "3 / 12").
- **Identification**: one card per sheet as now, in a responsive grid (two columns on wide screens), the crop on the left, the choice on the right; confirmed sheets compact (one line, Undo); a filter (all / to confirm / confirmed).
- **Flags**: two cards, "To resolve" and "Warnings", each a list of rows (icon, page, text, actions on the right). Empty: one green status line.
- **Grading**: full width. A sticky toolbar under the header: item selector with previous/next, tool toggle (X, ~, comment), "only to grade" switch, names toggle, the H hint as an icon button. The question and solution in a collapsible card. Answers as cards (one per student) with the score chip in their header.
- **Results**: one card with the export button (filled), the folder link, and the summary of the last export; the sheets table below in a card.
- **Settings**: one card per use (transcription, comments, identification), then display and calibration; the "saved in" path as a status line at the bottom.

### 4. Dark mode

NiceGUI has `ui.dark_mode()`. Optional: a switch in Settings (display), saved in `gui.toml`. The answer crops stay white (they are scans); only the chrome changes. Proposed: **not now** (small gain, every colour class to check twice).

## Steps

Each step leaves both apps working and the tests passing (`python -m pytest tests/test_gui.py`), and is checked by the user in a real browser (the simulated user can't see layout).

0. One app (section 0): `gui/main.py`, routes, the shared current exam, the home screen (plain at first, styled in step 1), one command; tests on the new paths. First, since the header and navigation of the other steps depend on it.
1. `theme.py` with `apply`, `page`, `card`, `status`, `dialog`; used by the generation app first (the smaller app, 373 lines): before/after screenshots by the user.
2. `step` and the workflow states, in the generation app; then Scan and read.
3. Header with icons and badges, the model chip (correction app).
4. Overview, Flags, Results, Settings with the shared pieces.
5. Identification grid, Grading toolbar and answer cards (the largest page, last).
6. Docs: screenshots in `docs/images/` (the user's) once the look is settled; `plan/4-gui.md` gets an "As built" note pointing here.

## Open questions (for the user)

1. **How far**: a restyle with the shared theme (steps 1, 3, 4: cleaner, same layout), or also the workflow cards with done/current/blocked states (step 2), which changes how the pages behave (collapsed steps)?
2. **Cards**: one card per step, as now but styled, or fewer, larger cards (e.g. generation: "Exam" = folder + source, "Students" = class list, "PDFs")?
3. **Tabs badges**: wanted on Identification, Flags, Grading? Anything else (Results: "not exported since last change")?
4. **Explanation texts**: move them behind info icons, or keep them visible but shorter?
5. **Width**: centred column (max ~1150 px) for all pages except Grading, or full width everywhere?
6. **Dark mode**: skip (proposed), or include?
7. **A look to aim at**: any app or site whose style you like (e.g. Material, a dashboard style, very plain)?
8. **Commands**: one `omr gui`, with `generate-gui` and `correct-gui` kept as shortcuts to their section, or removed?
9. **Home screen content**: the two cards only, or also the recent working folders with their state, and the model and calibration status?
10. **Current exam**: one working folder shared by both sections (proposed), or each section chooses its own as now?
11. **Settings**: one shared page (proposed: the calibration serves generation too), or a Settings in each section?
