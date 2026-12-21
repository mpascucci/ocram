"""How an answer is shown on the Grading page and read by the model jobs: the images (`View`) of an answer's
areas, the gaps' text block, and the crops' padding."""

from dataclasses import dataclass, field, replace
from pathlib import Path

from .. import grading as g
from ..align import PX_PER_MM, crop_mm
from ..scanio import read_png, write_png
from .app import CTX, db, LINE_GAP_MM


# an answer is shown with half a line of the page more above and below its crop: room for the
# handwriting, and what the student wrote past it (display only: the model gets the crop)
SHOWN_PAD_MM = LINE_GAP_MM / 2


@dataclass
class View:
    """An image shown for an answer: an answer crop, or the bubbles of a multiple-choice item."""
    image: Path
    page: int
    x: float
    y: float
    w: float
    h: float
    n: int  # answer area number (0 for bubbles)
    sketch: bool = False   # a sketch area: a drawing, commented from its image, not transcribed
    # what is shown: `shown`, the page from `sy` to `sy + sh` mm (the crop and SHOWN_PAD_MM above and
    # below it); by default the image itself. `image` is still what the model gets
    shown: Path | None = None
    sy: float | None = None
    sh: float | None = None
    # a fill the gaps: the view is its whole text block (n = 1: its comment box), `gaps` the
    # crops of its gaps (what the model transcribes, one by one)
    gaps: list["View"] = field(default_factory=list)
    wrong: set[int] = field(default_factory=set)   # the gaps shown with a zigzag (g.wrong_gaps): a visual help
    ticked: set[int] = field(default_factory=set)   # the gaps shown with a green tick instead (g.gap_ticks)

    def __post_init__(self) -> None:
        if self.shown is None:
            self.shown, self.sy, self.sh = self.image, self.y, self.h

    def to_page(self, px: float, py: float) -> tuple[float, float]:
        return self.x + px / PX_PER_MM, self.sy + py / PX_PER_MM

    def to_px(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.x) * PX_PER_MM, (y - self.sy) * PX_PER_MM

    def bounds(self) -> tuple[float, float, float, float]:
        """The part of the page shown: left, top, right, bottom (mm)."""
        return self.x, self.sy, self.x + self.w, self.sy + self.sh


MC_X_MM = 18.0       # the bubbles of a multiple choice are shown across the page, from this margin...
MC_PAD_X_MM = 4.0    # ...or this far from the outermost bubble, if that is closer to the page's edge
BLOCK_PAD_MM = 3.0  # around a fill the gaps' text block: what students write past it


def text_block(item: g.Item):
    """The text block of a fill the gaps (layout kind text-block), or None."""
    return next((b for b in CTX.layout.boxes if b.kind == "text-block"
                 and (b.question, b.part) == (item.question, item.part)), None)


def gaps_view(store, copy: int, item: g.Item, crops: list) -> View | None:
    """A fill the gaps: one view of its whole text block (printed text and handwriting), cut
    from the aligned page once (made again if the page image is newer), with its gap crops."""
    block = text_block(item)
    aligned = g.page_image(store, copy, block.page)
    if aligned is None or not Path(aligned).exists():
        return None
    x0, y0 = max(0.0, block.x - BLOCK_PAD_MM), max(0.0, block.y - BLOCK_PAD_MM)
    x1 = min(CTX.layout.width, block.x + block.w + BLOCK_PAD_MM)
    y1 = min(CTX.layout.height, block.y + block.h + BLOCK_PAD_MM)
    path = CTX.work / "gui" / "gaps" / f"q{item.key}" / f"c{copy:03d}.png"
    if not path.exists() or path.stat().st_mtime < Path(aligned).stat().st_mtime:
        write_png(path, crop_mm(read_png(aligned), x0, y0, x1 - x0, y1 - y0))
    gaps = [View(CTX.work / c["image"], c["page"], c["x"], c["y"], c["w"], c["h"], c["n"]) for c in crops]
    wrong = g.wrong_gaps(store, copy, item, [gap.n for gap in gaps], CTX.settings["loose_numbers"],
                         CTX.settings["numbers_fewer_digits"])
    return shown_taller(store, View(path, block.page, x0, y0, x1 - x0, y1 - y0, 1, gaps=gaps, wrong=wrong,
                                  ticked=g.gap_ticks(store, copy, item)),
                        copy, item)


def views_of(copy: int, item: g.Item) -> list[View]:
    store = db()
    crops = g.crops_of(store, copy, item)
    if crops and text_block(item) is not None:
        view = gaps_view(store, copy, item, crops)
        return [view] if view else []
    views = [shown_taller(store, View(CTX.work / c["image"], c["page"], c["x"], c["y"], c["w"], c["h"], c["n"],
                                      bool(c["sketch"])), copy, item)
             for c in g.crops_of(store, copy, item)]
    if views:
        return views
    bubbles = store.db.execute("SELECT * FROM bubbles WHERE copy = ? AND question = ? AND part = ?",
                               (copy, item.question, item.part)).fetchall()
    if not bubbles:
        return []
    page = bubbles[0]["page"]
    # the page's margins, but never closer than MC_PAD_X_MM to a bubble (an unindented question's first bubble is at 17.5 mm)
    x0 = max(0.0, min(MC_X_MM, min(b["x"] for b in bubbles) - MC_PAD_X_MM))
    y0 = min(b["y"] for b in bubbles) - 5
    x1 = min(CTX.layout.width, max(CTX.layout.width - MC_X_MM, max(b["x"] + b["w"] for b in bubbles) + MC_PAD_X_MM))
    y1 = max(b["y"] + b["h"] for b in bubbles) + 4
    path = CTX.work / "gui" / "mc" / f"q{item.key}" / f"c{copy:03d}.png"
    if not path.exists():
        aligned = g.page_image(store, copy, page)
        if aligned is None:
            return []
        write_png(path, crop_mm(read_png(aligned), x0, y0, x1 - x0, y1 - y0))
    return [shown_taller(store, View(path, page, x0, y0, x1 - x0, y1 - y0, 0), copy, item)]


def shown_taller(store, view: View, copy: int, item: g.Item, always: bool = False) -> View:
    """The crop (or the bubbles of a multiple choice) with SHOWN_PAD_MM of the page above and below (within the page), cut from the
    aligned page once (made again if the page image is newer); the crop alone without it, or with
    the footer's switch Larger crops off (settings shown_pad), unless `always` (the handwriting dialog)."""
    aligned = g.page_image(store, copy, view.page)
    if not (always or CTX.settings["shown_pad"]) or aligned is None or not Path(aligned).exists():
        return view
    sy = max(0.0, view.y - SHOWN_PAD_MM)
    sh = min(CTX.layout.height, view.y + view.h + SHOWN_PAD_MM) - sy
    path = CTX.work / "gui" / "shown" / f"q{item.key}" / f"c{copy:03d}-{view.n}.png"
    if not path.exists() or path.stat().st_mtime < Path(aligned).stat().st_mtime:
        write_png(path, crop_mm(read_png(aligned), view.x, sy, view.w, sh))
    return replace(view, shown=path, sy=sy, sh=sh)


def row_mode(it: g.Item, views: list) -> bool:
    """A list of blanks (e.g. one per line of an enumerate): prompt | answer | solution on one row."""
    return len(it.areas) > 1 and [v.n for v in views] == list(range(1, len(it.areas) + 1))


def page_mode(it: g.Item, views: list) -> bool:
    """An item made of answer pages (`pages:` of an open question): several areas, each on a page of its own
    and about as tall as the page; also one such area alone (an essay of one page: its transcription and
    comment panel beside the page; not a drawing). Grading shows one page at a time, the comment on the last."""
    if CTX.layout is None or not views or any(v.h < 0.5 * CTX.layout.height for v in views):
        return False
    if len(views) == 1:
        return len(it.areas) == 1 and views[0].n == 1 and not views[0].sketch
    return row_mode(it, views) and len({v.page for v in views}) == len(views)


def gaps_answer(copy: int, it: g.Item, view: View) -> str:
    """A fill the gaps' answer for the comment model: one line per gap, its transcription."""
    store = db()
    return "\n".join(f"gap {gap.n}: {g.transcription(store, copy, it, gap.n) or '(empty)'}"
                     for gap in view.gaps)
