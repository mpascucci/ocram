"""Aggregate exams: the percent scores of several exams joined in one table (students in rows, exams in
columns, N/A where a student has no score). The exams are read live from their working folders' results
stores, only if their grading is complete (`grading.export_blocked`). Student data: the table is written
like the other exports (see `scan.check_data_location`)."""

import csv
import json
import statistics
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import grades, grading as g, stats
from .editor.header import header_args, header_fields
from .exam_codes import split_exam_code, split_term_code
from .examfolder import BUILD, READ
from .export.sheets import FORMATS, _write_ods, _write_xlsx
from .roster import identifier_key, normalize_name
from .store import Store

NA = "N/A"


@dataclass
class ExamScores:
    """One exam's scores: its name, and per student key the student and the percent (None: no score)."""
    name: str
    folder: Path | None = None
    students: list = field(default_factory=list)   # (first name, last name, shown identifier, percent | None)
    clashes: list[str] = field(default_factory=list)   # students of this exam sharing a key (left as N/A)


@dataclass
class Aggregate:
    exams: list[str]
    head: list[str]
    rows: list[list]   # first name, last name, identifier, then a percent (2 decimals) or NA per exam
    problems: list[str] = field(default_factory=list)
    folders: list[Path] = field(default_factory=list)   # the exams' folders, in the columns' order
    percents: list[list] = field(default_factory=list)   # the rows' scores as numbers (None: no score)
    keys: list[str] = field(default_factory=list)   # the rows' students (`key_text`), to keep what is chosen for them
    sources: list[str] = field(default_factory=list)   # what each score column is, in order: "exam:<folder>" or "item:<name>"


@dataclass
class ExamDetails:
    """What the header of an exam's source says about it, for the list of exams (all text; "" where unknown)."""
    code: str = ""      # the course code, ABC1
    session: str = ""   # 2, if the header has one
    title: str = ""     # the exam title (the header's course), Course Title
    kind: str = ""      # Quiz
    number: str = ""    # 2
    term: str = ""      # Fall 2026
    date: str = ""      # 2026-11-11, if the header has one


_details: dict = {}   # (folder, snapshot's mtime) -> ExamDetails


def exam_details(folder: Path) -> ExamDetails:
    """The details of an exam from the header of the source copied into its newest snapshot (the exam as printed);
    empty fields if there is no snapshot or no readable header. Nothing in the folder is changed."""
    snaps = sorted(folder.glob("*_snapshot_*.zip"))
    if not snaps:
        return ExamDetails()
    snap = snaps[-1]
    try:
        stamp = (folder, snap.stat().st_mtime_ns)
    except OSError:
        return ExamDetails()
    if stamp not in _details:
        try:
            with zipfile.ZipFile(snap) as z:
                names = z.namelist()
                exam_json = f"{BUILD}/exam.json" if f"{BUILD}/exam.json" in names else "exam.json"
                source = json.loads(z.read(exam_json)).get("source") if exam_json in names else None
                if source not in names:
                    typs = [n for n in names if n.endswith(".typ") and "/" not in n]
                    source = typs[0] if len(typs) == 1 else None
                text = z.read(source).decode("utf-8") if source else ""
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            text = ""
        fields = header_fields(text)
        session = (header_args(text) or {}).get("session")
        code = fields.get("course-code", "")
        kind, number = split_exam_code(fields.get("exam-code", ""))
        term, year = split_term_code(fields.get("term-code", ""))
        _details[stamp] = ExamDetails(
            code, session.written if session is not None and session.written.isdigit() else "",
            fields.get("course", ""), kind, str(number or ""),
            f"{term} {year}" if term and year else term, fields.get("date", ""))
    return _details[stamp]


def chronological_index(date: str, dates: list[str]) -> int:
    """Where a new exam goes in the list of exams: before the first one with a later date (the dates are
    "YYYY-MM-DD", "" where an exam has none, left out of the comparison). Without a date it goes last."""
    if not date:
        return len(dates)
    return next((i for i, other in enumerate(dates) if other and other > date), len(dates))


def store_path(folder: Path) -> Path:
    return folder / BUILD / READ / "results.sqlite"


def exam_problem(folder: Path) -> str:
    """Why this folder can't be aggregated ("" if it can): not an exam with copies read, or its grading
    isn't complete (flags, students to confirm, answers to grade). The store is opened, read and closed;
    nothing of the folder is changed except what opening a store always does (older tables get their columns)."""
    if not folder.is_dir():
        return f"{folder} is not a folder"
    if not any(folder.glob("*_snapshot_*.zip")) or not store_path(folder).is_file():
        return "no exam with scans read here (open it in Correct first)"
    store = Store(folder / BUILD / READ)
    try:
        return g.export_blocked(store)
    finally:
        store.close()


def name_key(first: str, last: str) -> tuple:
    """A name for matching: accents, case, spaces and hyphens ignored; the last name not swapped with the first."""
    return (normalize_name(last), normalize_name(first))


def same_student(a: tuple, b: tuple, by_name: bool) -> bool:
    """Whether two students (first name, last name, identifier) are the same person. By name: the same name, unless
    both have an identifier and these differ (never merged then). By identifier: the same identifier when both have
    one, else the same name."""
    ids = identifier_key(a[2]), identifier_key(b[2])
    if ids[0] and ids[1]:
        return ids[0] == ids[1] and (not by_name or name_key(*a[:2]) == name_key(*b[:2]))
    return name_key(*a[:2]) == name_key(*b[:2])


def key_text(person: tuple) -> str:
    """A student (first name, last name, identifier) as text, to keep what is chosen for the student in the settings."""
    return "|".join((*name_key(*person[:2]), identifier_key(person[2])))


@dataclass
class ValuesImport:
    """What importing one value per student from a table gave (`import_values`)."""
    read: int = 0                                                  # entries read (rows with a student)
    values: dict[str, float] = field(default_factory=dict)         # student `key_text` -> percent, for the matched
    errors: list[str] = field(default_factory=list)                # rows skipped, none of them blocking
    not_matched: list[str] = field(default_factory=list)           # entries of the file with no student in the table
    without_value: list[str] = field(default_factory=list)         # students of the table that got no value


def parse_percent(text: str) -> float | None:
    """A percent typed as 85, 85.5, 85,5 or 85%; None if it isn't a number from 0 to 100."""
    try:
        value = float(str(text).strip().rstrip("%").strip().replace(",", "."))
    except ValueError:
        return None
    return value if 0 <= value <= 100 else None


def import_values(rows: list[list[str]], header: int, columns: dict[str, int], students: list[tuple],
                  keys: list[str]) -> ValuesImport:
    """A value per student from a table (`columns`: first_name, last_name, identifier, value). A student matches
    only if the names and the identifier are all the same (`key_text`) as one of the table's `students` (first
    name, last name, identifier; `keys` their key texts). A row missing a field, with a value that isn't a percent
    or repeating a student is skipped and reported; it never stops the import."""
    out = ValuesImport()
    known = set(keys)
    seen: dict[str, int] = {}
    for r, row in enumerate(rows[header + 1:], start=header + 2):
        if not any(c.strip() for c in row):
            continue
        get = lambda f: row[columns[f]].strip() if columns[f] < len(row) else ""
        first, last, ident, text = get("first_name"), get("last_name"), get("identifier"), get("value")
        who = f"{first} {last}".strip() or f"row {r}"
        if not (first and last and ident):
            out.errors.append(f"Row {r} skipped: missing first name, last name or id")
            continue
        value = parse_percent(text)
        if value is None:
            out.errors.append(f"Row {r} ({who}) skipped: {'no value' if not text else repr(text)} is not a "
                              "percent from 0 to 100")
            continue
        key = key_text((first, last, ident))
        if key in seen:
            out.errors.append(f"Row {r} ({who}) skipped: already on row {seen[key]}")
            continue
        seen[key] = r
        out.read += 1
        if key in known:
            out.values[key] = value
        else:
            out.not_matched.append(f"{who} ({ident})")
    out.without_value = [f"{p[0]} {p[1]}".strip() for p, k in zip(students, keys) if k not in out.values]
    return out


def load_exam(folder: Path, by_name: bool = True) -> ExamScores:
    """The percents of a complete exam; ValueError with the reason if it isn't. A student who appears twice in
    the exam (same person, `same_student`) is left without a score."""
    why = exam_problem(folder)
    if why:
        raise ValueError(why)
    exam = ExamScores(folder.name, folder)
    store = Store(folder / BUILD / READ)
    try:
        items = g.items(store)
        percent = {}   # identifier -> percent
        for copy in store.graded_copies():
            sheet = g.sheet(store, copy)
            if sheet and sheet["identifier"]:
                percent[sheet["identifier"]] = g.sheet_score(store, copy, items).percent
        for copy in store.absent_copies():   # an absent student scores 0%
            sheet = g.sheet(store, copy)
            if sheet and sheet["identifier"]:
                percent[sheet["identifier"]] = g.absent_score(store, copy, items).percent
        students = [(st["first_name"], st["last_name"], g.shown_identifier(st["identifier"]),
                     percent.get(st["identifier"])) for st in g.students(store)]
    finally:
        store.close()
    twice = set()
    for i, a in enumerate(students):
        for j in range(i + 1, len(students)):
            if same_student(a, students[j], by_name):
                twice |= {i, j}
    for i in sorted(twice):
        exam.clashes.append(f"{exam.name}: {students[i][0]} {students[i][1]} appears twice (left as {NA})")
    exam.students = [s[:3] + (None,) if i in twice else s for i, s in enumerate(students)]
    return exam


TEXT_CHARS = 160   # how much of a question's text the insights show


@dataclass
class QuestionStat:
    """How one question of one exam was answered."""
    exam: str
    label: str            # Q3a
    title: str            # the question's title, "" without one
    mean: float | None    # the average score, % of its weight, over the answers graded (None: none)
    mean_nonzero: float | None   # ... leaving out the answers with 0 points (None: every answer got 0)
    zeros: int            # the answers that got 0 points
    n: int                # the answers graded
    text: str = ""        # the beginning of the question's text (without its title), on one line


@dataclass
class ExamInsights:
    name: str
    questions: list[QuestionStat] = field(default_factory=list)
    grading_seconds: float | None = None   # the active time in Grading, from the recorded statistics (None: not recorded)


def exam_insights(folder: Path) -> ExamInsights:
    """The questions of a complete exam, answered how well, and its recorded grading time (`stats`: only if the
    exam's statistics switch was on while it was graded)."""
    out = ExamInsights(folder.name)
    store = Store(folder / BUILD / READ)
    try:
        items = g.items(store)
        copies = store.graded_copies()   # the students who sat the exam (as in Results)
        scores = {c: g.sheet_score(store, c, items) for c in copies}
        for it in items:
            done = [scores[c].items[it.key] / it.weight * 100 for c in copies
                    if scores[c].status[it.key] not in ("todo", "started", "absent")] if it.weight else []
            nonzero = [d for d in done if d > 0]
            title, text = " ".join(it.title.split()), " ".join(it.text.split())
            if title and text.startswith(title):   # the text starts with the title: shown once
                text = text[len(title):].lstrip(" .:")
            out.questions.append(QuestionStat(
                folder.name, it.label, title,
                statistics.fmean(done) if done else None, statistics.fmean(nonzero) if nonzero else None,
                len(done) - len(nonzero), len(done), text[:TEXT_CHARS].rstrip() + ("..." if len(text) > TEXT_CHARS else "")))
        rows = stats.events(store)
        if rows:
            timed = stats.timings(rows)["pages"]
            out.grading_seconds = sum(s for (_, page), s in timed.items() if page == "grading")
    except Exception:   # a store without the events table, say: no time, the questions stay
        pass
    finally:
        store.close()
    return out


@dataclass
class Insights:
    """What the exams in the list say about the questions and the grading time (`insights`)."""
    best: QuestionStat | None = None      # the highest average score
    worst: QuestionStat | None = None     # the lowest average over the answers that got points
    most_zeros: QuestionStat | None = None   # the most answers with 0 points
    exams: list[ExamInsights] = field(default_factory=list)

    @property
    def grading_seconds(self) -> float | None:
        """The total over the exams that recorded it (None: none did)."""
        recorded = [e.grading_seconds for e in self.exams if e.grading_seconds is not None]
        return sum(recorded) if recorded else None


def insights(exams: list[ExamInsights]) -> Insights:
    """The best answered question (highest average), the worst (lowest average, the 0-point answers left out: a
    question every student got 0 on isn't there) and the one with the most 0-point answers, across all the
    exams. A tie goes to the first."""
    questions = [q for e in exams for q in e.questions]
    answered = [q for q in questions if q.mean is not None]
    some = [q for q in questions if q.mean_nonzero is not None]
    zeros = [q for q in questions if q.zeros]
    return Insights(max(answered, key=lambda q: q.mean, default=None), min(some, key=lambda q: q.mean_nonzero, default=None),
                    max(zeros, key=lambda q: q.zeros, default=None), exams)


def aggregate(folders: list[Path], by_name: bool = True) -> Aggregate:
    """The table of the exams in `folders` (in this order). An exam that can't be read is left out and
    named in `problems`. Students are matched by `same_student`; the identifier shown is the first one found."""
    exams, problems = [], []
    for folder in folders:
        try:
            exams.append(load_exam(folder, by_name))
        except ValueError as e:
            problems.append(f"{folder.name}: {e}")
    names = [e.name for e in exams]
    names = [n if names.count(n) == 1 else f"{n} ({k + 1})" for k, n in enumerate(names)]   # same folder name twice
    for e in exams:
        problems += e.clashes
    people: list[list] = []   # first name, last name, identifier, {exam index: percent}
    for k, e in enumerate(exams):
        for first, last, ident, percent in e.students:
            for person in people:
                if k not in person[3] and same_student(person[:3], (first, last, ident), by_name):
                    person[2] = person[2] or ident   # the identifier, once one is known
                    person[3][k] = percent
                    break
            else:
                people.append([first, last, ident, {k: percent}])
    rows, numbers, keys = [], [], []
    for first, last, ident, cells in sorted(people, key=lambda p: (p[1].lower(), p[0].lower(), p[2])):
        numbers.append([cells.get(k) for k in range(len(exams))])
        rows.append([first, last, ident] + [NA if p is None else f"{p:.2f}" for p in numbers[-1]])
        keys.append(key_text((first, last, ident)))
    if not by_name:
        typed = sorted(f"{r[1]} {r[0]}" for r in rows if not r[2])
        if typed:
            problems.append(f"No identifier, matched by name: {', '.join(typed)}")
    return Aggregate(names, ["first_name", "last_name", "identifier"] + names, rows, problems,
                     [e.folder for e in exams], numbers, keys)


DEFAULT_WEIGHT = 10   # % of the final score
SUM = "w.sum"


@dataclass
class Item:
    """A weighted item that isn't an exam (participation, homework...): a score in % for every student, the
    default unless one is typed for the student."""
    name: str
    weight: float   # % of the final score
    default: float  # the score of every student without one typed, 0 to 100
    charted: bool = False   # shown in the charts of the exams' scores (the class trend, a student's scores)
    attendance: bool = False   # the item made by Add attendance: its name may be changed, this stays (final vs attendance chart)
    date: str = ""   # "YYYY-MM-DD" or "": where it goes among the exams when added; it has a place of its own after


def source_of_exam(folder: Path) -> str:
    return f"exam:{folder}"


def source_of_item(name: str) -> str:
    return f"item:{name}"


def arranged_sources(order: list[str], exam_sources: list[str], items: list[Item]) -> list[str]:
    """The columns of the scores in order: the sources of `order` that still exist, then those it doesn't name
    (the exams, then the items); the attendance items always last."""
    known = set(exam_sources) | {source_of_item(i.name) for i in items}
    attendance = {source_of_item(i.name) for i in items if i.attendance}
    sequence: list[str] = []
    for source in list(order) + exam_sources + [source_of_item(i.name) for i in items]:
        if source in known and source not in sequence:
            sequence.append(source)
    return sorted(sequence, key=lambda s: s in attendance)   # stable: attendance last


def with_items(result: Aggregate, items: list[Item], values: dict[tuple[str, str], float],
               order: list[str] | None = None) -> Aggregate:
    """The table with a column for each item: the default score of the item, or the one typed for the student
    (`values`: {(item name, student `key_text`): percent}). The columns follow `order` (`source_of_exam` and
    `source_of_item` texts); what it doesn't name comes after, the exams then the items; the attendance
    items always come last. `sources` of the result names every score column."""
    first = result.head[:3]
    exam_sources = [source_of_exam(result.folders[j]) if j < len(result.folders) else f"exam:{name}"
                    for j, name in enumerate(result.exams)]
    by_source = {source_of_item(i.name): i for i in items} | {s: None for s in exam_sources}
    sequence = arranged_sources(order or [], exam_sources, items)
    rows, numbers, names = [], [], []
    for k, key in enumerate(result.keys):
        row, nums = list(result.rows[k][:3]), []
        for source in sequence:
            item = by_source[source]
            if item is None:
                j = exam_sources.index(source)
                row.append(result.rows[k][3 + j])
                nums.append(result.percents[k][j])
            else:
                score = min(max(values.get((item.name, key), item.default), 0.0), 100.0)
                row.append(f"{score:.2f}")
                nums.append(score)
        rows.append(row)
        numbers.append(nums)
    for source in sequence:
        names.append(by_source[source].name if by_source[source] else result.exams[exam_sources.index(source)])
    return replace(result, exams=names, head=first + names, rows=rows, percents=numbers, sources=sequence)


def weighted(result: Aggregate, weights: list[float]) -> Aggregate:
    """The table with a last column \"w.sum\": each score times its exam's weight (% of the final score), summed
    and divided by 100, so weights adding up to 100 give a percent. A missing score counts 0."""
    sums = [sum(w * (p or 0.0) for w, p in zip(weights, row)) / 100 for row in result.percents]
    return replace(result, head=result.head + [SUM], rows=[r + [f"{s:.2f}"] for r, s in zip(result.rows, sums)])


def with_grades(result: Aggregate, spec: dict, weights: list[float]) -> Aggregate:
    """A weighted table (`weighted`) with a last column "grade": the letter of each w.sum divided by the total
    weight (a percent of what the exams weigh), by the grading `spec` (grades.SPEC_KEYS: a scale or a curve,
    as in Results)."""
    total = sum(weights)
    letters = grades.assign(spec, {k: float(r[-1]) / total * 100 if total else 0.0
                                   for k, r in enumerate(result.rows)})
    return replace(result, head=result.head + ["grade"], rows=[r + [letters[k]] for k, r in enumerate(result.rows)])


def final_grades(result: Aggregate, overrides: dict[str, str]) -> Aggregate:
    """The table with the letters chosen by hand (`overrides`, {`key_text`: letter}) instead of the computed
    ones, in the grade column (the last)."""
    rows = [r[:-1] + [overrides.get(key) or r[-1]] for r, key in zip(result.rows, result.keys)]
    return replace(result, rows=rows)


def grade_counts(result: Aggregate, overrides: dict[str, str], letters: list[str]) -> list[tuple[str, int]]:
    """How many students have each letter of the grade column (the last), the letters chosen by hand
    (`overrides`) counting instead of the computed ones. In the order of `letters` (the grading's, best first);
    a letter that isn't one of them (a stale override) comes after, only if somebody has it."""
    counts: dict[str, int] = {}
    for row in final_grades(result, overrides).rows:
        counts[row[-1]] = counts.get(row[-1], 0) + 1
    return [(letter, counts.get(letter, 0)) for letter in letters] + [
        (letter, n) for letter, n in counts.items() if letter not in letters]


def chart_columns(names: list[str], items: list[Item]) -> list[int]:
    """The places of the columns (the exams, then the items) shown in the charts of the scores: every exam, and the
    items marked to show in the charts."""
    hidden = {i.name for i in items if not i.charted}
    return [k for k, name in enumerate(names) if name not in hidden]


@dataclass
class ClassStats:
    """The statistics of the class behind the table (the charts of the Aggregate page)."""
    exams: list[str]
    mean: list[float | None]   # per exam: the mean percent of the students with a score (None: nobody has one)
    sd: list[float | None]     # ... and their standard deviation (the sample's; 0 for one student)
    n: list[int]               # ... and how many they are
    finals: list[float]        # per student with at least one score: the w.sum as a percent of the total weight


def class_stats(result: Aggregate, weights: list[float]) -> ClassStats:
    """The mean and spread of each exam's scores, and the final weighted scores. A student with no score in an
    exam (N/A) is not in that exam's mean; one with no score at all is not in the final scores (an absent
    student scores 0, so is in both)."""
    total = sum(weights)
    columns = [[row[k] for row in result.percents] for k in range(len(result.exams))]
    mean, sd, n = [], [], []
    for column in columns:
        values = [p for p in column if p is not None]
        n.append(len(values))
        mean.append(statistics.fmean(values) if values else None)
        sd.append(statistics.stdev(values) if len(values) > 1 else 0.0 if values else None)
    finals = [sum(w * (p or 0.0) for w, p in zip(weights, row)) / total
              for row in result.percents if total and any(p is not None for p in row)]
    return ClassStats(list(result.exams), mean, sd, n, finals)


def attendance_points(result: Aggregate, weights: list[float], items: list[Item]) -> list[tuple[str, float, float]] | None:
    """(student, attendance, final score) of each student with at least one exam score, both in percent (the final
    score as in `class_stats`), for the first item made by Add attendance; None without such an item. The item is
    found by its flag, not by its name, which the user may have changed. `result` holds the items' columns
    (`with_items`) and `weights` one weight for each column."""
    found = [source_of_item(item.name) for item in items if item.attendance]
    total = sum(weights)
    if not found or found[0] not in result.sources or not total:
        return None
    column = result.sources.index(found[0])
    exams = [k for k, s in enumerate(result.sources) if s.startswith("exam:")]
    return [(f"{row[0]} {row[1]}".strip(), p[column], sum(w * (v or 0.0) for w, v in zip(weights, p)) / total)
            for row, p in zip(result.rows, result.percents) if any(p[k] is not None for k in exams)]


def histogram(values: list[float], bins: int = 10) -> list[int]:
    """How many of `values` (percents) fall in each of `bins` equal intervals of 0 to 100; 100 is in the last."""
    counts = [0] * bins
    for v in values:
        counts[min(max(int(v // (100 / bins)), 0), bins - 1)] += 1
    return counts


def write_aggregate(result: Aggregate, path: Path) -> None:
    """The table as a CSV, an Excel workbook or an OpenDocument sheet, by the file's extension."""
    if path.suffix not in FORMATS:
        raise ValueError(f"the file type must be one of {', '.join(FORMATS)}")
    if path.suffix == ".csv":
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(result.head)
            w.writerows(result.rows)
    else:
        sheets = [("Aggregate", [result.head] + result.rows)]
        (_write_xlsx if path.suffix == ".xlsx" else _write_ods)(path, sheets)
