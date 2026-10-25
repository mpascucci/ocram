"""Rebuild the calibration sheet shipped with the package (plan/5-calibration.md):
omr/calibration/calibration.pdf and calibration.omr.csv, from calibration.tex.

    python omr/make_calibration.py

Needs latexmk and Ghostscript. One page, put together from the PDF as pdfTeX writes it:
- the font samples of the "as built" column stay as pdfTeX embeds them;
- those of the "rewritten" column come from a Ghostscript copy (fonts embedded again as CFF);
- every other text (instructions, labels) becomes an image, so that it prints whatever
  the printer does with fonts;
- markers, QR code, boxes, bubbles, outline and line samples stay vector graphics.
Run it again when the style (omr/latex/heading_modern.tex) changes.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from omr.layout import load_layout  # noqa: E402
from omr.printconfig import rewrite_fonts  # noqa: E402

PACKAGE = Path(__file__).resolve().parent
CAL = PACKAGE / "calibration"
TEXT_DPI = 600   # the instructions as an image
PT_PER_MM = 72 / 25.4


def cells(layout, rewritten: bool) -> list[pymupdf.Rect]:
    """Rectangles (points) of the font samples of one column, with a little room."""
    return [pymupdf.Rect(b.x - 0.5, b.y - 0.5, b.x + b.w + 0.5, b.y + b.h + 0.5) * PT_PER_MM
            for b in layout.boxes_on(1, "cal-font") if b.label.startswith("gs-") == rewritten]


def remove_text(page: pymupdf.Page, keep: list[pymupdf.Rect]) -> None:
    """Remove the text outside `keep`, leaving graphics and images."""
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                r = pymupdf.Rect(span["bbox"])
                if not any(k.contains(pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)) for k in keep):
                    mid = (r.y0 + r.y1) / 2   # the middle of the line only: neighbours stay
                    page.add_redact_annot(pymupdf.Rect(r.x0, mid - 1, r.x1, mid + 1), fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)


def text_image(pdf: Path, samples: list[pymupdf.Rect]) -> pymupdf.Pixmap:
    """The page's text without the font samples, on a transparent background."""
    doc = pymupdf.open(pdf)
    page = doc[0]
    page.add_redact_annot(page.rect, fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED, text=pymupdf.PDF_REDACT_TEXT_NONE)
    for r in samples:
        page.add_redact_annot(r, fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    return page.get_pixmap(dpi=TEXT_DPI, alpha=True)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="omr-cal-") as tmp:
        tmp = Path(tmp)
        shutil.copy2(CAL / "calibration.tex", tmp)
        env = dict(os.environ, TEXINPUTS=os.pathsep.join(["", str(PACKAGE), os.environ.get("TEXINPUTS", "")]))
        proc = subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "calibration.tex"], cwd=tmp, env=env,
                              capture_output=True, text=True)
        if proc.returncode:
            sys.exit(proc.stdout[-3000:])
        pdf = tmp / "calibration.pdf"
        doc = pymupdf.open(pdf)
        if len(doc) != 1:
            sys.exit(f"the sheet has {len(doc)} pages, expected 1: shorten it")
        layout = load_layout(tmp / "calibration.omr.csv")
        built, rewritten = cells(layout, False), cells(layout, True)
        rewrite_fonts(pdf, tmp / "gs.pdf")
        gs = pymupdf.open(tmp / "gs.pdf")
        text = text_image(pdf, built + rewritten)
        page = doc[0]
        remove_text(page, built)
        for r in rewritten:
            page.show_pdf_page(r, gs, 0, clip=r)
        page.insert_image(page.rect, pixmap=text)
        doc.save(CAL / "calibration.pdf", garbage=4, deflate=True)
        shutil.copy2(tmp / "calibration.omr.csv", CAL / "calibration.omr.csv")
    print(f"wrote {CAL / 'calibration.pdf'} and calibration.omr.csv")


if __name__ == "__main__":
    main()
