"""Aggregate exams: the percent scores of several exams joined in one table (students in rows, exams in
columns, N/A where a student has no score). The exams are read live from their working folders' results
stores, only if their grading is complete (`grading.export_blocked`). Student data: the table is written
like the other exports (see `scan.check_data_location`)."""

import csv
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import grades, grading as g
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
