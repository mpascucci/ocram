"""What the vision model read in written answers: transcriptions, wrong gaps and progress."""

import re
import unicodedata
from datetime import datetime

from .. import stats
from ..store import Store
from .item_model import Item
from .numbers import same_numbers


def transcription(store: Store, copy: int, item: Item, n: int) -> str | None:
    row = store.db.execute("""SELECT text FROM transcriptions WHERE copy = ? AND question = ? AND part = ?
                              AND n = ?""", (copy, item.question, item.part, n)).fetchone()
    return row["text"] if row else None


LATEX_WORDS = {"leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠", "approx": "≈",
               "times": "×", "cdot": "·", "pm": "±", "to": "→", "rightarrow": "→", "infty": "∞",
               "left": "", "right": "", "text": "", "mathrm": "", "mathbf": "", "mathit": ""}
OPERATORS = "≤≥≠≈±×·=<>+-*/^()→"


def _latex_word(match) -> str:
    """\\leq → ≤, \\alpha → α, \\text → nothing; an unknown command keeps its name."""
    name = match.group(1)
    if name in LATEX_WORDS:
        return LATEX_WORDS[name]
    try:
        return unicodedata.lookup(f"GREEK {'CAPITAL' if name[0].isupper() else 'SMALL'} LETTER {name.upper()}")
    except KeyError:
        return name


def _math_neutral(t: str) -> str:
    """A math answer in one neutral form, whether the solution wrote it in Typst's math (between
    dollars, symbols as characters) or the model transcribed it in LaTeX: no dollars, LaTeX commands
    as their symbol, \\frac{a}{b} as a/b, no braces, no space around operators."""
    t = t.replace("$", "").replace("−", "-")
    t = re.sub(r"\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"\1/\2", t)
    t = re.sub(r"\\[,;:! ]", "", t)
    t = re.sub(r"\\([A-Za-z]+)", _latex_word, t)
    t = t.replace("<=", "≤").replace(">=", "≥").replace("{", "").replace("}", "")
    return re.sub(rf"\s*([{re.escape(OPERATORS)}])\s*", r"\1", t)


def _same_answer(a: str, b: str, loose_numbers: bool = False, fewer_digits: bool = False) -> bool:
    """Two short answers compared ignoring case, accents, spacing and final punctuation, and the
    backticks of an answer written as code (`3`: the solutions keep them, transcriptions don't);
    a math answer in LaTeX equals the same one in Typst's math (_math_neutral). `loose_numbers`:
    also equal when their numbers are the same value (more digits must round to the solution `b`)
    (numbers.py); `fewer_digits`: and when the answer is the solution correctly rounded to fewer digits."""
    def neutral(t: str) -> str:
        t = t.strip()
        if len(t) > 1 and t[0] == t[-1] == "`":
            t = t[1:-1]
        t = unicodedata.normalize("NFKD", _math_neutral(t)).casefold()   # NFKD first: 𝑃 is no lower case
        return " ".join("".join(ch for ch in t if not unicodedata.combining(ch)).split())

    def norm(t: str) -> str:
        return neutral(t).strip(" .,;:!")
    if norm(a) == norm(b):
        return True
    # a number's own leading point (.5) must survive: only the end is stripped
    return loose_numbers and same_numbers(neutral(b).rstrip(" .,;:!"), neutral(a).rstrip(" .,;:!"), fewer_digits)


def wrong_gaps(store: Store, copy: int, item: Item, gaps: list[int], loose_numbers: bool = False,
               fewer_digits: bool = False) -> set[int]:
    """The gaps (by number) whose transcription is empty or differs from the solution: a visual help
    for the corrector only, never a mark. A gap not transcribed yet is not judged. `loose_numbers`,
    `fewer_digits`: the app settings of those names (numbers compared on value, numbers.py)."""
    wrong = set()
    reviewed = {r["n"] for r in store.db.execute(
        "SELECT n FROM gap_reviews WHERE copy = ? AND question = ? AND part = ?", (copy, item.question, item.part))}
    for n in gaps:
        if n in reviewed:   # the corrector dealt with it (review_gap): no zigzag, whatever is transcribed later
            continue
        text = transcription(store, copy, item, n)
        solution = item.areas[n - 1][1] if n <= len(item.areas) else ""
        if text is not None and solution and not _same_answer(text, solution, loose_numbers, fewer_digits):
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
