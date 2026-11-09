"""What the vision model read in written answers: transcriptions, wrong gaps and progress."""

import unicodedata
from datetime import datetime

from .. import stats
from ..store import Store
from .item_model import Item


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
    reviewed = {r["n"] for r in store.db.execute(
        "SELECT n FROM gap_reviews WHERE copy = ? AND question = ? AND part = ?", (copy, item.question, item.part))}
    for n in gaps:
        if n in reviewed:   # the corrector dealt with it (review_gap): no zigzag, whatever is transcribed later
            continue
        text = transcription(store, copy, item, n)
        solution = item.areas[n - 1][1] if n <= len(item.areas) else ""
        if text is not None and solution and not _same_answer(text, solution):
            wrong.add(n)
    return wrong


def review_gap(store: Store, copy: int, item: Item, n: int, mark_id: int | None = None) -> None:
    """The corrector dealt with a gap's blue zigzag: it is not shown again. `mark_id`: the mark placed
    for it (delete_mark then brings the zigzag back); None when the line was only removed."""
    with store.db:
        store.db.execute("INSERT OR IGNORE INTO gap_reviews VALUES (?, ?, ?, ?, ?)",
                         (copy, item.question, item.part, n, mark_id))


def gap_ticks(store: Store, copy: int, item: Item) -> set[int]:
    """The gaps (by number) the corrector ticked in the blue-line bar: a green tick on screen in place of the
    zigzag (never printed, never counted), until it is erased."""
    return {r["n"] for r in store.db.execute(
        "SELECT n FROM gap_reviews WHERE copy = ? AND question = ? AND part = ? AND mark_id IS NULL",
        (copy, item.question, item.part))}


def unreview_gap(store: Store, copy: int, item: Item, n: int) -> None:
    """A gap's tick erased: its blue zigzag comes back (if the transcription still differs)."""
    with store.db:
        store.db.execute("DELETE FROM gap_reviews WHERE copy = ? AND question = ? AND part = ? AND n = ?",
                         (copy, item.question, item.part, n))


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
