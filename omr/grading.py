"""Grading model on top of the results store (part 4): scores, marks, comments,
identification decisions and flags. Used by the GUI and by the exports.

Scoring (plan/4-gui.md):
    item score  = (error_budget - errors) / error_budget * weight, floored at 0
    errors      = sum of marks: X = 1, ~ = 0.5, 0 = all of the item's points
    exam score  = sum of item scores / W * 100, W = total weight of the non-bonus items
"""

import textwrap
import csv
import json
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from . import stats
from .store import Store

MARK_VALUES = {"X": 1.0, "~": 0.5}
ZERO = "0"        # mark meaning "no points for this item" (blank or entirely wrong answer)
MANUAL = "manual"   # shown_marks' marker of a manual score (not a row of marks)
MARK_KINDS = ("X", "~", ZERO)
COMMENT_MODES = ("inline", "numbered")


def remember_comment(recent: list[str], text: str, replaces: str | None = None, keep: int = 200) -> None:
    """The comments used in this session, latest first (kept in memory only): `text` goes first;
    `replaces`, the remembered comment it was picked from and edited, is updated (dropped)."""
    text = text.strip()
    for old in (replaces, text):
        while old in recent:
            recent.remove(old)
    if text:
        recent.insert(0, text)
        del recent[keep:]


def wrap_comment(text: str, width: int) -> list[str]:
    """A comment's lines for drawing: its own line breaks kept, each line wrapped at `width` characters."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        lines += textwrap.wrap(paragraph, max(width, 10), break_long_words=True) or [""]
    return lines


@dataclass(frozen=True)
class Item:
    question: str
    part: str
    error_budget: float
    weight: float
    bonus: bool
    text: str
    solution: str
    comment_mode: str
    title: str = ""
    areas: tuple[tuple[str, str], ...] = ()   # (prompt, solution) of each answer area
    section: str = ""                          # the section (= heading) the question is in
    separate: bool = False                     # answered on a separate sheet: no crop, the manual score only

    @property
    def key(self) -> str:
        return f"{self.question}{self.part}"

    @property
    def label(self) -> str:
        return f"Q{self.key}" + (" (bonus)" if self.bonus else "")

    @property
    def caption(self) -> str:
        """Question title (and, for a part, the start of its own text), or the start
        of the question text when there is no title."""
        own = self.text.split(f"({self.part}) ", 1)[-1] if self.part else ""
        first = (own or self.text).split("\n")[0] if not self.title or self.part else ""
        caption = " – ".join(x for x in (self.title, first) if x)
        return caption if len(caption) <= 80 else caption[:79] + "…"

    @property
    def description(self) -> str:
        """First line of the item's own text, without the question title (shown apart)."""
        own = self.text.split(f"({self.part}) ", 1)[-1] if self.part else self.text
        if self.title and own.startswith(self.title + "."):
            own = own[len(self.title) + 1:]
        line = own.strip().split("\n")[0].strip().removeprefix("- ")
        return line if len(line) <= 200 else line[:199] + "…"


def _sort_key(q: str, p: str) -> tuple:
    return (int(q) if q.isdigit() else 0, q, p)


def items(store: Store) -> list[Item]:
    rows = store.db.execute("SELECT * FROM items").fetchall()
    return sorted((Item(r["question"], r["part"], r["error_budget"], r["weight"], bool(r["bonus"]), r["text"] or "",
                        r["solution"] or "", r["comment_mode"] or "inline", r["title"] or "",
                        tuple(tuple(a) for a in json.loads(r["areas"] or "[]")), r["section"] or "",
                        bool(r["separate"]))
                   for r in rows),
                  key=lambda i: _sort_key(i.question, i.part))


def item_score(item: Item, errors: float) -> float:
    if item.error_budget <= 0:
        return 0.0
    return max(0.0, (item.error_budget - errors) / item.error_budget * item.weight)


def errors_of(marks: list, item: Item) -> float:
    """Errors counted by a list of marks (rows with a `kind`)."""
    if any(m["kind"] == ZERO for m in marks):
        return item.error_budget
    return sum(MARK_VALUES.get(m["kind"], 0.0) for m in marks)


# -- answers and their status ------------------------------------------------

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


# -- marks -------------------------------------------------------------------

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


# -- manual scores -------------------------------------------------------------
# the manual score button: weighted points typed by the corrector, in place of the marks' count;
# the marks are kept but hidden and not counted (back when the manual score is removed)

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


# -- handwriting -------------------------------------------------------------
# ink written over an answer with a stylus (Grading's pen tool, plan/10-tablet.md T3): one PNG
# each, red on transparency, kept in the store; feedback, not points

def handwriting_of(store: Store, copy: int, item: Item | None = None) -> list:
    if item is None:
        return store.db.execute("SELECT * FROM handwriting WHERE copy = ? ORDER BY id", (copy,)).fetchall()
    return store.db.execute("SELECT * FROM handwriting WHERE copy = ? AND question = ? AND part = ? ORDER BY id",
                            (copy, item.question, item.part)).fetchall()


def add_handwriting(store: Store, copy: int, item: Item, page: int, x: float, y: float, png: bytes,
                    px_per_mm: float) -> int | None:
    """The ink of a canvas (PNG, `px_per_mm`) whose top left is at page (x, y) mm, cropped to the
    ink: its id, or None if there is no ink."""
    image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None or image.ndim != 3 or image.shape[2] != 4:
        raise ValueError("handwriting: not a PNG with transparency")
    ys, xs = np.nonzero(image[:, :, 3])
    if not len(xs):
        return None
    x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    ok, cropped = cv2.imencode(".png", image[y0:y1, x0:x1])
    with store.db:
        return store.db.execute(
            "INSERT INTO handwriting (copy, question, part, page, x, y, w, h, png) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (copy, item.question, item.part, page, x + x0 / px_per_mm, y + y0 / px_per_mm,
             (x1 - x0) / px_per_mm, (y1 - y0) / px_per_mm, cropped.tobytes())).lastrowid


def handwriting_png(store: Store, hand_id: int) -> bytes | None:
    row = store.db.execute("SELECT png FROM handwriting WHERE id = ?", (hand_id,)).fetchone()
    return row["png"] if row else None


def handwriting_at(store: Store, copy: int, item: Item, page: int, x: float, y: float,
                   tolerance_mm: float = 2.0) -> int | None:
    """The newest handwriting whose ink is within `tolerance_mm` of page (x, y) mm (Grading's
    eraser), or None."""
    for h in reversed(handwriting_of(store, copy, item)):
        if h["page"] != page or not (h["x"] - tolerance_mm <= x <= h["x"] + h["w"] + tolerance_mm
                                     and h["y"] - tolerance_mm <= y <= h["y"] + h["h"] + tolerance_mm):
            continue
        alpha = cv2.imdecode(np.frombuffer(h["png"], np.uint8), cv2.IMREAD_UNCHANGED)[:, :, 3]
        sx, sy = alpha.shape[1] / h["w"], alpha.shape[0] / h["h"]   # pixels per mm
        c0, c1 = int((x - tolerance_mm - h["x"]) * sx), int((x + tolerance_mm - h["x"]) * sx) + 1
        r0, r1 = int((y - tolerance_mm - h["y"]) * sy), int((y + tolerance_mm - h["y"]) * sy) + 1
        if alpha[max(0, r0):max(0, r1), max(0, c0):max(0, c1)].any():
            return h["id"]
    return None


def delete_handwriting(store: Store, hand_id: int) -> None:
    with store.db:
        store.db.execute("DELETE FROM handwriting WHERE id = ?", (hand_id,))


# -- comments ----------------------------------------------------------------

def comments_of(store: Store, copy: int, item: Item | None = None) -> list:
    if item is None:
        return store.db.execute("SELECT * FROM comments WHERE copy = ? ORDER BY page, y, x", (copy,)).fetchall()
    return store.db.execute("SELECT * FROM comments WHERE copy = ? AND question = ? AND part = ? ORDER BY id",
                            (copy, item.question, item.part)).fetchall()


def comment_numbers(store: Store, copy: int) -> dict[int, int]:
    """The numbers of the copy's numbered comments, {id: n}: one sequence from 1 in the copy,
    in their order on the pages (page, top to bottom), as in the annotated PDF."""
    return {c["id"]: n for n, c in enumerate(
        (c for c in comments_of(store, copy) if c["mode"] == "numbered"), 1)}


def add_comment(store: Store, copy: int, item: Item, page: int, x: float, y: float, text: str,
                mode: str = "inline", suggestion: tuple[str, str] | None = None, save: bool = True) -> int:
    """`suggestion` = (model, raw text) when the text was generated by the local model;
    `save` also keeps the text in the item's saved comments, for reuse."""
    if mode not in COMMENT_MODES:
        raise ValueError(f"unknown comment mode {mode!r}")
    text = text.strip()
    with store.db:
        cid = store.db.execute(
            """INSERT INTO comments (copy, question, part, page, x, y, text, mode, source, model, raw, time)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (copy, item.question, item.part, page, round(x, 2), round(y, 2), text, mode,
             "suggested" if suggestion else "manual", *(suggestion or (None, None)),
             datetime.now().isoformat(timespec="seconds"))).lastrowid
        if save:
            store.db.execute("""INSERT INTO comment_library (question, part, text, uses) VALUES (?, ?, ?, 1)
                                ON CONFLICT (question, part, text) DO UPDATE SET uses = uses + 1""",
                             (item.question, item.part, text))
    stats.record(store, "comment", copy, item, mode=mode, suggested=bool(suggestion),
                 **({"model": suggestion[0], "edited": text != stats.suggested_text(suggestion[1]).strip()}
                    if suggestion else {}))
    return cid


def draft(store: Store, copy: int, item: Item, n: int) -> dict:
    """Comment box of an answer area: text, and model/raw when it was generated."""
    row = store.db.execute("""SELECT text, model, raw FROM comment_drafts
                              WHERE copy = ? AND question = ? AND part = ? AND n = ?""",
                           (copy, item.question, item.part, n)).fetchone()
    return dict(row) if row else {"text": "", "model": None, "raw": None}


def verdict(store: Store, copy: int, item: Item, n: int) -> bool | None:
    """The model's verdict (correct or not) on an answer area, while its comment box still
    holds the model's comment (an edited comment is no longer its verdict); None if unknown."""
    d = draft(store, copy, item, n)
    try:
        data = json.loads(d["raw"] or "")
        if data["comment"].strip() == (d["text"] or "").strip() and isinstance(data["correct"], bool):
            return data["correct"]
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def set_draft(store: Store, copy: int, item: Item, n: int, text: str,
              suggestion: tuple[str, str] | None = None) -> None:
    """Save the comment box. A new `suggestion` (model, raw) replaces the recorded one;
    without it, an edit keeps it (the text still comes from the model)."""
    with store.db:
        if not text and not suggestion:
            store.db.execute("DELETE FROM comment_drafts WHERE copy = ? AND question = ? AND part = ? AND n = ?",
                             (copy, item.question, item.part, n))
        elif suggestion:
            store.db.execute("""INSERT OR REPLACE INTO comment_drafts (copy, question, part, n, text, model, raw)
                                VALUES (?, ?, ?, ?, ?, ?, ?)""", (copy, item.question, item.part, n, text, *suggestion))
        else:
            store.db.execute("""INSERT INTO comment_drafts (copy, question, part, n, text) VALUES (?, ?, ?, ?, ?)
                                ON CONFLICT (copy, question, part, n) DO UPDATE SET text = excluded.text""",
                             (copy, item.question, item.part, n, text))
    if suggestion:   # a comment offered by the model
        stats.record(store, "suggestion", copy, item, n=n, model=suggestion[0])
    elif text:       # the corrector typing in the box
        stats.record(store, "draft-typed", copy, item, n=n)


def update_comment(store: Store, comment_id: int, text: str, mode: str) -> None:
    with store.db:
        store.db.execute("UPDATE comments SET text = ?, mode = ? WHERE id = ?", (text.strip(), mode, comment_id))
    _comment_event(store, "comment-edited", comment_id)


def delete_comment(store: Store, comment_id: int) -> None:
    _comment_event(store, "comment-deleted", comment_id)
    with store.db:
        store.db.execute("DELETE FROM comments WHERE id = ?", (comment_id,))


def _comment_event(store: Store, kind: str, comment_id: int) -> None:
    row = store.db.execute("SELECT copy, question, part FROM comments WHERE id = ?", (comment_id,)).fetchone()
    if row:
        stats.record(store, kind, row["copy"], (row["question"], row["part"]))


def comment_library(store: Store, item: Item) -> list[str]:
    return [r["text"] for r in store.db.execute(
        "SELECT text FROM comment_library WHERE question = ? AND part = ? ORDER BY uses DESC, text",
        (item.question, item.part))]


# -- items -------------------------------------------------------------------

def set_item_params(store: Store, item: Item, error_budget: float, weight: float, rescale: bool = False) -> None:
    """The item's error budget and weight, for every copy. Its manual scores: rescaled to the new
    weight (`rescale`), or kept, at most the new weight."""
    with store.db:
        store.db.execute("UPDATE items SET error_budget = ?, weight = ?, edited = 1 WHERE question = ? AND part = ?",
                         (error_budget, weight, item.question, item.part))
        if rescale and item.weight:
            store.db.execute("UPDATE manual_scores SET score = score * ? WHERE question = ? AND part = ?",
                             (weight / item.weight, item.question, item.part))
        store.db.execute("UPDATE manual_scores SET score = MIN(score, ?) WHERE question = ? AND part = ?",
                         (weight, item.question, item.part))


def set_comment_mode(store: Store, item: Item, mode: str) -> None:
    with store.db:
        store.db.execute("UPDATE items SET comment_mode = ? WHERE question = ? AND part = ?",
                         (mode, item.question, item.part))


# -- scores ------------------------------------------------------------------

@dataclass
class SheetScore:
    copy: int
    items: dict[str, float] = field(default_factory=dict)   # item key -> score
    errors: dict[str, float] = field(default_factory=dict)
    status: dict[str, str] = field(default_factory=dict)
    raw: float = 0.0
    total_weight: float = 0.0

    @property
    def percent(self) -> float:
        return self.raw / self.total_weight * 100 if self.total_weight else 0.0

    @property
    def graded_percent(self) -> float:
        """The points of the answers graded so far (those to grade count 0) over the exam's total:
        `percent` once the sheet is fully graded."""
        graded = sum(s for k, s in self.items.items() if self.status[k] not in ("todo", "started"))
        return graded / self.total_weight * 100 if self.total_weight else 0.0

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
    return score


# -- identification and flags ------------------------------------------------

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


# -- without a class list: students typed in from what they wrote ---------------------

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


def unconfirm_student(store: Store, copy: int) -> None:
    with store.db:
        store.db.execute("UPDATE sheets SET status = 'proposed' WHERE copy = ? AND identifier IS NOT NULL", (copy,))
    stats.record(store, "unconfirm", copy)


def open_flags(store: Store) -> list:
    """The open flags to resolve (all about pages; warnings left out)."""
    return store.open_flags()


# -- pages not recognised: assigned by hand, or ignored ---------------------------

def scanned_page(store: Store, page_id: int):
    """A scanned page with its file."""
    return store.db.execute("""SELECT p.*, f.path AS file FROM pages p JOIN scan_files f ON f.id = p.file_id
                               WHERE p.id = ?""", (page_id,)).fetchone()


def copy_pages(store: Store, copy: int) -> list[int]:
    """Pages of a copy found in the scans (ignored ones left out), sorted."""
    return sorted({r["page"] for r in store.db.execute(
        "SELECT page FROM pages WHERE copy = ? AND status != 'ignored'", (copy,))})


def missing_pages(store: Store) -> list[tuple[int, int]]:
    return [(r["copy"], r["page"]) for r in store.db.execute(
        "SELECT copy, page FROM flags WHERE kind = 'missing-page' AND resolved = 0 ORDER BY copy, page")]


def suggest_assignment(store: Store, page_id: int, n_pages: int) -> tuple[int, int] | None:
    """(copy, page) most likely for a page: where it is now; else what the model read on
    its footer; else from its neighbours in the same scan file (the page after copy 3
    page 1 is copy 3 page 2); else the only missing page of the exam; else the first
    missing page; else None."""
    row = scanned_page(store, page_id)
    if row["copy"] is not None:
        return row["copy"], row["page"]
    if row["footer"]:
        copy, page = row["footer"].split("/")
        return int(copy), int(page)
    near = store.db.execute(
        """SELECT copy, page, idx FROM pages WHERE file_id = ? AND copy IS NOT NULL AND status != 'ignored'
           AND idx IN (?, ?)""", (row["file_id"], row["idx"] - 1, row["idx"] + 1)).fetchall()
    for r in sorted(near, key=lambda r: r["idx"]):
        if r["idx"] < row["idx"] and r["page"] < n_pages:
            return r["copy"], r["page"] + 1
        if r["idx"] > row["idx"] and r["page"] > 1:
            return r["copy"], r["page"] - 1
    missing = missing_pages(store)
    return missing[0] if missing else None


def unconfirmed(store: Store) -> list[int]:
    """Copies whose student isn't confirmed yet (Identification)."""
    confirmed = {r[0] for r in store.db.execute("SELECT copy FROM sheets WHERE status = 'confirmed'")}
    return [c for c in store.copies() if c not in confirmed]


def ident_blocked(store: Store) -> str:
    """Why Results must wait ("" if it needn't): sheets not identified."""
    n = len(unconfirmed(store))
    return f"Confirm every student first (Identification: {n} sheet{'s' * (n > 1)} to confirm)" if n else ""


def grading_blocked(store: Store) -> str:
    """Why grading and export must wait ("" if they needn't): flags to resolve (warnings
    don't count), then sheets not identified."""
    if open_flags(store):
        return "Resolve the flags first (Flags)"
    return ident_blocked(store)


def export_blocked(store: Store) -> str:
    """Why the export must wait ("" if it needn't): what blocks grading, then answers left
    to grade (answers on pages not scanned don't count)."""
    why = grading_blocked(store)
    if why:
        return why
    all_items = items(store)
    n = sum(sheet_score(store, c, all_items).to_grade for c in store.copies())
    return f"Finish grading first (Grading: {n} answer{'s' * (n > 1)} to grade)" if n else ""


def copy_choices(store: Store) -> dict[int, str]:
    """{copy: "Copy 3 · Bruno, Elena (confirmed)"} for every copy printed (the exam as
    printed, exam/copies.csv) or scanned: who it belongs to, else the name it was printed
    with, else "not identified"."""
    printed: dict[int, str] = {}
    path = store.work / "exam" / "copies.csv"
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                printed[int(r["copy"])] = f"{r['last_name']}, {r['first_name']}".strip(", ")
    out = {}
    for c in sorted(set(printed) | set(store.copies())):
        s = sheet(store, c)
        who = student(store, s["identifier"]) if s else None
        status = {"confirmed": "confirmed", "proposed": "proposed by the model"}.get(s["status"], "") if s else ""
        if who:
            name = f"{who['last_name']}, {who['first_name']}" + (f" ({status})" if status else "")
        elif s and s["identifier"]:
            name = s["identifier"] + (f" ({status})" if status else "")
        elif printed.get(c):
            name = f"{printed[c]} (printed with the name)"
        else:
            name = "not identified"
        out[c] = f"Copy {c} · {name}"
    return out


def copy_summary(store: Store, copy: int, n_pages: int) -> str:
    """Who a copy belongs to, and which of its pages were found: for choosing a copy."""
    pages = copy_pages(store, copy)
    s = sheet(store, copy)
    who = student(store, s["identifier"]) if s else None
    name = f"{who['first_name']} {who['last_name']}" if who else (s["identifier"] if s and s["identifier"] else "")
    status = {"confirmed": "confirmed", "proposed": "proposed by the model"}.get(s["status"], "") if s else ""
    whose = f"{name} ({status})" if name else "student not identified yet"
    if not pages:
        return f"Copy {copy}: no page found yet; {whose}"
    missing = [p for p in range(1, n_pages + 1) if p not in pages]
    return (f"Copy {copy}: {whose}; pages found {', '.join(map(str, pages))}"
            + (f", missing {', '.join(map(str, missing))}" if missing else ", complete"))


def page_scan(store: Store, copy: int, page: int):
    """The scanned page used for (copy, page) (the first one not ignored), with its file."""
    return store.db.execute("""SELECT p.*, f.path AS file FROM pages p JOIN scan_files f ON f.id = p.file_id
                               WHERE p.copy = ? AND p.page = ? AND p.status != 'ignored' AND p.aligned = 1
                               ORDER BY p.id LIMIT 1""", (copy, page)).fetchone()


def page_pdf(store: Store, copy: int, page: int, out: Path) -> Path | None:
    """One-page PDF of a page as scanned, turned upright, to open in the user's viewer
    (viewers can't be told which page to show): from the scan PDF, or the aligned image
    for image scans. None if the page wasn't scanned."""
    row = page_scan(store, copy, page)
    if row is None:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    source = Path(row["file"])
    if source.suffix.lower() == ".pdf" and source.exists():
        with pymupdf.open(source) as scan:
            doc.insert_pdf(scan, from_page=row["idx"], to_page=row["idx"])
        turn = round((row["rotation_deg"] or 0) / 90) * 90 % 360   # the alignment's rotation, to nearest 90°
        doc[0].set_rotation((doc[0].rotation + turn) % 360)
    else:   # an image scan, or the PDF moved away: the aligned page
        image = store.work / row["image"]
        if not image.exists():
            return None
        pix = pymupdf.Pixmap(str(image))
        w, h = 595.0, 595.0 * pix.height / pix.width   # A4 width, the image's proportions
        doc.new_page(width=w, height=h).insert_image(pymupdf.Rect(0, 0, w, h), filename=str(image))
    doc.save(out)
    return out


def page_image(store: Store, copy: int, page: int):
    return store.page_images().get((copy, page))


def transcription(store: Store, copy: int, item: Item, n: int) -> str | None:
    row = store.db.execute("""SELECT text FROM transcriptions WHERE copy = ? AND question = ? AND part = ?
                              AND n = ?""", (copy, item.question, item.part, n)).fetchone()
    return row["text"] if row else None


def _same_answer(a: str, b: str) -> bool:
    """Two short answers compared ignoring case, accents, spacing and final punctuation, and the
    backticks of an answer written as code (`3`: the solutions keep them, transcriptions don't)."""
    def norm(t: str) -> str:
        t = t.strip()
        if len(t) > 1 and t[0] == t[-1] == "`":
            t = t[1:-1]
        t = unicodedata.normalize("NFKD", t.casefold())
        return " ".join("".join(ch for ch in t if not unicodedata.combining(ch)).split()).strip(" .,;:!")
    return norm(a) == norm(b)


def wrong_gaps(store: Store, copy: int, item: Item, gaps: list[int]) -> set[int]:
    """The gaps (by number) whose transcription is empty or differs from the solution: a visual help
    for the corrector only, never a mark. A gap not transcribed yet is not judged."""
    wrong = set()
    for n in gaps:
        text = transcription(store, copy, item, n)
        solution = item.areas[n - 1][1] if n <= len(item.areas) else ""
        if text is not None and solution and not _same_answer(text, solution):
            wrong.add(n)
    return wrong


def model_progress(store: Store, item: Item) -> tuple[int, int, int]:
    """(answers with written answer areas to transcribe, transcribed, commented) for an item.
    An answer is transcribed when all its areas are; commented when a comment box of it is
    filled or a comment was added to it. Multiple choice and missing pages have no areas;
    sketch areas are not transcribed."""
    key = (item.question, item.part)
    where = "WHERE question = ? AND part = ?"
    areas: dict[int, set[int]] = {}
    for r in store.db.execute(f"SELECT copy, n FROM crops {where} AND NOT sketch", key):
        areas.setdefault(r["copy"], set()).add(r["n"])
    read: dict[int, set[int]] = {}
    for r in store.db.execute(f"SELECT copy, n FROM transcriptions {where}", key):
        read.setdefault(r["copy"], set()).add(r["n"])
    commented = {r["copy"] for r in store.db.execute(
        f"SELECT copy FROM comment_drafts {where} AND text != '' UNION SELECT copy FROM comments {where}", key + key)}
    return (len(areas), sum(1 for c, ns in areas.items() if ns <= read.get(c, set())),
            sum(1 for c in areas if c in commented))


def has_written_answers(store: Store, item: Item) -> bool:
    """Some answer to the item has an answer area (text or sketch): something to comment on."""
    return bool(store.db.execute("SELECT 1 FROM crops WHERE question = ? AND part = ? LIMIT 1",
                                 (item.question, item.part)).fetchone())


def has_text_areas(store: Store, item: Item) -> bool:
    """Some answer area of the item is not a sketch: something to transcribe."""
    return bool(store.db.execute("SELECT 1 FROM crops WHERE question = ? AND part = ? AND NOT sketch LIMIT 1",
                                 (item.question, item.part)).fetchone())


def is_commented(store: Store, copy: int, item: Item) -> bool:
    """A comment box of the answer is filled, or a comment was added to it."""
    args = (copy, item.question, item.part)
    return bool(store.db.execute(
        """SELECT 1 FROM comment_drafts WHERE copy = ? AND question = ? AND part = ? AND text != ''
           UNION SELECT 1 FROM comments WHERE copy = ? AND question = ? AND part = ?""", args + args).fetchone())


def edit_transcription(store: Store, copy: int, item: Item, n: int, text: str) -> None:
    """The corrector's correction of a transcription: the text changes, the model that
    made it stays recorded ("corrector" when there was none)."""
    with store.db:
        store.db.execute("""INSERT INTO transcriptions VALUES (?, ?, ?, ?, ?, 'corrector', '', NULL, ?)
                            ON CONFLICT (copy, question, part, n) DO UPDATE SET text = excluded.text""",
                         (copy, item.question, item.part, n, text, datetime.now().isoformat(timespec="seconds")))
    stats.record(store, "transcription-edited", copy, item, n=n)


def save_transcription(store: Store, copy: int, item: Item, n: int, text: str, model: str,
                       prompt_version: str, seconds: float) -> None:
    with store.db:
        store.db.execute("INSERT OR REPLACE INTO transcriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (copy, item.question, item.part, n, text.strip(), model, prompt_version,
                          round(seconds, 2), datetime.now().isoformat(timespec="seconds")))
