"""The HTML page of a corrected exam for the student (plan/16-html-export.md): one self-contained page,
the questions one after another as light cards, each with an image of the annotated scan.

`question_bands` finds where each question's full-width band is on the pages from the layout file (the
layout has no row for where a question starts: a question's text is above its first box, so the bands
tile the page, each cut just below the question's last box, with the grading crops' margin).
`student_page` renders the bands from the annotated document (`pdfs.build_annotated`, in memory) and
collects the texts; `render_plain` writes the unencrypted page. The browser script and the stylesheet
are files of this package (`page.js`, `page.css`), inlined into the page.
"""

import base64
import html
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pymupdf

from .. import grading as g, mathtext
from ..crops import PAD_MM
from ..items import heading
from ..layout import Layout
from ..store import Store
from .common import PT, _fmt
from .pdfs import bonus_points, build_annotated

BOX_KINDS = ("answer-area", "choice", "multichoice", "text-block")   # what places a question on a page
IDENT_KINDS = ("firstname", "lastname", "identifier")
HEADER_MM = 9.0       # the running header of pages 2 and up, under the corner markers (omr.typ)
BELOW_MM = PAD_MM     # below a question's last box: the crops' margin (their 9 mm would show the next question's title)
SIDE_MM = 3.0        # the bands keep the page's width, less this on each side
NOTE_OPACITY = 0.5   # the white behind an inline comment: half transparent on the page (opaque in the annotated PDF)
NOTE_MM = 15.0        # the room an inline comment takes below its anchor
MARK_MM = 4.0         # ...and a mark
WIDTH_PX = 1200       # the width of a band's image (the page is up to 1100 px wide)
JPEG_QUALITY = 75


@dataclass(frozen=True)
class Band:
    question: str
    page: int
    y0: float   # mm from the top of the page
    y1: float


@lru_cache(maxsize=8)
def _instructions_bottom(pdf: str, after: float) -> float | None:
    """Where the instructions box of page 1 ends (mm), looked for in the proof-reading exam PDF: the frame
    around the "Instructions" label that is below `after` (the identification boxes). None: no PDF, no box."""
    try:
        with pymupdf.open(pdf) as doc:
            page = doc[0]
            frames = [d["rect"] for d in page.get_drawings() if d.get("rect") is not None]
            for label in page.search_for("Instructions"):
                if label.y0 < after * PT or label.y0 > (after + 20) * PT:
                    continue
                around = [r for r in frames if r.contains(label) and r.height > 2 * label.height]
                if around:
                    return max(r.y1 for r in around) / PT
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _limits(layout: Layout, page: int) -> tuple[float, float]:
    """Where the bands of a page may start (under the identification boxes and the instructions box of page 1,
    under the top corner markers of the others) and end (above the footer)."""
    top = 0.0
    ident = layout.boxes_on(page, "firstname") + layout.boxes_on(page, "lastname") + layout.boxes_on(page, "identifier")
    if ident:
        top = max(b.y + b.h for b in ident) + 2.0
        if page == 1:
            below = _instructions_bottom(str(layout.pdf_path()), top)
            top = top if below is None else below + 2.0
    else:   # ...under the running header
        top = max((m.y + m.h for m in layout.boxes_on(page, "marker") if m.y < layout.height / 2), default=0.0) + HEADER_MM
    footer = layout.boxes_on(page, "footer")
    bottom = min((b.y for b in footer), default=layout.height - 15.0) - 1.0
    return top, bottom


def question_bands(layout: Layout, reach: dict[tuple[int, str], float] | None = None) -> list[Band]:
    """The bands of every question, page by page and top to bottom. On a page the first band starts at the top
    of the room for answers, each ends below its question's last box (`BELOW_MM`,
    or `reach`: the lowest point the corrector wrote at on that page, {(page, question): y mm}) but before the
    next question's first box, and the next starts where it ends: the bands tile the page, so every
    mark, comment and handwriting falls in one of them. A question over two pages has a band on each."""
    reach = reach or {}
    bands: list[Band] = []
    for page in range(1, layout.n_pages + 1):
        spans: dict[str, list[float]] = {}
        for b in layout.boxes_on(page):
            if b.kind in BOX_KINDS and b.question:
                lo, hi = spans.setdefault(b.question, [b.y, b.y + b.h])
                spans[b.question] = [min(lo, b.y), max(hi, b.y + b.h)]
        if not spans:
            continue
        order = sorted(spans.items(), key=lambda kv: kv[1][0])
        top, limit = _limits(layout, page)
        start = top
        for n, (question, (first, last)) in enumerate(order):
            end = max(last + BELOW_MM, reach.get((page, question), 0.0))
            end = min(end, order[n + 1][1][0] - 1.0) if n + 1 < len(order) else min(end, limit)
            end = max(end, last)
            if end > start:
                bands.append(Band(question, page, start, end))
                start = end
    return bands


@dataclass
class Card:
    """A question of the page."""
    question: str
    label: str           # "Q3 · Types and casting"
    points: str          # "4 / 6"
    images: list[tuple[bytes, int, int]] = field(default_factory=list)   # (JPEG, width, height in pixels), top to bottom
    comments: list[tuple[int, str]] = field(default_factory=list)       # the numbered comments: (n, text)

    @property
    def alt(self) -> str:
        return f"{self.label}, {self.points} points"


@dataclass
class StudentPage:
    course: str
    title: str
    student: str
    total: str           # "72.5%  (14.5 / 20 points)", with the letter grade if given
    cards: list[Card] = field(default_factory=list)
    math: dict[str, str] = field(default_factory=dict)   # formula → MathML, for the comments' $formulas$

    @property
    def image_bytes(self) -> int:
        return sum(len(img) for c in self.cards for img, _, _ in c.images)


def _reach(store: Store, copy: int, items: list[g.Item]) -> dict[tuple[int, str], float]:
    """The lowest point (mm) on each page where the corrector wrote for a question: marks, comments, handwriting."""
    reach: dict[tuple[int, str], float] = {}

    def note(page, question, y):
        key = (page, question)
        reach[key] = max(reach.get(key, 0.0), y)
    for item in items:
        for m in g.marks_of(store, copy, item):
            ys = [v for v in (m["y"], m["y1"], m["y2"]) if v is not None]
            if ys and m["page"]:
                note(m["page"], item.question, max(ys) + MARK_MM)
        for c in g.comments_of(store, copy, item):
            note(c["page"], item.question, c["y"] + NOTE_MM)
        for h in g.handwriting_of(store, copy, item):
            note(h["page"], item.question, h["y"] + h["h"])
    return reach


def student_page(store: Store, layout: Layout, copy: int, grade_letter: str = "", percent: bool = True,
                 items: list[g.Item] | None = None, comment_pt: float = 8, width_px: int = WIDTH_PX,
                 quality: int = JPEG_QUALITY, line: tuple[str, float] = ("dashed", 0.3)) -> StudentPage:
    """The page of a copy: the summary, a card per question with its band images (the annotated scan
    cut in bands, the letter grade not drawn on them) and the numbered comments as text. `line`: the type
    and thickness of a dragged error mark's line, as in the annotated PDFs."""
    items = items if items is not None else g.items(store)
    score = g.sheet_score(store, copy, items)
    doc = build_annotated(store, layout, copy, items, "", percent, line, comment_pt, NOTE_OPACITY)
    sh = g.sheet(store, copy)
    st = g.student(store, sh["identifier"]) if sh else None
    course, title = heading(layout.path.with_name(layout.path.name.removesuffix(".omr.csv") + ".items.json"))
    split = bonus_points(score, items)   # with bonus questions: the normal and the bonus points told apart
    points = f"{_fmt(score.raw)} / {_fmt(score.total_weight)} points"
    if split:
        total = f"{split} = {score.percent:.1f}%" if percent else split
    else:
        total = f"{score.percent:.1f}%" if percent else points
        if percent:
            total += f"  ({points})"
    if grade_letter:
        total += f"  ·  Grade {grade_letter}"
    page = StudentPage(course, title, f"{st['first_name']} {st['last_name']}" if st else f"Copy {copy}", total)

    number = g.comment_numbers(store, copy)
    by_question: dict[str, list[g.Item]] = {}
    for item in items:
        by_question.setdefault(item.question, []).append(item)
    bands = question_bands(layout, _reach(store, copy, items))
    zoom = width_px / ((layout.width - 2 * SIDE_MM) * PT)
    for question, parts in by_question.items():
        first = parts[0]
        shown = [i for i in parts if score.status[i.key] != "absent"]
        pts = (f"{_fmt(sum(score.items[i.key] for i in shown))} / {_fmt(sum(i.weight for i in shown))}"
               if shown else "–")
        label = f"Q{question}" + (f" · {first.title}" if first.title else "")
        card = Card(question, label + (" (bonus)" if first.bonus else ""), pts)
        for band in (b for b in bands if b.question == question):
            clip = pymupdf.Rect(SIDE_MM * PT, band.y0 * PT, (layout.width - SIDE_MM) * PT, band.y1 * PT)
            pix = doc[band.page - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False)
            card.images.append((pix.tobytes("jpeg", jpg_quality=quality), pix.width, pix.height))
        card.comments = sorted((number[c["id"]], c["text"]) for i in parts for c in g.comments_of(store, copy, i)
                               if c["mode"] == "numbered")
        page.cards.append(card)
    doc.close()
    page.math = mathtext.lookup(store.db, (t for card in page.cards for _, t in card.comments))
    return page


def _asset(name: str) -> str:
    return (Path(__file__).with_name(name)).read_text(encoding="utf-8")


def render_plain(page: StudentPage, images: list[str] | None = None) -> str:
    """The unencrypted page. `images`: where each image comes from, in the order of the cards' images (by
    default a data URI of the JPEG); the browser script draws them on canvases as they scroll into view."""
    esc = html.escape
    n = 0
    cards = []
    for card in page.cards:
        body = []
        for img, w, h in card.images:
            src = images[n] if images else "data:image/jpeg;base64," + base64.b64encode(img).decode("ascii")
            n += 1
            body.append(f'<canvas width="{w}" height="{h}" role="img" aria-label="{esc(card.alt, quote=True)}" '
                        f'data-src="{esc(src, quote=True)}">{esc(card.alt)}</canvas>')
        if not card.images:
            body.append('<p class="none">Nothing to show for this question.</p>')
        if card.comments:
            body.append('<ol class="comments">' + "".join(f'<li value="{k}">{mathtext.html_text(t, page.math)}</li>'
                                                        for k, t in card.comments) + "</ol>")
        cards.append(f'<section class="card"><header><h2>{esc(card.label)}</h2>'
                     f'<span class="points">{esc(card.points)}</span></header>{"".join(body)}</section>')
    course = f"<p class=\"course\">{esc(page.course)}</p>" if page.course else ""
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{esc(page.title or 'Corrected exam')}</title><style>{_asset('page.css')}</style></head><body>"
            f"<main><div class=\"summary\">{course}<h1>{esc(page.title or 'Corrected exam')}</h1>"
            f"<p class=\"student\">{esc(page.student)}</p><p class=\"total\">{esc(page.total)}</p></div>"
            f"{''.join(cards)}</main><script>{_asset('page.js')}</script></body></html>\n")
