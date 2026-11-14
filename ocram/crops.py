"""Answer crops: each answer area of each sheet, saved per item for grading by question.

Files: crops/q<question><part>/c<copy>_<n>.png (n numbers the areas of the
same item, part 1 §1.9). Named by copy, not by student, so they don't change
when an identification changes. The crop rectangle on the page is stored, to
map marks placed on a crop back to the page.
"""

from dataclasses import dataclass

import numpy as np

from .align import crop_mm
from .layout import Layout

PAD_MM = 4.0  # students write outside the box: generous margin...
PAD_Y_SHARE = 0.25  # ...but vertically at most a quarter of the area's height, so that
                    # inline blanks a line apart don't include their neighbours
BOX_MIN_H = 10.0    # an area taller than this is a box of answer lines (or code), not an inline blank...
# the gaps of a fill the gaps: the blank with the white space around it ("Space around" of the editor,
# recorded at build: layout.gap_pad_mm), where the printed words start; a wider margin would take their
# last letters. Above and below: just a little.
GAP_PAD_Y_MM = 1.0
SEPARATE = "separate"   # the label of a separate-sheet note (separate-sheet: true): the item's answer
                        # area, never cut out (answered on another sheet: the manual score only)
BELOW_MM = 9.0     # ...and students go on writing below it, about one more line (first real exam):
                    # the crop takes that line, stopping before the next answer area of the page


@dataclass
class Crop:
    question: str
    part: str
    n: int
    page: int
    x: float
    y: float
    w: float
    h: float
    sketch: bool = False   # a sketch area (#drawing): a drawing, not transcribed

    @property
    def item(self) -> str:
        return f"q{self.question}{self.part}"


def answer_crops(layout: Layout) -> list[Crop]:
    """Crop rectangles of all answer areas, in layout order, clipped to the page."""
    crops: list[Crop] = []
    count: dict[tuple[str, str], int] = {}
    gap_parts = {(b.question, b.part) for b in layout.boxes if b.kind == "text-block"}   # fill the gaps
    for b in layout.boxes:
        if b.kind != "answer-area" or not b.question or b.label == SEPARATE:
            continue
        key = (b.question, b.part)
        count[key] = count.get(key, 0) + 1
        pad_x, pad_y = PAD_MM, min(PAD_MM, PAD_Y_SHARE * b.h)
        if key in gap_parts:
            pad_x, pad_y = layout.gap_pad_mm, GAP_PAD_Y_MM
        below = pad_y
        if b.h > BOX_MIN_H and key not in gap_parts:
            below = BELOW_MM
            nxt = [o.y for o in layout.boxes if o.kind == "answer-area" and o.label != SEPARATE and o.page == b.page and o.y > b.y + b.h
                   and o.x < b.x + b.w and b.x < o.x + o.w]
            if nxt:
                below = max(pad_y, min(below, min(nxt) - (b.y + b.h) - 1.0))
        x0, y0 = max(0.0, b.x - pad_x), max(0.0, b.y - pad_y)
        x1, y1 = min(layout.width, b.x + b.w + pad_x), min(layout.height, b.y + b.h + below)
        crops.append(Crop(b.question, b.part, count[key], b.page, x0, y0, x1 - x0, y1 - y0, b.label == "sketch"))
    return crops


def cut(aligned: np.ndarray, crop: Crop) -> np.ndarray:
    return crop_mm(aligned, crop.x, crop.y, crop.w, crop.h)
