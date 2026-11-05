"""The items of an exam (`Item`), their scores and parameters, and the comment text helpers."""

import textwrap
import json
from dataclasses import dataclass

from ..store import Store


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
