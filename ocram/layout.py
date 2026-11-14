"""The layout file written by the student build: ``<exam>.omr.csv``.

Positions are in mm from the top-left corner of the page (see
plan/1-exam-layout.md for the columns and row kinds).
"""

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

from .qrcodes import parse_code

MM_PER_INCH = 25.4


@dataclass(frozen=True)
class Box:
    page: int
    question: str
    part: str
    kind: str
    label: str
    x: float
    y: float
    w: float
    h: float
    correct: bool = False

    def corners(self) -> list[tuple[float, float]]:
        """Top-left, top-right, bottom-right, bottom-left (mm)."""
        return [(self.x, self.y), (self.x + self.w, self.y),
                (self.x + self.w, self.y + self.h), (self.x, self.y + self.h)]

    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)


@dataclass(frozen=True)
class Grading:
    question: str
    part: str
    error_budget: float
    weight: float
    bonus: bool


@dataclass
class Layout:
    path: Path
    exam: str
    version: str
    width: float   # page size (mm)
    height: float
    n_pages: int
    boxes: list[Box]
    grading: list[Grading]
    legacy_qr: bool = False   # QR codes in the older format (<exam>|v1|p3: ocram/qrcodes.py)
    _gap_pad_mm: float | None = field(default=None, repr=False, compare=False)

    @property
    def gap_pad_mm(self) -> float:
        """The white space before and after each gap of a fill the gaps, as the exam was built
        (the items file next to the layout file; 0 if it doesn't say)."""
        if self._gap_pad_mm is None:
            items = self.path.with_name(self.path.name.removesuffix(".omr.csv") + ".items.json")
            try:
                self._gap_pad_mm = float(json.loads(items.read_text(encoding="utf-8")).get("gap_pad_mm", 0))
            except (OSError, ValueError, TypeError):
                self._gap_pad_mm = 0.0
        return self._gap_pad_mm

    @gap_pad_mm.setter
    def gap_pad_mm(self, value: float) -> None:
        self._gap_pad_mm = value

    def boxes_on(self, page: int, kind: str | None = None) -> list[Box]:
        return [b for b in self.boxes if b.page == page and (kind is None or b.kind == kind)]

    @property
    def body_right(self) -> float:
        """The right edge (mm) of the exam's body: the identifier line's, which runs to the end of the line; the
        style's old margin (23 mm) in a layout without one. The margin differs between exams made at different
        times, so it is read here, not assumed."""
        line = self.boxes_on(1, "identifier")
        return line[0].x + line[0].w if line else self.width - 23.0

    def markers(self, page: int = 1) -> dict[int, Box]:
        """Corner markers by ArUco ID. They are the same on every page."""
        return {int(b.label): b for b in self.boxes_on(page, "marker")}

    def qr_box(self, page: int = 1) -> Box:
        return self.boxes_on(page, "qr")[0]

    def pdf_path(self) -> Path:
        """The proof-reading exam PDF built together with this layout file: next to it, or in the exam
        folder when the layout file is in its build/ (the PDF is moved there after the build)."""
        pdf = self.path.with_name(self.path.name.removesuffix(".omr.csv") + ".pdf")
        if not pdf.exists() and self.path.parent.name == "build":
            return self.path.parent.parent / pdf.name
        return pdf


def _float(value: str) -> float:
    return float(value) if value else 0.0


def load_layout(path: str | Path) -> Layout:
    path = Path(path)
    boxes: list[Box] = []
    grading: list[Grading] = []
    sizes: dict[int, tuple[float, float]] = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            kind = row["kind"]
            if kind == "grading":
                grading.append(Grading(row["question"], row["part"], _float(row["error_budget"]),
                                       _float(row["weight"]), row["bonus"] == "1"))
                continue
            page = int(row["page"])
            if kind == "page":
                sizes[page] = (_float(row["w"]), _float(row["h"]))
                continue
            boxes.append(Box(page, row["question"], row["part"], kind, row["label"],
                             _float(row["x"]), _float(row["y"]), _float(row["w"]),
                             _float(row["h"]), row["correct"] == "1"))
    if not sizes:
        raise ValueError(f"{path}: no page rows; is this a layout file from the student build?")

    qr = [b for b in boxes if b.kind == "qr" and b.page == 1]
    code = parse_code(qr[0].label) if qr else None
    if code is None:
        raise ValueError(f"{path}: cannot read the exam id from the page 1 QR row")
    width, height = sizes[1]
    if any(abs(w - width) > 0.1 or abs(h - height) > 0.1 for w, h in sizes.values()):
        raise ValueError(f"{path}: pages of different sizes are not supported")
    markers: dict[int, list[int]] = {}
    for b in boxes:
        if b.kind == "marker":
            markers.setdefault(b.page, []).append(int(b.label))
    if set(markers) != set(sizes) or any(sorted(ids) != [0, 1, 2, 3] for ids in markers.values()):
        raise ValueError(f"{path}: every page needs the four corner markers 0-3")
    return Layout(path=path, exam=code.exam, version=code.version, width=width, height=height,
                  n_pages=max(sizes), boxes=boxes, grading=grading, legacy_qr=code.legacy)
