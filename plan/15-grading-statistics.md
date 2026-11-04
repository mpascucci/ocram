# Part 15: grading statistics

**Status: planned 2026-11-04 (settled with the user, one question at a time); stages 1, 2 and 3 done 2026-11-04 (`omr/stats.py`, the GUI in `app.py` and `scanread.py`; `tests/test_stats.py`, GUI tests); next: the user tries it on a demo.** Stage 3 details: the switch in Scan & Read's Exam card; Pause in the header (PC and tablet) is also the sign that recording is on (no separate chip); the file is named from the neutral codes typed (`grading_statistics_<course>_<grader>_<term>_<exam type>.csv`), never the exam's own course code; Delete detailed statistics also turns the switch off (the record ends there), and VACUUMs the store and the snapshot's copy. Copies left out: the gaps are computed on every event, then those of the copies left out are dropped (removing their events first would stretch the gaps around them). The scan resolution and the hardware class are typed in the export dialog (the store doesn't know the scanner's settings). The device and the page come from the request being handled (`stats.set_where`, set by `app.py`), not from arguments: the hooks sit in `grading.py` only, plus the flag actions, the pages shown and Read in the GUI.

What the tool proposed against what the corrector decided, and how long the correction took, recorded during grading and exported as **aggregates only**, one file per exam. A teacher sees how well reading and identification worked, how much the model's help was used, and the time the whole correction took (to compare with correcting by hand).

## Principles

- **Off by default, per exam**: a switch "Record grading statistics" on the Scan & Read page (with the exam's class list choice), saved in the exam's `exam.toml` (`statistics = true`), turned on once before grading; a chip in the header (PC and tablet) while it is on. Nothing is recorded for an exam without it. The export says whether recording was on from the first Identification action, so a partial record is flagged.
- The detailed record stays in the exam's results store, on the corrector's computer. Nothing goes online.
- The export holds **no names, identifiers, copy numbers, answers, images or student text**: counts and distributions only.
- After the export, a button deletes the detailed record (with a confirmation). Marks, scores, comments and grades are never touched by it.
- Recording changes nothing in grading: the events are written, never read by grading, the scores export or `export.results_hash` (not in `export.EXPORTED`).

## The record: one new store table

```sql
CREATE TABLE IF NOT EXISTS events (       -- grading statistics: what the corrector did, when, where
    id       INTEGER PRIMARY KEY,
    time     TEXT NOT NULL,               -- ISO, local, to the second
    device   TEXT NOT NULL,               -- pc | tablet
    page     TEXT NOT NULL,               -- identification | flags | grading | results
    kind     TEXT NOT NULL,               -- see below
    copy     INTEGER,                     -- NULL for actions not about one copy
    question TEXT, part TEXT,
    data     TEXT                         -- JSON, kind-specific
);
```

Written, when the exam's switch is on, by the functions of `omr/grading.py` (and the flag actions of `omr/store.py`) that already carry each decision; the caller passes `device` and `page` (the server knows whether the request comes from the tablet page or the PC page). One helper `stats.record(store, ...)`.

| kind | when | data |
|---|---|---|
| `shown` | a page, or an answer in Grading, is shown | — |
| `done` / `undone` | `set_done` | — |
| `mark` | `add_mark` | `{"kind", "source": "manual"}` |
| `mark-removed` | `delete_mark` | `{"source"}` (removing an `auto` mark = a box read wrongly) |
| `zero`, `manual-score` | `set_zero`, `set_manual_score` | the value |
| `comment` | `add_comment` | `{"suggested": bool, "edited": bool, "model"}` |
| `transcription-edited` | `edit_transcription` (first edit of a given area) | `{"model"}` |
| `transcription-opened` | the tablet's compact view opens the transcription dialog | — |
| `confirm` | `confirm_student`, `confirm_typed_student` | `{"proposed": bool, "changed": bool, "model"}` (read from `sheets` and `id_readings` **before** the update overwrites them) |
| `flag` | a flag kept, a page filed, ignored or assigned | `{"flag_kind", "action"}` (`keep` = resolved without change) |
| `grade`, `export` | a letter override, the scores export | — |

The identifiers and texts themselves are never written into `data`: only booleans, kinds and model names.

## Time

- **Active time**: the gaps between consecutive events, each **capped at 2 minutes** (a pause counts at most 2 minutes), attributed to the page (and, in Grading, the answer) of the earlier event. **Per device**: the PC's and the tablet's events are two separate streams (the PC may sit on Results while the tablet grades): gaps are taken within a stream, never between a PC and a tablet event. Switching pages back and forth adds each stretch to its page.
- **Per answer** (copy × item): the capped gaps from its `shown` to the next answer shown; per question type and per device.
- **Per page**: one line each: Grading, Identification, Flags, Results and export.
- **Pause** (settled 2026-11-04): a Pause button in the header (PC and tablet) while the switch is on. Recording doesn't stop: the button records `pause`, and an overlay greys the screen ("Paused: click or press a key to resume"); its first click or key closes it and records `resume` (that click doesn't act on the page). The time from `pause` to `resume` counts zero, no cap, on that device only; the 2-minute cap still applies to breaks taken without Pause. The export reports the number of pauses.
- **Total**: the sum of the pages' lines (active time, not wall clock).
- **Read**: its duration as **machine time**, a separate line (unattended).
- **Scanning**: done at the scanner, not measured; an optional "scanning time (minutes)" typed in the export dialog.

## Figures (from the events and the existing tables)

- Multiple choice boxes: read (`bubbles`), changed by the corrector (auto marks removed: false marks; manual marks added on multiple-choice items: missed marks).
- Pages: assigned automatically vs by hand (`pages.assigned = 'manual'`).
- Identification: per model, proposals confirmed unchanged, changed, or none proposed (`confirm` events).
- Flags: by kind (`flags`), and resolved without change (`flag` events with `keep`).
- Transcriptions: offered (`transcriptions`), edited by the corrector, left unchanged (the app can't tell "relied on" from "not looked at"); on the tablet's compact view also opened or not.
- Suggested comments: offered (drafts generated), added unchanged, added edited, not added.
- Models: name and tag (from `id_readings`, `transcriptions`, `comments`).
- Times: count, median, quartiles, min, max: never individual timings.

## The export

- **Export page**: a "Grading statistics" button next to the scores export. Its dialog: course code, grader code, term, exam type, hardware class (typed, remembered in `gui.toml`), optional scanning time; the students (or copies) to leave out, chosen from the class list, not saved. Copies left out are dropped from every figure.
- **File**: CSV only (settled 2026-11-04: flat data, pooled by stacking files), `export/<name>_grading_statistics.csv`, long format (context rows include `recording_complete`), one row per figure: `format_version, section, measure, question_type, device, n_copies, n, value, median, q1, q3, min, max, small_group`. `small_group` = yes when the figure comes from fewer than 10 copies.
- Context rows: the codes typed, copies included, pages per copy, questions by type, class list used or not, scan resolution.
- After the export the dialog offers **Delete detailed statistics**: empties `events` in the store **and in the snapshot's copy of the store** (`snapshot.restore_results` would bring them back otherwise).

## Stages

1. `events` table, `omr/stats.py` (`record`), the hooks in `grading.py` / `store.py` and the GUI callers (`app.py`, `tablet.py`) with device and page; tests that grading results are the same with and without events.
2. The aggregates (`stats.summary`) and the CSV; tests on a `tests/synth.py` demo with simulated events (times, opt-outs, small groups, no identifiers in the file).
3. The Scan & Read switch, the header chip and the Pause button with its overlay, the Export dialog, the button, the delete; GUI tests. Then a run by the user on a demo.
