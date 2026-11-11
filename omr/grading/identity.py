"""Sheet scores, grade overrides and the student of each copy (confirmed, typed in, candidates)."""

from dataclasses import dataclass, field

from .. import stats
from ..store import Store
from .item_model import Item, errors_of, item_score, items
from .marks import answer_status, manual_score, marks_of


@dataclass
class SheetScore:
    copy: int
    items: dict[str, float] = field(default_factory=dict)   # item key -> score
    errors: dict[str, float] = field(default_factory=dict)
    status: dict[str, str] = field(default_factory=dict)
    raw: float = 0.0
    total_weight: float = 0.0
    override: float | None = None   # the score typed by the corrector (%): the final one instead of the calculated

    @property
    def calculated_percent(self) -> float:
        return self.raw / self.total_weight * 100 if self.total_weight else 0.0

    @property
    def percent(self) -> float:
        """The final score: the one typed by the corrector if there is one, else the calculated one."""
        return self.calculated_percent if self.override is None else self.override

    @property
    def calculated_graded_percent(self) -> float:
        """The points of the answers graded so far (those to grade count 0) over the exam's total:
        `calculated_percent` once the sheet is fully graded."""
        graded = sum(s for k, s in self.items.items() if self.status[k] not in ("todo", "started"))
        return graded / self.total_weight * 100 if self.total_weight else 0.0

    @property
    def graded_percent(self) -> float:
        """`calculated_graded_percent`, or the score typed by the corrector."""
        return self.calculated_graded_percent if self.override is None else self.override

    @property
    def to_grade(self) -> int:
        return sum(1 for s in self.status.values() if s in ("todo", "started"))


def sheet_score(store: Store, copy: int, all_items: list[Item] | None = None) -> SheetScore:
    all_items = all_items if all_items is not None else items(store)
    score = SheetScore(copy, total_weight=sum(i.weight for i in all_items if not i.bonus))
    for item in all_items:
        manual = manual_score(store, copy, item)
        errors = 0.0 if manual is not None else errors_of(marks_of(store, copy, item), item)
        status = answer_status(store, copy, item)
        # answered on a separate sheet: its manual score, 0 until typed (no marks)
        s = 0.0 if status == "absent" else manual if manual is not None else 0.0 if item.separate \
            else item_score(item, errors)
        score.items[item.key], score.errors[item.key], score.status[item.key] = s, errors, status
        score.raw += s
    typed = store.db.execute("SELECT percent FROM score_overrides WHERE copy = ?", (copy,)).fetchone()
    score.override = typed["percent"] if typed else None
    return score


def score_overrides(store: Store) -> dict[int, float]:
    """{copy: percent} the scores typed in Results over the calculated ones."""
    return {r["copy"]: r["percent"] for r in store.db.execute("SELECT copy, percent FROM score_overrides")}


def set_score_override(store: Store, copy: int, percent: float | None) -> None:
    """A copy's final score (% of the exam) typed by the corrector, never below 0 (above 100 is possible, as with
    a bonus question); None: the calculated one again."""
    with store.db:
        if percent is None:
            store.db.execute("DELETE FROM score_overrides WHERE copy = ?", (copy,))
        else:
            store.db.execute("INSERT OR REPLACE INTO score_overrides VALUES (?, ?)", (copy, max(float(percent), 0.0)))


def sheet(store: Store, copy: int):
    return store.db.execute("SELECT * FROM sheets WHERE copy = ?", (copy,)).fetchone()


def student(store: Store, identifier: str | None):
    return store.db.execute("SELECT * FROM students WHERE identifier = ?", (identifier,)).fetchone() if identifier else None


def students(store: Store) -> list:
    return store.db.execute("SELECT * FROM students ORDER BY last_name, first_name").fetchall()


def candidates(store: Store, copy: int) -> list:
    return store.db.execute("""SELECT c.*, s.first_name, s.last_name FROM candidates c
                               LEFT JOIN students s ON s.identifier = c.identifier WHERE copy = ? ORDER BY rank""",
                            (copy,)).fetchall()


def grade_overrides(store: Store) -> dict[int, str]:
    """{copy: letter} the letters chosen in Results over the computed ones."""
    return {r["copy"]: r["letter"] for r in store.db.execute("SELECT copy, letter FROM grade_overrides")}


def set_grade_override(store: Store, copy: int, letter: str | None) -> None:
    """A copy's letter grade chosen by the corrector; None or "": the computed one again."""
    with store.db:
        if letter:
            store.db.execute("INSERT OR REPLACE INTO grade_overrides VALUES (?, ?)", (copy, letter))
        else:
            store.db.execute("DELETE FROM grade_overrides WHERE copy = ?", (copy,))
    stats.record(store, "grade", copy, on=bool(letter))


def confirm_student(store: Store, copy: int, identifier: str) -> None:
    """The corrector confirms (or chooses) the student of a sheet."""
    _confirm_event(store, copy, identifier)
    with store.db:
        store.db.execute("""INSERT INTO sheets (copy, identifier, status) VALUES (?, ?, 'confirmed')
                            ON CONFLICT (copy) DO UPDATE SET identifier = excluded.identifier, status = 'confirmed'""",
                         (copy, identifier))


def _confirm_event(store: Store, copy: int, identifier: str) -> None:
    """Stats: the proposal before the confirmation overwrites it (proposed or not, changed or
    not, by which model); no identifier is recorded."""
    old = store.db.execute("""SELECT s.identifier, s.status, r.model FROM sheets s
                              LEFT JOIN id_readings r ON r.id = s.reading_id WHERE s.copy = ?""", (copy,)).fetchone()
    proposed = bool(old and old["identifier"])
    stats.record(store, "confirm", copy, proposed=proposed, changed=proposed and old["identifier"] != identifier,
                 again=bool(old and old["status"] == "confirmed"), model=old["model"] if old else None)


NO_ID = "copy:"   # key of a student typed in without an identifier: copy:<n>, never shown


def has_class_list(store: Store) -> bool:
    """Students come from a class list (they have its row number), not typed in from the sheets."""
    return store.db.execute("SELECT 1 FROM students WHERE row IS NOT NULL LIMIT 1").fetchone() is not None


def shown_identifier(identifier: str | None) -> str:
    """The identifier as written by the student: empty for one typed in without it."""
    return "" if not identifier or identifier.startswith(NO_ID) else identifier


def confirm_typed_student(store: Store, copy: int, first_name: str, last_name: str, identifier: str) -> str:
    """No class list: the corrector types the student of a sheet (starting from what the model
    read). The identifier is optional: without it the student is keyed by the copy. Returns
    the key; ValueError without a name, or with an identifier confirmed on another sheet."""
    first_name, last_name, identifier = first_name.strip(), last_name.strip(), identifier.strip()
    if not (first_name or last_name):
        raise ValueError("write the student's name")
    key = identifier or f"{NO_ID}{copy}"
    other = store.db.execute("SELECT copy FROM sheets WHERE identifier = ? AND copy != ? AND status = 'confirmed'",
                             (key, copy)).fetchone()
    if other:
        raise ValueError(f"{identifier} is already confirmed for copy {other['copy']}")
    old = sheet(store, copy)
    with store.db:
        store.db.execute("INSERT OR REPLACE INTO students VALUES (?, ?, ?, NULL)", (key, first_name, last_name))
    confirm_student(store, copy, key)
    if old and old["identifier"] and old["identifier"] != key:   # typed differently before: drop the old one
        with store.db:
            store.db.execute("""DELETE FROM students WHERE identifier = ? AND row IS NULL
                                AND identifier NOT IN (SELECT identifier FROM sheets WHERE identifier IS NOT NULL)""",
                             (old["identifier"],))
    return key


def assign_none(store: Store, copy: int) -> None:
    """The corrector marks a sheet as blank / not assigned: it belongs to no student and is left
    out of grading, results and export (`Store.graded_copies`)."""
    with store.db:
        store.db.execute("DELETE FROM absent_sheets WHERE copy = ?", (copy,))
        store.db.execute("""INSERT INTO sheets (copy, identifier, status) VALUES (?, NULL, 'unassigned')
                            ON CONFLICT (copy) DO UPDATE SET identifier = NULL, status = 'unassigned'""", (copy,))
    stats.record(store, "unassign", copy)


def set_absent(store: Store, copy: int, absent: bool) -> None:
    """The student of a (confirmed) sheet was absent, or no longer: the sheet is left out of grading and
    scores 0% (`absent_score`). Nothing graded is changed or deleted, so switching it off restores the sheet."""
    with store.db:
        if absent:
            store.db.execute("INSERT OR IGNORE INTO absent_sheets VALUES (?)", (copy,))
        else:
            store.db.execute("DELETE FROM absent_sheets WHERE copy = ?", (copy,))
    stats.record(store, "absent", copy, on=absent)


def absent_score(store: Store, copy: int, all_items: list[Item] | None = None) -> SheetScore:
    """The score of an absent student's sheet: 0 on every question, 0%, nothing left to grade."""
    all_items = all_items if all_items is not None else items(store)
    score = SheetScore(copy, total_weight=sum(i.weight for i in all_items if not i.bonus))
    for item in all_items:
        score.items[item.key], score.errors[item.key], score.status[item.key] = 0.0, 0.0, "absent"
    return score


def unconfirm_student(store: Store, copy: int) -> None:
    """Undo a confirmation or an 'unassigned': back to the proposal, or to unidentified."""
    with store.db:
        store.db.execute("DELETE FROM absent_sheets WHERE copy = ?", (copy,))
        store.db.execute("UPDATE sheets SET status = 'proposed' WHERE copy = ? AND identifier IS NOT NULL", (copy,))
        store.db.execute("UPDATE sheets SET status = 'unidentified' WHERE copy = ? AND status = 'unassigned'", (copy,))
    stats.record(store, "unconfirm", copy)
