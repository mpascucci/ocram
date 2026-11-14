"""Draw the boxes of a layout file onto its PDF, to check that they line up.

    python ocram/check_layout.py midterm_CP1-Fall2026.pdf [out.pdf]

Reads <exam>.omr.csv next to the PDF (written by the student build) and
writes <exam>_layout.pdf with every recorded box outlined: identification
boxes in blue, bubbles in green (correct ones filled), answer areas in red,
markers and QR codes in orange. Also prints a summary per page and the
grading items.
"""

import csv
import sys
from collections import Counter
from pathlib import Path

import pymupdf

MM = 72 / 25.4  # PDF points per mm
COLORS = {
    "firstname": (0, 0.3, 1), "lastname": (0, 0.3, 1),
    "identifier": (0, 0.3, 1),
    "choice": (0, 0.6, 0), "multichoice": (0, 0.6, 0),
    "answer-area": (0.9, 0, 0),
    "marker": (1, 0.5, 0), "qr": (1, 0.5, 0),
}


def main(pdf_path: Path, out_path: Path) -> None:
    # next to the PDF, or in the working folder's build/
    csv_path = pdf_path.with_suffix(".omr.csv")
    if not csv_path.exists():
        csv_path = pdf_path.parent / "build" / csv_path.name
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    doc = pymupdf.open(pdf_path)
    counts: dict[int, Counter] = {}
    for row in rows:
        kind = row["kind"]
        if kind in ("grading", "page"):
            continue
        page_no = int(row["page"])
        counts.setdefault(page_no, Counter())[kind] += 1
        x, y, w, h = (float(row[k]) * MM for k in ("x", "y", "w", "h"))
        page = doc[page_no - 1]
        color = COLORS.get(kind, (0.5, 0, 0.5))
        fill = color if row["correct"] == "1" and kind != "answer-area" else None
        page.draw_rect(pymupdf.Rect(x, y, x + w, y + h), color=color, fill=fill,
                       width=0.6, fill_opacity=0.35)
    doc.save(out_path)

    for page_no in sorted(counts):
        print(f"page {page_no}: " + ", ".join(f"{k} {n}" for k, n in sorted(counts[page_no].items())))
    grading = [r for r in rows if r["kind"] == "grading"]
    total = sum(float(r["weight"]) for r in grading if r["bonus"] != "1")
    print(f"{len(grading)} graded items, total weight {total:g}")
    print(f"wrote {out_path}")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    pdf = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) == 3 else pdf.with_name(pdf.stem + "_layout.pdf")
    main(pdf, out)
