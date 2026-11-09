"""Marks of an answer: X and ~ marks, zero, manual score, done/confirmed status and warnings."""

from .. import stats
from ..store import Store
from .item_model import Item, MANUAL, MARK_KINDS, ZERO


def answer_status(store: Store, copy: int, item: Item) -> str:
    """done: finished by the corrector; auto: multiple choice read and marked
    automatically (no warning: answer_warning); started: has marks; todo: nothing yet;
    absent: no crop and no bubbles (page missing). Answered on a separate sheet (no crop
    ever): started with a manual score, else todo; never absent."""
    q, p = item.question, item.part
    if store.db.execute("SELECT 1 FROM answers_done WHERE copy = ? AND question = ? AND part = ?",
                        (copy, q, p)).fetchone():
        return "done"
    has_bubbles = store.db.execute("SELECT 1 FROM bubbles WHERE copy = ? AND question = ? AND part = ?",
                                   (copy, q, p)).fetchone()
    if manual_score(store, copy, item) is not None:   # typed, to confirm
        return "started"
    if has_bubbles:   # read unclearly: to grade by hand
        return "started" if answer_warning(store, copy, item) else "auto"
    if item.separate:
        return "todo"
    if store.db.execute("SELECT 1 FROM marks WHERE copy = ? AND question = ? AND part = ?", (copy, q, p)).fetchone():
        return "started"
    if not store.db.execute("SELECT 1 FROM crops WHERE copy = ? AND question = ? AND part = ?",
                            (copy, q, p)).fetchone():
        return "absent"
    return "todo"


def can_confirm(store: Store, copy: int, item: Item) -> bool:
    """An answer on a separate sheet is confirmed only with its manual score; any other one always."""
    return not item.separate or manual_score(store, copy, item) is not None


def set_done(store: Store, copy: int, item: Item, done: bool = True) -> None:
    """Mark an answer finished (or not); an answer on a separate sheet without its manual score
    stays as it is (can_confirm)."""
    if done and not can_confirm(store, copy, item):
        return
    with store.db:
        if done:
            store.db.execute("INSERT OR IGNORE INTO answers_done VALUES (?, ?, ?)", (copy, item.question, item.part))
        else:
            store.db.execute("DELETE FROM answers_done WHERE copy = ? AND question = ? AND part = ?",
                             (copy, item.question, item.part))
    stats.record(store, "done" if done else "undone", copy, item)


def answer_warning(store: Store, copy: int, item: Item) -> str:
    """Why the automatic reading of a multiple-choice answer can't be trusted ("" if it can):
    an unclear bubble, or several answers to a one-answer question. No error is marked
    automatically on such an answer: the corrector decides (Grading tab)."""
    rows = store.db.execute("SELECT kind, label, class FROM bubbles WHERE copy = ? AND question = ? AND part = ? "
                            "ORDER BY label", (copy, item.question, item.part)).fetchall()
    unclear = [r["label"] for r in rows if r["class"] == "ambiguous"]
    if unclear:
        return (f"Unclear bubble{'s' * (len(unclear) > 1)} {', '.join(unclear)}: the automatic reading is not "
                "reliable. Check the answer and mark the errors by hand.")
    filled = [r["label"] for r in rows if r["class"] == "filled"]
    if rows and rows[0]["kind"] == "choice" and len(filled) > 1:
        return (f"{len(filled)} answers marked ({', '.join(filled)}) where one is asked: no error marked "
                "automatically. Decide and mark by hand.")
    return ""


def crops_of(store: Store, copy: int, item: Item) -> list:
    return store.db.execute("SELECT * FROM crops WHERE copy = ? AND question = ? AND part = ? ORDER BY n",
                            (copy, item.question, item.part)).fetchall()


def marks_of(store: Store, copy: int, item: Item) -> list:
    return store.db.execute("SELECT * FROM marks WHERE copy = ? AND question = ? AND part = ? ORDER BY id",
                            (copy, item.question, item.part)).fetchall()


def add_mark(store: Store, copy: int, item: Item, page: int, x: float, y: float, kind: str) -> int:
    if kind not in MARK_KINDS:
        raise ValueError(f"unknown mark {kind!r}")
    with store.db:
        mark_id = store.db.execute(
            "INSERT INTO marks (copy, question, part, page, x, y, kind, source) VALUES (?, ?, ?, ?, ?, ?, ?, 'manual')",
            (copy, item.question, item.part, page, round(x, 2), round(y, 2), kind)).lastrowid
    stats.record(store, "mark", copy, item, kind=kind)
    return mark_id


def delete_mark(store: Store, mark_id: int) -> None:
    """Delete a mark. Deleting an automatic mark turns the item's remaining automatic
    marks into manual ones, so that running Read again won't bring it back."""
    row = store.db.execute("SELECT * FROM marks WHERE id = ?", (mark_id,)).fetchone()
    if not row:
        return
    with store.db:
        store.db.execute("DELETE FROM marks WHERE id = ?", (mark_id,))
        store.db.execute("DELETE FROM gap_reviews WHERE mark_id = ?", (mark_id,))   # its gap's blue zigzag comes back
        if row["source"] == "auto":
            store.db.execute("UPDATE marks SET source = 'manual' WHERE copy = ? AND question = ? AND part = ?",
                             (row["copy"], row["question"], row["part"]))
    # an automatic mark removed: a box read wrongly (stats)
    stats.record(store, "mark-removed", row["copy"], (row["question"], row["part"]),
                 kind=row["kind"], source=row["source"])


def is_zero(store: Store, copy: int, item: Item) -> bool:
    """The answer has no points (the 0 points button): a ZERO mark."""
    return any(m["kind"] == ZERO for m in marks_of(store, copy, item))


def answer_start(store: Store, copy: int, item: Item):
    """Where the answer starts: its first crop, or its first bubble (page, x, y), or None."""
    return store.db.execute("SELECT page, x, y FROM crops WHERE copy = ? AND question = ? AND part = ? "
                            "ORDER BY n LIMIT 1", (copy, item.question, item.part)).fetchone() or \
        store.db.execute("SELECT page, x, y FROM bubbles WHERE copy = ? AND question = ? AND part = ? "
                         "ORDER BY y, x LIMIT 1", (copy, item.question, item.part)).fetchone()


def set_zero(store: Store, copy: int, item: Item, on: bool) -> None:
    """The 0 points button: one ZERO mark at the start of the answer (answer_start), or none.
    Drawn as the answer struck through (sketches: a cross; multiple choice: "0 points" in the
    margin), not where the mark is."""
    for m in marks_of(store, copy, item):
        if m["kind"] == ZERO:
            delete_mark(store, m["id"])
    if not on:
        return
    where = answer_start(store, copy, item)
    if where:
        add_mark(store, copy, item, where["page"], where["x"], where["y"], ZERO)


def manual_score(store: Store, copy: int, item: Item) -> float | None:
    row = store.db.execute("SELECT score FROM manual_scores WHERE copy = ? AND question = ? AND part = ?",
                           (copy, item.question, item.part)).fetchone()
    return None if row is None else row["score"]


def set_manual_score(store: Store, copy: int, item: Item, score: float | None) -> None:
    """A manual score (kept between 0 and the item's weight; it takes off 0 points), or none."""
    with store.db:
        store.db.execute("DELETE FROM manual_scores WHERE copy = ? AND question = ? AND part = ?",
                         (copy, item.question, item.part))
        if score is not None:
            store.db.execute("INSERT INTO manual_scores VALUES (?, ?, ?, ?)",
                             (copy, item.question, item.part, min(max(float(score), 0.0), item.weight)))
    stats.record(store, "manual-score", copy, item, on=score is not None)
    if score is not None:
        set_zero(store, copy, item, False)
    elif not can_confirm(store, copy, item):   # on a separate sheet: no score, no longer confirmed
        set_done(store, copy, item, False)


def manual_copies(store: Store, item: Item) -> list[int]:
    """The copies with a manual score for this item."""
    return [r["copy"] for r in store.db.execute(
        "SELECT copy FROM manual_scores WHERE question = ? AND part = ? ORDER BY copy", (item.question, item.part))]


def shown_marks(store: Store, copy: int, item: Item) -> list:
    """The marks drawn on the answer: its marks, plus with a manual score its marker (kind
    MANUAL, at answer_start, with the score); the marks stay visible, they just don't count."""
    marks = list(marks_of(store, copy, item))
    score = manual_score(store, copy, item)
    if score is None:
        return marks
    where = answer_start(store, copy, item)
    if where is not None:
        marks.append({"kind": MANUAL, "page": where["page"], "x": where["x"], "y": where["y"], "score": score})
    return marks
