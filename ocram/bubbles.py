"""Multiple choice: bubble reading and automatic error marks (plan/3, Multiple choice).

Each bubble gets two measures, both as darkness added to the blank sheet:
fill (a disc inside the printed outline) and outside (a ring around it, where
a cross-out X extends). Classes: empty, filled, crossed, ambiguous.
"""

from dataclasses import dataclass

import numpy as np

from .layout import Box, Layout
from .reference import ring_ink, square_ink

# geometry (mm), bubbles are 4 mm boxes with a 3.6 mm outline (part 1)
INNER_R = 1.3
RING = (2.4, 3.4)
# squares (4 mm box, 3.6 mm outline): half sides of the filled area and of the outer frame
SQUARE_KINDS = ("multichoice", "cal-square")
SQUARE_INNER = 1.6
SQUARE_FRAME = (2.5, 3.5)   # starts 0.5 mm past the box: a covered square may overshoot that much

# thresholds, on fill/outside relative to the sheet's empty bubbles
FILLED_MIN = 0.40     # fill above this: filled
EMPTY_MAX = 0.12      # fill below this: empty
CROSS_OUTSIDE = 0.035 # ink outside the bubble above this: crossed out (with some ink inside)
CROSS_FILL_MIN = 0.08


@dataclass
class Bubble:
    box: Box
    fill: float
    outside: float
    cls: str = ""

    @property
    def item(self) -> tuple[str, str]:
        return (self.box.question, self.box.part)


def measure(scan: np.ndarray, blank: np.ndarray, box: Box) -> Bubble:
    """Circles are measured with a disc and a ring, squares with a square and a square frame
    (students cover a whole square, corners included, and overshoot its edge a little)."""
    cx, cy = box.center()
    if box.kind in SQUARE_KINDS:
        return Bubble(box, square_ink(scan, blank, cx, cy, 0, SQUARE_INNER), square_ink(scan, blank, cx, cy, *SQUARE_FRAME))
    return Bubble(box, ring_ink(scan, blank, cx, cy, 0, INNER_R), ring_ink(scan, blank, cx, cy, *RING))


def classify(bubbles: list[Bubble], thresholds: dict | None = None) -> None:
    """Classify the bubbles of one sheet, relative to its typical empty bubble (lower
    quartile: most bubbles are empty, but not necessarily more than half).
    `thresholds` (filled_min, empty_max, cross_outside: from the print calibration)
    replace the defaults."""
    if not bubbles:
        return
    t = thresholds or {}
    filled_min, empty_max = t.get("filled_min", FILLED_MIN), t.get("empty_max", EMPTY_MAX)
    cross_outside = t.get("cross_outside", CROSS_OUTSIDE)
    base_fill = float(np.percentile([b.fill for b in bubbles], 25))
    base_out = float(np.percentile([b.outside for b in bubbles], 25))
    for b in bubbles:
        fill, out = b.fill - base_fill, b.outside - base_out
        if out >= cross_outside:
            b.cls = "crossed" if fill >= CROSS_FILL_MIN else "ambiguous"
        elif fill >= filled_min:
            b.cls = "filled"
        elif fill < empty_max:
            b.cls = "empty"
        else:
            b.cls = "ambiguous"


@dataclass
class Mark:
    question: str
    part: str
    page: int
    x: float
    y: float
    kind: str = "X"


def auto_marks(bubbles: list[Bubble]) -> list[Mark]:
    """Error marks for each multiple-choice item of one sheet. None on an item with an unclear
    bubble, or several answers to a one-answer question: the Grading tab warns about those
    (ocram/grading.py, answer_warning)."""
    by_item: dict[tuple[str, str], list[Bubble]] = {}
    for b in bubbles:
        by_item.setdefault(b.item, []).append(b)
    marks: list[Mark] = []
    for (q, p), group in by_item.items():
        mark = lambda b: Mark(q, p, b.box.page, *b.box.center())
        if any(b.cls == "ambiguous" for b in group):
            continue
        filled = [b for b in group if b.cls == "filled"]
        if group[0].box.kind == "choice":
            if len(filled) > 1:
                continue
            elif filled and not filled[0].box.correct:
                marks.append(mark(filled[0]))
            elif not filled:
                marks += [mark(b) for b in group if b.box.correct]
        else:  # mark all that apply: every wrong choice is one error
            marks += [mark(b) for b in group if (b.cls == "filled") != b.box.correct]
    return marks


def read_sheet(pages: dict[int, np.ndarray], blanks: dict[int, np.ndarray], layout: Layout,
               thresholds: dict | None = None) -> list[Bubble]:
    """Measure and classify all bubbles of one sheet (pages: aligned images by page number)."""
    bubbles = [measure(pages[page], blanks[page], box)
               for page in sorted(pages)
               for box in layout.boxes_on(page) if box.kind in ("choice", "multichoice")]
    classify(bubbles, thresholds)
    return bubbles
