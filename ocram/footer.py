"""The footer of the exam copies PDF ("Copy 17 · page 3/7", ocram/printing.py) read by the local
model, for the pages whose QR code can't be read: a suggestion in the Assign dialog."""

import json
from collections.abc import Callable

import numpy as np

from .align import crop_mm
from .layout import Layout
from .ollama import OllamaError
from .prompts import PROMPTS
from .scanio import read_png
from .store import Store

PROMPT = PROMPTS["footer"]["text"]
SCHEMA = {"type": "object", "properties": {"copy": {"type": "integer"}, "page": {"type": "integer"}},
          "required": ["copy", "page"]}
PAD_MM = 4   # around the footer's box, for a page slightly off after alignment


def has_footer(layout: Layout) -> bool:
    """Exams built since 2026-10-25 have a footer row (older prints: no copy number on it)."""
    return bool(layout.boxes_on(1, "footer"))


def footer_crop(aligned: np.ndarray, layout: Layout) -> np.ndarray:
    """The footer of an aligned page, wide enough for "Copy 117 · page 12/12"."""
    box = layout.boxes_on(1, "footer")[0]
    cx = box.x + box.w / 2
    return crop_mm(aligned, cx - 30, box.y, 60, box.h, pad=PAD_MM)


def parse(raw: str, n_pages: int) -> tuple[int, int] | None:
    """(copy, page) from the model's answer; None if it isn't a page of this exam."""
    try:
        data = json.loads(raw)
        copy, page = int(data["copy"]), int(data["page"])
    except (ValueError, TypeError, KeyError):
        return None
    return (copy, page) if copy >= 1 and 1 <= page <= n_pages else None


def unread(store: Store) -> list:
    """Pages not recognised (aligned, not assigned nor ignored) whose footer wasn't read yet."""
    return store.db.execute("""SELECT id, image FROM pages WHERE copy IS NULL AND aligned = 1
                               AND status = 'flagged' AND assigned IS NULL AND footer IS NULL""").fetchall()


def save_footer(store: Store, page_id: int, found: tuple[int, int] | None) -> None:
    """What the model read, saved with the page ("" if nothing usable)."""
    with store.db:
        store.db.execute("UPDATE pages SET footer = ? WHERE id = ?",
                         (f"{found[0]}/{found[1]}" if found else "", page_id))


def read_footer(store: Store, layout: Layout, page_id: int, ask: Callable[[np.ndarray], str]) -> tuple[int, int] | None:
    """Read one page's footer with `ask(image) -> answer`, and save it."""
    row = store.db.execute("SELECT image FROM pages WHERE id = ?", (page_id,)).fetchone()
    found = parse(ask(footer_crop(read_png(store.work / row["image"]), layout)), layout.n_pages)
    save_footer(store, page_id, found)
    return found


def read_footers(store: Store, layout: Layout, ask: Callable[[np.ndarray], str],
                 log: Callable[[str], None] = print) -> int:
    """Read the footer of every page not recognised (once); returns how many gave a page."""
    found = 0
    for r in unread(store):
        if not (store.work / r["image"]).exists():
            continue
        try:
            found += read_footer(store, layout, r["id"], ask) is not None
        except OllamaError as e:
            log(f"  footer of an unrecognised page not read: {e}")
            break
    return found

