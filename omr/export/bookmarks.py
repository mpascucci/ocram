"""The bookmarks PDF: the answers bookmarked in Grading, question by question, each under the student's name.

A working document for the corrector (to compare, discuss or reconsider answers), not a result for the
students: it is not part of the export fingerprint (`EXPORTED`). An answer is shown as the band of its question
cut from the annotated scan (`html.question_bands`), so the marks and comments the corrector wrote are on it.
"""

from collections.abc import Callable
from pathlib import Path

import pymupdf

from .. import grading as g
from ..layout import Layout
from ..store import Store
from .common import PT
from .html import SIDE_MM, _reach, question_bands
from .pdfs import build_annotated

BOOKMARKS_PDF = "bookmarked_answers.pdf"
MARGIN_MM = 12.0
ZOOM = 2.0           # the bands are rendered at 144 dpi
HEAD_PT = 16.0       # room of a question's heading
NAME_PT = 13.0       # room of a student's line


def bookmarks_pdf(store: Store, layout: Layout, out: Path, items: list[g.Item] | None = None,
                  line: tuple[str, float] = ("dashed", 0.3), comment_pt: float = 8,
                  progress: Callable[[int, int, str], None] | None = None) -> int:
    """Write the PDF at `out`; the number of answers in it (0: nothing bookmarked, no file written)."""
    items = items if items is not None else g.items(store)
    wanted: dict[str, set[int]] = {}   # question → copies with a bookmarked answer of it
    for copy, question, _ in g.bookmarked(store):
        wanted.setdefault(question, set()).add(copy)
    if not wanted:
        return 0
    copies = sorted({c for cs in wanted.values() for c in cs})
    shots: dict[tuple[str, int], list[tuple[bytes, int, int]]] = {}
    for n, copy in enumerate(copies):
        if progress:
            progress(n, len(copies) + 1, f"Copy {copy}")
        doc = build_annotated(store, layout, copy, items, "", True, line, comment_pt)
        bands = question_bands(layout, _reach(store, copy, items))
        for question, cs in wanted.items():
            if copy not in cs:
                continue
            for band in (b for b in bands if b.question == question):
                clip = pymupdf.Rect(SIDE_MM * PT, band.y0 * PT, (layout.width - SIDE_MM) * PT, band.y1 * PT)
                pix = doc[band.page - 1].get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), clip=clip, alpha=False)
                shots.setdefault((question, copy), []).append((pix.tobytes("jpeg", jpg_quality=80), pix.width, pix.height))
        doc.close()

    if progress:
        progress(len(copies), len(copies) + 1, "Writing the PDF")
    width, height, margin = layout.width * PT, layout.height * PT, MARGIN_MM * PT
    text_w = width - 2 * margin
    first = {i.question: i for i in items}   # the title of a question
    out_doc = pymupdf.open()
    state = {"page": None, "y": 0.0}

    def room(need: float) -> pymupdf.Page:
        """The page to write on, a new one if `need` points don't fit below the cursor."""
        if state["page"] is None or state["y"] + need > height - margin:
            state["page"] = out_doc.new_page(width=width, height=height)
            state["y"] = margin
        return state["page"]

    total = 0
    for question in dict.fromkeys(i.question for i in items):
        if question not in wanted:
            continue
        title = first[question].title
        room(HEAD_PT + NAME_PT + 60).insert_text((margin, state["y"] + 12), f"Q{question}" + (f" · {title}" if title else ""),
                                                 fontsize=14, fontname="hebo")
        state["y"] += HEAD_PT + 4
        for copy in sorted(wanted[question]):
            sh = g.sheet(store, copy)
            who = g.student(store, sh["identifier"]) if sh and sh["identifier"] else None
            name = f"{who['first_name']} {who['last_name']}" if who else "Student not identified"
            room(NAME_PT + 60).insert_text((margin, state["y"] + 10), f"{name}  ·  copy {copy}", fontsize=10.5,
                                           fontname="hebo")
            state["y"] += NAME_PT
            for jpeg, w, h in shots.get((question, copy), []):
                scale = min(text_w / w, (height - 2 * margin) / h)   # as wide as the text, never taller than a page
                dw, dh = w * scale, h * scale
                page = room(dh)
                page.insert_image(pymupdf.Rect(margin, state["y"], margin + dw, state["y"] + dh), stream=jpeg)
                page.draw_rect(pymupdf.Rect(margin, state["y"], margin + dw, state["y"] + dh), color=(0.8, 0.8, 0.8), width=0.5)
                state["y"] += dh + 4
            state["y"] += 8
            total += 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out_doc.save(out, garbage=3, deflate=True)
    out_doc.close()
    if progress:
        progress(len(copies) + 1, len(copies) + 1, "Done")
    return total
