# GUI redesign

Status: step 0 done; open questions decided 2026-10-28 (see Decisions); the steps below are superseded by the order given there. From `no_git/TO_DO.md` ("Better GUI design: improve design (with cards?)").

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

### 0. One app with three sections (added 2026-10-27; decided 2026-10-27)

The user's request: the two apps become one, with a home screen from which the user goes to **generation**, **correction** or **calibration** (calibration a section of its own, the user's request).

Now: two servers, two commands (`omr generate-gui`, port 8081, title "Exam generation"; `omr correct-gui`, port 8080, "Exam grading"), each with its own `/` page; `generate.py` must not import `app.py` because the correction pages would register in the generation app too. The print calibration is a card in the correction app's Settings (`gui/calibration.py`, `app.py:1449`) although the generation app's Build and Make exam copies PDF use it (font, embedding, greys) as much as Read (bubble thresholds).

Decided (the lower-impact variant: only the pages that clash at `/` move):
- **One server**: `omr gui` (`python -m omr gui`, port 8080, title "omr"), opening the home screen. The rule "generation must not import `app.py`" goes: one module (`gui/main.py`) imports the three sections and registers every page; the per-app `ui.run` calls become one `start()`, with the options of today's `correct-gui` (`--work`, `--model`, `--ollama-url`, `--no-browser`, `--allow-synced`).
- **Routes**:
  - `/` the home screen (new);
  - `/generate` the generation page (was `/` of the generation app: its 4 `ui.navigate.to("/")` change);
  - correction: `/overview` the Overview (was `/`: 3 links change); `/scan`, `/ident`, `/flags`, `/grade`, `/results` unchanged (no `/correct/` prefix: it would change every link and ~27 test paths for tidier URLs only);
  - `/calibration` the calibration page: today's `calibration.card()`, unchanged inside (it uses `ollama`, `claim_model`, `model_buttons` and the model settings of `app.py`, available in one app); the model benchmark stays in it;
  - `/settings` shared by the three sections: models (transcription, comments, identification) and display; the calibration card leaves it.
- **One settings dict**: today `generate.STATE["settings"]` and `app.CTX.settings` each load `gui.toml` and save their own copy; in one server they become one (the one of `CTX`), or each side would overwrite the other's changes.
- **Commands**: `omr gui`, plus `generate-gui`, `correct-gui` and a new `calibrate-gui` kept as shortcuts that start the same server and open `/generate`, `/scan` or `/calibration`. `[project.scripts]` changes: reinstall after.
- **Home screen**: two large cards, **Generate an exam** (orange: new exam or open a working folder, build, class list, exam copies PDF) and **Correct an exam** (blue: scan, read, identify, grade, export), each with one line of what it does and a button. **Calibration** below them, smaller (a card or a row: done rarely, once per printer or scanner), with its state ("Calibrated on 27 Oct 2026"); while no calibration is saved it stands out ("Not calibrated yet: do this before the first exam"). Nothing else for now; later perhaps: the recent working folders (`gui.toml` keeps only the last one, `exam_dir`; it would keep a short list), each with its state and a button to its next step; a status line for the local model (Ollama reachable, models present).
- **Header**: the same everywhere: the app name (link to home), the section in its colour (generation orange, correction blue, calibration a third colour, e.g. teal), the exam open (generation, correction); the correction tabs only in correction; calibration has no tabs.
- **Working folder**: one "current exam" for the session, chosen in generation or correction, kept when switching (generate, then correct the same exam without choosing it again). Today each app has its own (`generate.STATE`, `app.setup(work)`): they become one state in `gui/common.py`.
- **Tests**: `tests/gui_main.py` and `tests/gui_generate_main.py` become one entry point; in `test_gui.py` only `user.open("/")` changes (→ `/overview`, or `/generate` for the generation tests), and the 5 calibration checks move from `/settings` to `/calibration`; a test of the home screen.
- **Docs**: `README.md`, `docs/workflow.md`, `COMMANDS.md`, `CLAUDE.md`, `pyproject.toml` (`[project.scripts]`), `omr/run.py`, `omr/__main__.py`, the working folder's `README.md` template (it names `omr generate-gui`).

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

0. **Done 2026-10-27.** One app (section 0): `gui/main.py`, routes, one settings dict, the calibration page, the shared current exam, the home screen (plain at first, styled in step 1), one command; tests on the new paths. First, since the header and navigation of the other steps depend on it.
1. `theme.py` with `apply`, `page`, `card`, `status`, `dialog`; used by the generation app first (the smaller app, 373 lines): before/after screenshots by the user.
2. `step` and the workflow states, in the generation app; then Scan and read.
3. Header with icons and badges, the model chip (correction app).
4. Overview, Flags, Results, Settings with the shared pieces.
5. Identification grid, Grading toolbar and answer cards (the largest page, last).
6. Docs: screenshots in `docs/images/` (the user's) once the look is settled; `plan/4-gui.md` gets an "As built" note pointing here.

## Decisions (2026-10-28, after the Process panels, the greyed tabs and the home screen)

The Process panels (generation and correction, `common.process_rows`) already show each step done / to do / warning / blocked with a link: they replace the workflow cards of the proposal (section 3, `step`).

1. **How far**: the restyle with `theme.py`; **no** collapsible step cards (they would repeat the Process panel). Instead the Process panel marks the **next** step (the first to do or blocked: bold, primary colour, "Next"); cards that can't be used yet stay hidden (as card 4 of generation without a source).
2. **Cards**: generation keeps its four. Scan and read goes from six to four: **Exam** (the folder chooser, then only what the panel doesn't show: title, pages, items, total weight), **Scans** (the folder, the scan advice in a "How to scan" expansion, closed once there are scans), **Class list**, **Read**. Card names aligned with the Process panel's steps.
3. **Tab badges**: Identification (sheets to confirm, orange), Flags (to resolve, red; warnings not counted), Grading (answers left, grey); counted in the header's refresh check.
4. **Explanation texts**: one line per card, the rest behind an info icon (tooltip).
5. **Width**: a centred column (~1100 px) except Grading and Overview (full width); inputs grow to fill their row (no `w-[40rem]`). Changed 2026-10-28 (step 1): **no centred column**: the cards stay full width beside the Process panel (the user's choice); inputs still grow.
6. **Dark mode**: skipped.
7. **The look**: the home screen's cards (a border in the section's colour, icon, bold title) for every card; `theme.apply(section)` sets the primary colour of the section (correction today mixes Quasar's default blue and `bg-blue-8`).

Also decided:
- Working folder: once chosen, one line "Working folder: demo [Change] [Open]" (shared by generation and Scan and read) instead of the input row; generation's header shows the exam/folder name, not the "working folder → … → PDFs" line.
- `theme.dialog(title, size)`: one dialog with a footer row (Cancel, main action), sizes in place of the seven widths used today.
- ~~Results: no Identification column in the sheets table (Results opens only once every student is confirmed).~~ Closed 2026-10-28: already done.
- Overview (done 2026-10-28): ~~tiles coloured when there is work (open flags red, identified orange until complete, graded green when complete), "Answers graded" with the blocking reason as tooltip, a Warnings tile~~ (dropped: the Process panel shows those counts); Transcribe all / Comment all in a "Local model" card; Graded as a thin progress bar instead of the shading and "3 / 12" alone.
- After Read: the next step (Flags, else Identification, else Grading) instead of "Then: Overview".
- Identification (done 2026-10-28; the sheet card stacks the crop above the details, on every width): crops in a two-column grid on wide screens; a filter all / to confirm / confirmed instead of the switch; **confirmed sheets in one line** (tick, copy, student, Show, Undo; done 2026-10-28).
- ~~Flags: resolved flags in a closed "Resolved (n)" expansion.~~ Closed 2026-10-28: Flags was already restyled.
- Grading (done 2026-10-28: the top bar and the answer header stick together; the question and solution below them): sticky toolbar; a keyboard icon button instead of "Press H…". The item arrows (up/down) and copy arrows (left/right) stay different: they show the keys.

Order: (1) `theme.py` (`apply`, `page`, `card`, `dialog`) on generation; (2) the Process panel's Next and the tab badges; (3) Scan and read in four cards, shorter texts (done 2026-10-28: five cards, the user kept How to scan as the first, foldable, its state remembered); (4) Overview (done 2026-10-28), Flags and Results (closed: already restyled); (5) Identification and Grading.
8. ~~Commands~~: decided 2026-10-27: `omr gui`, with `generate-gui`, `correct-gui` and `calibrate-gui` kept as shortcuts.
9. ~~Home screen content~~: decided 2026-10-27: the section cards only (recent folders, model status: later).
10. ~~Current exam~~: decided 2026-10-27: one working folder shared by generation and correction.
11. ~~Settings~~: decided 2026-10-27: one shared page (models, display); the calibration is a section of its own.
