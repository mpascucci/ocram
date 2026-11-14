"""Rebuild the calibration sheet shipped with the package (plan/5-calibration.md):
ocram/calibration/calibration.pdf and calibration.omr.csv, from calibration.typ.

    python ocram/make_calibration.py

The samples (fonts, outlines, lines) come from ocram/printconfig.py and the texts to write
from ocram/calibrate.py (TRUTH), passed to the sheet as sys.inputs. One page, put together from
the PDF as Typst writes it:
- the font samples stay as Typst embeds them;
- every other text (instructions, labels) becomes an image, so that it prints whatever
  the printer does with fonts;
- markers, QR code (drawn here into the square the style leaves), boxes, bubbles, outline and
  line samples stay vector graphics.
Run it again when the style (ocram/typst/omr.typ) or the samples change.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

import pymupdf
import typst

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocram.build import write_layout  # noqa: E402
from ocram.calibrate import TRUTH  # noqa: E402
from ocram.layout import load_layout  # noqa: E402
from ocram.printconfig import CODE_FONT, FONTS, LINES, OUTLINES  # noqa: E402
from ocram.printing import draw_qr  # noqa: E402

PACKAGE = Path(__file__).resolve().parent
CAL = PACKAGE / "calibration"
TEXT_DPI = 600   # the instructions as an image
PT_PER_MM = 72 / 25.4


def cells(layout) -> list[pymupdf.Rect]:
    """Rectangles (points) of the font samples, with a little room."""
    return [pymupdf.Rect(b.x - 0.5, b.y - 0.5, b.x + b.w + 0.5, b.y + b.h + 0.5) * PT_PER_MM
            for b in layout.boxes_on(1, "cal-font")]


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
    pix = page.get_pixmap(dpi=TEXT_DPI, alpha=True)
    doc.close()   # Windows can't delete the temporary folder while the file is open
    return pix


def inputs() -> dict[str, str]:
    """The sheet's sys.inputs: what it samples and what it asks to write."""
    return {"calibration": json.dumps({"fonts": FONTS, "code-font": CODE_FONT, "outlines": OUTLINES,
                                       "lines": LINES, "truth": TRUTH})}


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ocram-cal-") as tmp:
        tmp = Path(tmp)
        pdf = tmp / "calibration.pdf"
        source, args = str(CAL / "calibration.typ"), dict(root=str(PACKAGE), sys_inputs=inputs())
        try:
            typst.compile(source, output=str(pdf), **args)
            records = json.loads(typst.query(source, "<omr>", field="value", **args))
        except typst.TypstError as e:
            sys.exit(str(e))
        doc = pymupdf.open(pdf)
        if len(doc) != 1:
            sys.exit(f"the sheet has {len(doc)} pages, expected 1: shorten it")
        write_layout(records, pdf, tmp / "calibration.omr.csv")
        layout = load_layout(tmp / "calibration.omr.csv")
        samples = cells(layout)
        text = text_image(pdf, samples)
        page = doc[0]
        remove_text(page, samples)
        page.insert_image(page.rect, pixmap=text)
        qr = layout.qr_box(1)
        draw_qr(page, qr.label, qr.x, qr.y, qr.w)
        doc.save(CAL / "calibration.pdf", garbage=4, deflate=True)
        doc.close()
        shutil.copy2(tmp / "calibration.omr.csv", CAL / "calibration.omr.csv")
    print(f"wrote {CAL / 'calibration.pdf'} and calibration.omr.csv")


if __name__ == "__main__":
    main()
