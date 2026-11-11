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

from . import grades, grading as g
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


def with_items(result: Aggregate, items: list[Item], values: dict[tuple[str, str], float]) -> Aggregate:
    """The table with a column for each item after the exams': the default score of the item, or the one typed
    for the student (`values`: {(item name, student `key_text`): percent})."""
    if not items:
        return result
    rows, numbers = [list(r) for r in result.rows], [list(p) for p in result.percents]
    for item in items:
        for k, key in enumerate(result.keys):
            score = min(max(values.get((item.name, key), item.default), 0.0), 100.0)
            numbers[k].append(score)
            rows[k].append(f"{score:.2f}")
    names = [item.name for item in items]
    return replace(result, exams=result.exams + names, head=result.head + names, rows=rows, percents=numbers)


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
