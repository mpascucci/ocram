"""Bookmarked answers: the ones the corrector marks in Grading to find again (the bookmarks PDF of Export)."""

from ..store import Store
from .item_model import Item


def is_bookmarked(store: Store, copy: int, item: Item) -> bool:
    return store.db.execute("SELECT 1 FROM bookmarks WHERE copy = ? AND question = ? AND part = ?",
                            (copy, item.question, item.part)).fetchone() is not None


def set_bookmark(store: Store, copy: int, item: Item, on: bool) -> None:
    with store.db:
        if on:
            store.db.execute("INSERT OR IGNORE INTO bookmarks (copy, question, part) VALUES (?, ?, ?)",
                             (copy, item.question, item.part))
        else:
            store.db.execute("DELETE FROM bookmarks WHERE copy = ? AND question = ? AND part = ?",
                             (copy, item.question, item.part))


def bookmarked(store: Store) -> list[tuple[int, str, str]]:
    """Every bookmarked answer: (copy, question, part), by copy."""
    return [(r["copy"], r["question"], r["part"]) for r in store.db.execute(
        "SELECT copy, question, part FROM bookmarks ORDER BY copy, question, part")]
