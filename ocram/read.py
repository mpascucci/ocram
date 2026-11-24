"""Part 3: optical reading of the aligned pages produced by part 2 (`scan.run_scan`).

Steps, all safe to re-run (manual decisions are kept):
    items      error_budget, weight, question text and solution of each graded item
    bubbles    multiple choice reading and automatic error marks
    crops      answer areas cut per item, for grading by question
    identify   student identification (local vision model + roster)
    transcribe optional transcription of open answers (--transcribe)
"""

import json
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import extrastudents
from .bubbles import auto_marks, read_sheet
from .crops import SEPARATE, answer_crops, cut
from .footer import PROMPT as FOOTER_PROMPT, SCHEMA as FOOTER_SCHEMA, read_footers, unread
from .ident import PROMPT as IDENT_PROMPT, SCHEMA as IDENT_SCHEMA, IdSummary, IdTimeouts, Transcriber, \
    export_identification, identify
from .examfolder import items_file, results_db
from .items import parse_items
from .layout import Layout
from .mathtext import warm
from .ollama import Ollama, OllamaError
from .prompts import PROMPTS
from .reference import Reference
from .roster import Student, normalize_identifier
from .scanio import read_png, write_png
from .store import Store

TRANSCRIBE_PROMPT_VERSION = PROMPTS["transcription"]["version"]
TRANSCRIBE_PROMPT = PROMPTS["transcription"]["text"]   # with {language}: use transcribe_prompt
DEFAULT_LANGUAGE = "English"


def transcribe_prompt(language: str = DEFAULT_LANGUAGE) -> str:
    """The transcription prompt telling the model the language of the answers (a name: English, Italiano...)."""
    return TRANSCRIBE_PROMPT.replace("{language}", language.strip() or DEFAULT_LANGUAGE)

# what the model writes when nothing is handwritten: NO_HANDWRITING, the token the prompt asks for (any
# case, in quotes or with a final full stop too). Replaced by "" as soon as the transcription arrives,
# before it is stored: the comment model never sees it. Nothing else counts as empty ("", [] and _ are
# real answers in code)
EMPTY_ANSWERS = ("no_handwriting", "no_handwriting.", '"no_handwriting"')


def clean_transcription(text: str) -> str:
    """The model's transcription, stripped; "" when it says nothing is handwritten."""
    text = text.strip()
    return "" if text.lower() in EMPTY_ANSWERS else text


@dataclass
class ReadSummary:
    items: int = 0
    sheets: int = 0
    bubbles: int = 0
    auto_marks: int = 0
    crops_new: int = 0
    ident: IdSummary | None = None
    id_csv: Path | None = None      # identification.csv, for a quick check
    id_to_check: int = 0
    transcribed: int = 0
    printed: int = 0                # sheets identified by the name printed on them (copies.csv)
    footers: int = 0                # pages not recognised whose footer gave copy and page
    notes: list[str] = field(default_factory=list)


def load_items(store: Store, layout: Layout, source: Path | None, log: Callable[[str], None],
               texts: dict | None = None) -> int:
    """Items of the layout, with their texts: `texts` (from a snapshot's exam.json) or
    from the items file of the source `source`."""
    if texts is not None:
        pass
    elif source and items_file(source).exists():
        texts = parse_items(source)
    else:
        texts = {}
        log(f"warning: {source and items_file(source)} not found: no question texts and solutions "
            f"(build the exam)")
    # answered on a separate sheet: the item's answer area is the note (crops.SEPARATE)
    separate = {(b.question, b.part) for b in layout.boxes if b.kind == "answer-area" and b.label == SEPARATE}
    with store.db:
        for g in layout.grading:
            t = texts.get((g.question, g.part))
            store.db.execute(
                """INSERT INTO items (question, part, error_budget, weight, bonus, text, solution, title, areas, section,
                                      separate)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (question, part) DO UPDATE SET
                       error_budget = CASE WHEN edited THEN error_budget ELSE excluded.error_budget END,
                       weight = CASE WHEN edited THEN weight ELSE excluded.weight END,
                       bonus = excluded.bonus, text = excluded.text, solution = excluded.solution,
                       title = excluded.title, areas = excluded.areas, section = excluded.section,
                       separate = excluded.separate""",
                (g.question, g.part, g.error_budget, g.weight, int(g.bonus),
                 t.text if t else None, t.solution if t else None, t.title if t else None,
                 json.dumps(t.areas) if t else None, t.section if t else None,
                 int((g.question, g.part) in separate)))
    # the formulas of every text, compiled once to MathML for the Grading page
    warm(store.db, [x for t in texts.values() for x in (t.text, t.solution, *(s for a in t.areas for s in a))])
    return len(layout.grading)


def apply_printed(store: Store, printed: dict[int, str], students: list[Student]) -> int:
    """Copies printed with a student's name (copies.csv): confirmed from the copy number,
    so identification skips them. A decision already taken in the GUI is kept."""
    by_key = {normalize_identifier(s.identifier): s.identifier for s in students}
    n = 0
    with store.db:
        for copy in store.copies():
            identifier = by_key.get(normalize_identifier(printed.get(copy, "")))
            if not identifier:
                continue
            row = store.db.execute("SELECT status FROM sheets WHERE copy = ?", (copy,)).fetchone()
            if row and row["status"] in ("confirmed", "unassigned"):
                continue
            store.db.execute("""INSERT INTO sheets (copy, identifier, status, clear) VALUES (?, ?, 'confirmed', 1)
                                ON CONFLICT (copy) DO UPDATE SET identifier = excluded.identifier, status = 'confirmed'""",
                             (copy, identifier))
            n += 1
    return n


def save_roster(store: Store, students: list[Student]) -> None:
    with store.db:
        store.db.execute("DELETE FROM students")
        store.db.executemany("INSERT INTO students VALUES (?, ?, ?, ?)",
                             [(s.identifier, s.first_name, s.last_name, s.row) for s in students])


def read_bubbles(store: Store, layout: Layout, ref: Reference, summary: ReadSummary,
                 progress: Callable[[str, int, int], None] | None = None, thresholds: dict | None = None,
                 copies: list[int] | None = None, reset: bool = False, only_new: bool = False) -> None:
    """Read the bubbles and set the automatic error marks. `reset` (a Read): every mark of a
    multiple-choice answer is cleared and set again, except on the confirmed answers (done);
    without it (one copy at once), marks of an item with a manual mark are kept.
    `only_new`: only the pages not read yet (no bubbles recorded: a new scan, or a page whose image changed, see
    `Store.invalidate`); the pages already read keep their readings and marks."""
    images = store.page_images()
    bubble_pages = sorted({b.page for b in layout.boxes if b.kind in ("choice", "multichoice")})
    if not bubble_pages:
        return
    blanks = {p: ref.page(p) for p in bubble_pages}
    copies = store.copies() if copies is None else copies
    done = {(r["copy"], r["page"]) for r in store.db.execute("SELECT DISTINCT copy, page FROM bubbles")} \
        if only_new else set()
    if only_new:
        copies = [c for c in copies if any((c, p) in images and (c, p) not in done for p in bubble_pages)]
    for k, copy in enumerate(copies, 1):
        if progress:
            progress("bubbles", k - 1, len(copies))
        pages = {p: read_png(images[(copy, p)]) for p in bubble_pages if (copy, p) in images and (copy, p) not in done}
        if not pages:
            continue
        bubbles = read_sheet(pages, blanks, layout, thresholds)
        if reset:   # from scratch, except the confirmed answers (done): their readings and marks stay
            confirmed = {(r["question"], r["part"]) for r in store.db.execute(
                "SELECT question, part FROM answers_done WHERE copy = ?", (copy,))}
            bubbles = [b for b in bubbles if b.item not in confirmed]
            with store.db:
                store.db.executemany("DELETE FROM marks WHERE copy = ? AND question = ? AND part = ?",
                                     [(copy, q, p) for q, p in {b.item for b in bubbles}])
            manual = set()
        else:
            manual = {(r["question"], r["part"]) for r in store.db.execute(
                "SELECT DISTINCT question, part FROM marks WHERE copy = ? AND source = 'manual'", (copy,))}
        marks = auto_marks(bubbles)
        with store.db:
            store.db.executemany(
                "INSERT OR REPLACE INTO bubbles VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(copy, b.box.page, b.box.question, b.box.part, b.box.kind, b.box.label, int(b.box.correct),
                  b.box.x, b.box.y, b.box.w, b.box.h, round(b.fill, 4), round(b.outside, 4), b.cls)
                 for b in bubbles])
            # automatic marks are recomputed, except on items the corrector already touched
            items = {b.item for b in bubbles} - manual
            store.db.executemany("DELETE FROM marks WHERE copy = ? AND question = ? AND part = ? AND source = 'auto'",
                                 [(copy, q, p) for q, p in items])
            store.db.executemany(
                "INSERT INTO marks (copy, question, part, page, x, y, kind, source) VALUES (?, ?, ?, ?, ?, ?, ?, 'auto')",
                [(copy, m.question, m.part, m.page, round(m.x, 2), round(m.y, 2), m.kind)
                 for m in marks if (m.question, m.part) in items])
        summary.bubbles += len(bubbles)
        summary.auto_marks += sum(1 for m in marks if (m.question, m.part) in items)
    if progress:
        progress("bubbles", len(copies), len(copies))


def make_crops(store: Store, layout: Layout, summary: ReadSummary,
               progress: Callable[[str, int, int], None] | None = None, copies: list[int] | None = None) -> None:
    images = store.page_images()
    crops = answer_crops(layout)
    # a crop is done if its rectangle is the current one (the margins can change between versions)
    done = {(r["copy"], r["question"], r["part"], r["n"]): (r["x"], r["y"], r["w"], r["h"])
            for r in store.db.execute("SELECT * FROM crops")}
    copies = store.copies() if copies is None else copies
    for k, copy in enumerate(copies, 1):
        if progress:
            progress("answer crops", k - 1, len(copies))
        page_cache: dict[int, object] = {}
        rows = []
        for c in crops:
            image = f"crops/{c.item}/c{copy:03d}_{c.n}.png"
            rect = (round(c.x, 2), round(c.y, 2), round(c.w, 2), round(c.h, 2))
            # done, unless its image was deleted (the read folder is temporary) or its rectangle changed
            if (done.get((copy, c.question, c.part, c.n)) == rect and (store.work / image).exists()) \
                    or (copy, c.page) not in images:
                continue
            if c.page not in page_cache:
                page_cache[c.page] = read_png(images[(copy, c.page)])
            write_png(store.work / image, cut(page_cache[c.page], c))
            rows.append((copy, c.question, c.part, c.n, c.page, image, *rect, int(c.sketch)))
        with store.db:
            store.db.executemany("INSERT OR REPLACE INTO crops (copy, question, part, n, page, image, x, y, w, h, "
                                 "sketch) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        summary.crops_new += len(rows)
    if progress:
        progress("answer crops", len(copies), len(copies))


def mcq_marks_to_clear(store: Store) -> int:
    """How many marks (automatic or by the corrector) a Read would clear: those on
    multiple-choice answers not confirmed (done)."""
    return store.db.execute(
        """SELECT COUNT(*) FROM marks m
           WHERE EXISTS (SELECT 1 FROM bubbles b WHERE b.copy = m.copy AND b.question = m.question AND b.part = m.part)
             AND NOT EXISTS (SELECT 1 FROM answers_done d
                             WHERE d.copy = m.copy AND d.question = m.question AND d.part = m.part)""").fetchone()[0]


def read_copy(store: Store, layout: Layout, copy: int, thresholds: dict | None = None) -> None:
    """Read one copy at once (bubbles, answer crops), after one of its pages was filed, kept or
    taken back in Flags; the identification of page 1 is `identify_again` (the model)."""
    summary = ReadSummary()
    read_bubbles(store, layout, Reference(layout), summary, thresholds=thresholds, copies=[copy])
    make_crops(store, layout, summary, copies=[copy])


def parse_item_list(spec: str, layout: Layout) -> set[tuple[str, str]]:
    """'none', 'all', or a list such as '3b,7' (7 = every item of question 7)."""
    keys = {(g.question, g.part) for g in layout.grading}
    spec = spec.strip().lower()
    if spec in ("", "none"):
        return set()
    if spec == "all":
        return keys
    chosen: set[tuple[str, str]] = set()
    for token in spec.replace(" ", "").split(","):
        q, p = token.rstrip("abcdefghijklmnopqrstuvwxyz"), token.lstrip("0123456789")
        match = {k for k in keys if k[0] == q and (not p or k[1] == p)}
        if not match:
            raise ValueError(f"--transcribe: no graded item {token!r}")
        chosen |= match
    return chosen


def transcribe_answers(store: Store, items: set[tuple[str, str]], ollama: Ollama, model: str,
                       summary: ReadSummary, log: Callable[[str], None],
                       progress: Callable[[str, int, int], None] | None = None,
                       language: str = DEFAULT_LANGUAGE) -> None:
    prompt = transcribe_prompt(language)
    rows = store.db.execute(
        """SELECT c.* FROM crops c LEFT JOIN transcriptions t
               ON t.copy = c.copy AND t.question = c.question AND t.part = c.part AND t.n = c.n
           WHERE t.copy IS NULL ORDER BY c.question, c.part, c.copy, c.n""").fetchall()
    rows = [r for r in rows if (r["question"], r["part"]) in items]
    if rows:
        log(f"  transcribing {len(rows)} answers with {model} (resumable: Ctrl+C and re-run)")
    for n, r in enumerate(rows, 1):
        if progress:
            progress("transcription", n - 1, len(rows))
        text, seconds = ollama.chat_image(model, prompt, read_png(store.work / r["image"]))
        text = clean_transcription(text)
        with store.db:
            store.db.execute("INSERT OR REPLACE INTO transcriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (r["copy"], r["question"], r["part"], r["n"], text.strip(), model,
                              TRANSCRIBE_PROMPT_VERSION, round(seconds, 2),
                              datetime.now().isoformat(timespec="seconds")))
        summary.transcribed += 1
        if n % 10 == 0:
            log(f"  {n}/{len(rows)} answers transcribed")


@contextmanager
def _id_timeouts(ollama: Ollama | None, id_timeouts: IdTimeouts | None):
    """The arguments of `identify` that give each request its timeout (`id_timeouts`); the client's own timeout
    comes back at the end, since the same client goes on to other requests."""
    if ollama is None or id_timeouts is None:
        yield {}
        return
    original = ollama.timeout
    try:
        yield {"timeouts": id_timeouts, "set_timeout": lambda seconds: setattr(ollama, "timeout", seconds)}
    finally:
        ollama.timeout = original


def run_read(layout: Layout, work: Path, students: list[Student] | None, *, source: Path | None = None,
             identify_students: bool = True, transcribe: str = "none",
             ollama: Ollama | None = None, fast: str = "qwen3.5:4b", strong: str = "qwen3.5:9b",
             id_dpi: int = 150, ident_transcriber: Transcriber | None = None,
             id_timeouts: IdTimeouts | None = None,
             footer_reader: Callable | None = None,
             log: Callable[[str], None] = print,
             progress: Callable[[str, int, int], None] | None = None,
             printed: dict[int, str] | None = None, texts: dict | None = None,
             thresholds: dict | None = None, reread_all: bool = False,
             language: str = DEFAULT_LANGUAGE) -> ReadSummary:
    """`reread_all`: read the bubbles of every page again, clearing the marks on the answers not confirmed; else
    only the pages not read yet (new scans), and the other copies keep their marks.
    `texts` (item texts of a snapshot) replaces parsing `source`;
    `ident_transcriber` and `footer_reader` replace the model calls of the identification
    and of the footers of the pages not recognised (tests);
    `progress(phase, done, total)` feeds the GUI progress bar; `printed` ({copy: identifier},
    from copies.csv) identifies the personalized copies without the model; `thresholds`
    (bubble reading, from the print calibration recorded in the snapshot) replace the
    defaults."""
    if not results_db(work).exists():
        raise ValueError(f"no results store in {work}: scan the pages first")
    store = Store(work)
    try:
        store.bind_exam(layout)
        summary = ReadSummary(sheets=len(store.copies()))
        ref = Reference(layout)
        summary.items = load_items(store, layout, source, log, texts)
        if students:
            save_roster(store, students)
            if printed:
                summary.printed = apply_printed(store, printed, students)
        summary.printed += extrastudents.sync(store)   # the students added for a late exam stay, and their new copies are confirmed
        log("  bubbles...")
        read_bubbles(store, layout, ref, summary, progress, thresholds, reset=True, only_new=not reread_all)
        log("  answer crops...")
        make_crops(store, layout, summary, progress)

        to_transcribe = parse_item_list(transcribe, layout)
        footers = bool(unread(store))
        if identify_students or to_transcribe or footers:
            ollama = ollama or Ollama()
            if progress:
                progress("local model", 0, 0)   # the bar was full from the crops: indeterminate until the next phase
            try:
                available = ollama.models()
            except OllamaError as e:
                summary.notes.append(f"{e}; identification, footers and transcription skipped")
                return summary
            if not fast:
                summary.notes.append("no identification model chosen (Settings); identification and footers skipped")
                return summary
            missing = [m for m in (fast, strong) if m and m not in available]
            if missing:
                raise ValueError(f"Ollama models not installed: {', '.join(missing)} (ollama pull <model>)")
            if footers:
                log("  footers of the pages not recognised...")
                if progress:
                    progress("footers of the pages not recognised", 0, 0)
                summary.footers = read_footers(
                    store, layout, footer_reader or (
                        lambda image: ollama.chat_image(fast, FOOTER_PROMPT, image, FOOTER_SCHEMA)[0]), log)
            if identify_students:
                log("  identification..." + ("" if students else " (no class list: the readings, to type in)"))
                with _id_timeouts(ollama, id_timeouts) as timeout_args:
                    summary.ident = identify(
                        store, layout, students or [],
                        transcribe=ident_transcriber or (
                            lambda copy, image, model: ollama.chat_image(model, IDENT_PROMPT, image, IDENT_SCHEMA)),
                        read_image=read_png, fast=fast, strong=strong,
                        low_dpi=id_dpi, unload=ollama.unload, log=log, progress=progress, **timeout_args)
                summary.id_csv = work / "identification.csv"
                summary.id_to_check = export_identification(store, summary.id_csv)
            if to_transcribe:
                transcribe_answers(store, to_transcribe, ollama, fast, summary, log, progress, language)
        return summary
    finally:
        store.close()


def identify_again(store: Store, layout: Layout, copies: list[int], ollama: Ollama | None, fast: str, strong: str,
                   id_dpi: int = 150, ident_transcriber: Transcriber | None = None,
                   id_timeouts: IdTimeouts | None = None) -> IdSummary:
    """The identification alone, with the class list of the last Read (the students table), after a
    first page was filed or chosen in Flags: the readings of `copies` are forgotten (another scan
    of their first page), the other sheets keep theirs (no model call)."""
    with store.db:
        store.db.executemany("DELETE FROM id_readings WHERE copy = ?", [(c,) for c in copies])
    students = [Student(r["first_name"], r["last_name"], r["identifier"], r["row"]) for r in store.db.execute(
        "SELECT * FROM students WHERE row IS NOT NULL ORDER BY row")]
    with _id_timeouts(ollama, id_timeouts) as timeout_args:
        summary = identify(store, layout, students,
                           transcribe=ident_transcriber or (
                               lambda copy, image, model: ollama.chat_image(model, IDENT_PROMPT, image, IDENT_SCHEMA)),
                           read_image=read_png, fast=fast, strong=strong, low_dpi=id_dpi,
                           unload=ollama.unload if ollama else lambda model: None, log=lambda message: None,
                           **timeout_args)
    export_identification(store, store.work / "identification.csv")
    return summary


def report_read(summary: ReadSummary, store: Store, log: Callable[[str], None] = print) -> None:
    """What `run_read` did, for the user (closes the store)."""
    log(f"{summary.items} graded items; {summary.sheets} sheets")
    log(f"bubbles read: {summary.bubbles}, automatic error marks: {summary.auto_marks}")
    log(f"answer crops: {summary.crops_new} new")
    if summary.footers:
        log(f"pages not recognised whose footer gave copy and page: {summary.footers} (suggested in Flags)")
    if summary.printed:
        log(f"sheets identified by the printed name (copies.csv): {summary.printed}")
    if summary.ident:
        s = summary.ident
        log(f"identification: {s.clear} clear proposals, {s.unclear} unclear, {s.failed} unreadable "
            + (f"({s.timeouts} timed out: Read again) " if s.timeouts else "")
            + f"({s.calls} model calls, {s.seconds / 60:.1f} min); all to be confirmed in the GUI")
        if s.absent:
            log(f"roster students with no sheet ({len(s.absent)}): "
                + ", ".join(st.name for st in s.absent[:15]) + (" ..." if len(s.absent) > 15 else ""))
        if summary.id_csv:
            log(f"copy -> student list: {summary.id_csv}"
                + (f" ({summary.id_to_check} to check, see column 'check')" if summary.id_to_check else ""))
    if summary.transcribed:
        log(f"answers transcribed: {summary.transcribed}")
    for note in summary.notes:
        log(f"note: {note}")
    try:
        flags = store.open_flags()
        log(f"open flags: {len(flags)}" + (" (Flags tab)" if flags else ""))
    finally:
        store.close()
