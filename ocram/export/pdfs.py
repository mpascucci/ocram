"""The annotated PDF of a sheet: marks, scores in the margin, comments and the feedback sheet."""

import math
import cv2
import pymupdf
from pathlib import Path

from .. import grading as g
from ..layout import Layout
from ..scanio import read_png
from ..store import Store
from .common import BLUE, PT, RED, _fmt


def _anchor(layout: Layout, item: g.Item):
    """Where an item's score goes: next to its first answer area or bubble."""
    for b in layout.boxes:
        if (b.question, b.part) == (item.question, item.part) and b.kind in ("answer-area", "choice", "multichoice"):
            return b
    return None


def _draw_mark(page: pymupdf.Page, kind: str, x: float, y: float, color=RED, segment=None,
               line: tuple[str, float] = ("dashed", 0.3)) -> None:
    """A mark at (x, y); `segment` (x1, y1, x2, y2, in mm): the line of a dragged mark, `line` its type
    (dashed, continuous or wave) and thickness (mm)."""
    px, py = x * PT, y * PT
    if segment is not None and None not in segment:
        style, width = line
        x1, y1, x2, y2 = (v * PT for v in segment)
        w = width * PT
        if style == "wave":
            page.draw_polyline(g.wave_points(x1, y1, x2, y2, 2 * w, 16 * w), color=color, width=w)
        else:
            page.draw_line((x1, y1), (x2, y2), color=color, width=w,
                           dashes=f"[{10 * w:.2f} {7 * w:.2f}] 0" if style == "dashed" else None)
    if kind == "X":
        d = 1.8 * PT
        for s in (1, -1):
            page.draw_line((px - d, py - s * d), (px + d, py + s * d), color=color, width=1.6)
    elif kind == "~":
        page.insert_text((px - 2.4 * PT, py + 2.2 * PT), "~", fontsize=22, fontname="hebo", color=color)


LINE_GAP_MM = 9   # omr.typ's line-gap


def _draw_zero(doc: pymupdf.Document, layout: Layout, item: g.Item) -> None:
    """0 points: a written answer area of one line struck through, of several lines (answer pages
    too) crossed out like a sketch; multiple choice: only "0 points" written in the margin, left
    of the score."""
    for b in layout.boxes:
        if (b.question, b.part) != (item.question, item.part):
            continue
        page = doc[b.page - 1]
        if b.kind == "answer-area":
            if b.label == "sketch" or round(b.h / LINE_GAP_MM) > 1:   # a sketch, or several lines: crossed out
                for y0, y1 in ((b.y, b.y + b.h), (b.y + b.h, b.y)):
                    page.draw_line((b.x * PT, y0 * PT), ((b.x + b.w) * PT, y1 * PT), color=RED, width=1.4)
            else:   # one line: struck through
                y = (b.y + b.h / 2) * PT
                page.draw_line((b.x * PT, y), ((b.x + b.w) * PT, y), color=RED, width=1.4)
    box = _anchor(layout, item)
    if box is not None and box.kind in ("choice", "multichoice"):
        rect = pymupdf.Rect((layout.body_right - 27) * PT, (box.y - 1) * PT, layout.body_right * PT, (box.y + 5) * PT)
        doc[box.page - 1].insert_textbox(rect, "0 points", fontsize=8, fontname="hebo", color=RED,
                                         align=pymupdf.TEXT_ALIGN_RIGHT)


def _note_rect(layout: Layout, x: float, y: float, text: str, pt: float = 8) -> pymupdf.Rect:
    """The box of an inline comment in `pt` points (the box was sized for 8 pt: 1.55 mm a character, 3.6 mm a line)."""
    k = pt / 8
    width = min(70.0, max(30.0, layout.width - 12 - x))
    x = min(x, layout.width - 12 - width)
    chars_per_line = width / (1.55 * k)
    lines = sum(max(1, math.ceil(len(line) / chars_per_line)) for line in text.split("\n"))
    height = lines * 3.6 * k + 2.5
    y = min(y, layout.height - 22 - height)
    return pymupdf.Rect(x * PT, y * PT, (x + width) * PT, (y + height) * PT)


NOTE_PAD = 1.5   # points of room around an inline comment's text
SCORE_PAD = 1.5  # and around an item's score in the right margin
SCORE_SAFE_MM = 8.0   # an item's score ends at least this far from the paper's edge (printers leave 4-6 mm blank)
SCORE_INTO_BODY_MM = 8.0   # a long score ("12.5/12.5") may reach this far left over the answer, at full size
SCORE_BG_OPACITY = 0.5     # its white background: the answer stays visible under it


def _tight_note_rect(layout: Layout, x: float, y: float, text: str, pt: float = 8) -> pymupdf.Rect:
    """The box of an inline comment shrunk to its text: the words wrapped as the box of `_note_rect` would, then
    the longest line's width and the lines' height (plus `NOTE_PAD` around), so a background behind it covers
    nothing but the text."""
    box = _note_rect(layout, x, y, text, pt)
    limit = box.width - 2 * NOTE_PAD
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split(" "):
            trial = f"{line} {word}" if line else word
            if line and pymupdf.get_text_length(trial, fontname="helv", fontsize=pt) > limit:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    longest = max(pymupdf.get_text_length(line, fontname="helv", fontsize=pt) for line in lines)
    return pymupdf.Rect(box.x0, box.y0, min(box.x1, box.x0 + longest + 2 * NOTE_PAD + 1),
                        min(box.y1, box.y0 + len(lines) * pt * 1.25 + 2 * NOTE_PAD))


def bonus_points(score: g.SheetScore, items: list[g.Item] | None) -> str:
    """The points told apart when the exam has bonus questions (not absent): "12 / 14 points and 3 / 3 bonus. Total
    score = 15 / 14" (the normal points over the total weight, the bonus over the bonus weight, then both over the
    total weight); "" without bonus questions."""
    bonus = [i for i in items or [] if i.bonus and score.status.get(i.key) != "absent"]
    if not bonus:
        return ""
    got, out_of = sum(score.items[i.key] for i in bonus), sum(i.weight for i in bonus)
    total = _fmt(score.total_weight)
    return (f"{_fmt(score.raw - got)} / {total} points and {_fmt(got)} / {_fmt(out_of)} bonus. "
            f"Total score = {_fmt(score.raw)} / {total}")


def score_line(score: g.SheetScore, grade_letter: str = "", percent: bool = True,
               items: list[g.Item] | None = None) -> str:
    """The total of an annotated PDF: "Score: 72.5%  Grade: B  (14.5 / 20 points)", without the
    percent "Score: 14.5 / 20 points  Grade: B"; the grade only if given. With bonus questions (`items`):
    "12 / 14 points and 3 / 3 bonus. Total score = 15 / 14 = 107.1%  Grade: B"."""
    grade = f"  Grade: {grade_letter}" if grade_letter else ""
    split = bonus_points(score, items)
    if split:
        return f"{split} = {score.percent:.1f}%{grade}" if percent else f"{split}{grade}"
    points = f"{_fmt(score.raw)} / {_fmt(score.total_weight)} points"
    return f"Score: {score.percent:.1f}%{grade}  ({points})" if percent else f"Score: {points}{grade}"


def annotated_pdf(store: Store, layout: Layout, copy: int, out: Path, items: list[g.Item] | None = None,
                  grade_letter: str = "", percent: bool = True, line: tuple[str, float] = ("dashed", 0.3),
                  comment_pt: float = 8) -> None:
    """The annotated document of `build_annotated`, saved as a PDF at `out`."""
    doc = build_annotated(store, layout, copy, items, grade_letter, percent, line, comment_pt)
    doc.save(out, garbage=3, deflate=True)


def build_annotated(store: Store, layout: Layout, copy: int, items: list[g.Item] | None = None,
                    grade_letter: str = "", percent: bool = True, line: tuple[str, float] = ("dashed", 0.3),
                    comment_pt: float = 8, note_opacity: float = 1.0) -> pymupdf.Document:
    """The scanned pages with the handwriting and the marks, the points of each item, the total (with the
    percent if `percent`, and the letter grade, if given) and the comments, as a document not yet saved."""
    items = items if items is not None else g.items(store)
    score = g.sheet_score(store, copy, items)
    total = score_line(score, grade_letter, percent, items)
    images = store.page_images()
    doc = pymupdf.open()
    for n in range(1, layout.n_pages + 1):
        page = doc.new_page(width=layout.width * PT, height=layout.height * PT)
        if (copy, n) in images:
            ok, jpg = cv2.imencode(".jpg", read_png(images[(copy, n)]), [cv2.IMWRITE_JPEG_QUALITY, 80])
            page.insert_image(page.rect, stream=jpg.tobytes())
        else:
            page.insert_text((25 * PT, 40 * PT), f"Page {n} was not scanned.", fontsize=14, color=RED)

    # handwriting, under the marks
    for h in g.handwriting_of(store, copy):
        if (h["question"], h["part"]) not in {(i.question, i.part) for i in items}:
            continue
        doc[h["page"] - 1].insert_image(pymupdf.Rect(h["x"] * PT, h["y"] * PT, (h["x"] + h["w"]) * PT,
                                                     (h["y"] + h["h"]) * PT), stream=h["png"])

    # marks
    for item in items:
        manual = g.manual_score(store, copy, item) is not None   # its marks in blue (not counted), no 0 points
        for m in g.marks_of(store, copy, item):
            if m["kind"] == g.ZERO:   # over the whole answer, not where the mark is
                if not manual:
                    _draw_zero(doc, layout, item)
            else:
                _draw_mark(doc[m["page"] - 1], m["kind"], m["x"], m["y"], BLUE if manual else RED,
                           (m["x1"], m["y1"], m["x2"], m["y2"]), line)

    # item scores in the right margin
    for item in items:
        if score.status[item.key] == "absent":
            continue
        box = _anchor(layout, item)
        if box is None:
            continue
        text = f"{_fmt(score.items[item.key])}/{_fmt(item.weight)}"
        page = doc[box.page - 1]
        # right-aligned where it prints: at most 12 mm outside the body's edge and never nearer the paper's edge
        # than SCORE_SAFE_MM; a long score ("12.5/12.5") keeps its size and grows leftwards over the answer, up to
        # SCORE_INTO_BODY_MM (rarely written there; the background keeps it readable), smaller only beyond that
        right = min(layout.body_right + 12, layout.width - SCORE_SAFE_MM) * PT
        room = right - (layout.body_right - SCORE_INTO_BODY_MM) * PT
        size = 8.0
        width = pymupdf.get_text_length(text, fontname="hebo", fontsize=size)
        if width > room:
            size = max(5.5, size * room / width)
            width = pymupdf.get_text_length(text, fontname="hebo", fontsize=size)
        rect = pymupdf.Rect(right - width - 4, (box.y - 1) * PT, right, (box.y + 5) * PT)
        # a half-transparent white background just as big as the text, so that the scan's marks behind it don't
        # blur it, while the answer under a long score still shows
        page.draw_rect(pymupdf.Rect(right - width - SCORE_PAD, rect.y0 - 0.5, right + SCORE_PAD,
                                    rect.y0 + size * 1.2 + SCORE_PAD), color=None, fill=(1, 1, 1),
                       fill_opacity=SCORE_BG_OPACITY)
        page.insert_textbox(rect, text, fontsize=size, fontname="hebo", color=RED, align=pymupdf.TEXT_ALIGN_RIGHT)

    # total on page 1, between the two top markers (printable; page 1 has no running header),
    # smaller if it doesn't fit there
    marks = layout.markers(1)
    left, right = marks[0].x + marks[0].w + 3, marks[1].x - 3
    size = min(10.0, 10 * (right - left) * PT / pymupdf.get_text_length(total, fontname="hebo", fontsize=10))
    doc[0].insert_text((left * PT, (marks[0].y + marks[0].h / 2) * PT + size * 0.35), total,
                       fontsize=size, fontname="hebo", color=RED)

    # comments: inline as annotations, numbered as [n] + feedback sheet (one sequence in the copy,
    # in the order they appear on the pages)
    numbered: list[tuple[int, g.Item, str]] = []
    by_item = {(i.question, i.part): i for i in items}
    number = g.comment_numbers(store, copy)
    for c in g.comments_of(store, copy):
        page = doc[c["page"] - 1]
        if c["mode"] == "numbered":
            numbered.append((number[c["id"]], by_item.get((c["question"], c["part"])), c["text"]))
            page.insert_text((c["x"] * PT, c["y"] * PT), f"[{number[c['id']]}]", fontsize=10, fontname="hebo", color=RED)
        else:
            rect = _tight_note_rect(layout, c["x"], c["y"], c["text"], comment_pt)
            # a white background exactly as big as the text (a drawn rectangle: it can be made transparent)
            page.draw_rect(rect, color=None, fill=(1, 1, 1), fill_opacity=note_opacity)
            annot = page.add_freetext_annot(rect, c["text"], fontsize=comment_pt, fontname="helv", text_color=RED,
                                            fill_color=None, border_width=0)
            annot.set_flags(pymupdf.PDF_ANNOT_IS_PRINT)
            annot.update()

    if numbered:
        _feedback_sheet(doc, layout, store, copy, numbered, total)
    return doc


def _feedback_sheet(doc, layout: Layout, store: Store, copy: int, numbered: list[tuple[int, g.Item, str]],
                    total: str) -> None:
    sh = g.sheet(store, copy)
    st = g.student(store, sh["identifier"]) if sh else None
    page = doc.new_page(width=layout.width * PT, height=layout.height * PT)
    y = 25.0
    title = f"Feedback  {st['first_name']} {st['last_name']}" if st else f"Feedback  copy {copy}"
    page.insert_text((22 * PT, y * PT), title, fontsize=15, fontname="hebo")
    y += 6
    page.insert_text((22 * PT, y * PT), total, fontsize=10, fontname="helv")
    y += 10
    # the comments in their order on the pages, as numbered there: easy to find
    for n, _, text in numbered:
        line = f"[{n}]  {text}"
        height = 5.0 * max(1, math.ceil(len(line) / 95)) + 1
        if y + height > layout.height - 20:
            page = doc.new_page(width=layout.width * PT, height=layout.height * PT)
            y = 25.0
        rect = pymupdf.Rect(22 * PT, (y - 4) * PT, (layout.width - 22) * PT, (y - 4 + height + 2) * PT)
        page.insert_textbox(rect, line, fontsize=10, fontname="helv", color=RED)
        y += height
