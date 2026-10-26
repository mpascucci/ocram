"""Print calibration (omr/calibrate.py, omr/printconfig.py) on synthetic scans of the
calibration sheet: fonts that print as boxes, faint outlines, marked bubbles."""

import os

import cv2
import numpy as np
import pymupdf
import pytest

from omr import calibrate, printconfig
from omr.align import PX_PER_MM
from omr.bubbles import Bubble, classify
from omr.scanio import write_png
from synth import scan_page


def tofu(img: np.ndarray, box) -> None:
    """A font sample printed as empty boxes, like a printer that can't use the font."""
    x0, y0 = round((box.x - 0.3) * PX_PER_MM), round((box.y - 0.3) * PX_PER_MM)
    x1, y1 = round((box.x + box.w + 0.3) * PX_PER_MM), round((box.y + box.h + 0.3) * PX_PER_MM)
    img[y0:y1, x0:x1] = 255
    step, x = round(2.6 * PX_PER_MM), x0
    while x + step < x1:
        cv2.rectangle(img, (x, y0 + 4), (x + step - 8, y1 - 4), 30, 3)
        x += step


def faint(img: np.ndarray, ref: np.ndarray, box, amount: float) -> None:
    """Printed outlines lighter than on screen (a weak printer)."""
    x0, y0 = round((box.x - 1) * PX_PER_MM), round((box.y - 1) * PX_PER_MM)
    x1, y1 = round((box.x + box.w + 1) * PX_PER_MM), round((box.y + box.h + 1) * PX_PER_MM)
    patch = img[y0:y1, x0:x1].astype(np.float32)
    img[y0:y1, x0:x1] = (255 - (255 - patch) * amount).astype(np.uint8)


def fake_scan(path, broken: set[str] = frozenset(), faint_outlines: bool = False, cross_big: bool = True,
              seed: int = 3, hide_qr: bool = False) -> None:
    """A scan of the sheet filled in; the fonts in `broken` print as boxes in the "as built" column;
    `hide_qr`: the QR code not printed (unreadable)."""
    layout = calibrate.sheet_layout()
    rng = np.random.default_rng(seed)
    img = calibrate.render(calibrate.SHEET_PDF, 1, layout)
    ref = img.copy()
    if hide_qr:
        q = layout.qr_box(1)
        img[round((q.y - 1) * PX_PER_MM):round((q.y + q.h + 1) * PX_PER_MM),
            round((q.x - 1) * PX_PER_MM):round((q.x + q.w + 1) * PX_PER_MM)] = 255
    for b in layout.boxes_on(1, "cal-font"):
        if b.label.split("-")[0] in broken:
            tofu(img, b)
    for b in layout.boxes_on(1, "cal-bubble"):
        cx, cy = (round(v * PX_PER_MM) for v in b.center())
        if b.label.startswith(("fill", "cross")):
            cv2.circle(img, (cx, cy), round(1.6 * PX_PER_MM), 40, -1)
        if b.label.startswith("cross"):
            r = round((3.6 if cross_big else 1.4) * PX_PER_MM)
            for s in (1, -1):
                cv2.line(img, (cx - r, cy - s * r), (cx + r, cy + s * r), 40, 5)
    if faint_outlines:
        for b in layout.boxes_on(1, "cal-outline") + layout.boxes_on(1, "cal-line"):
            faint(img, ref, b, 0.35)
    scanned, _ = scan_page(img, rng)
    doc = pymupdf.open()
    ok, png = cv2.imencode(".png", scanned)
    page = doc.new_page(width=595.28, height=841.89)
    page.insert_image(page.rect, stream=png.tobytes())
    doc.save(path)


def test_sheet_matches_settings():
    layout = calibrate.sheet_layout()
    assert layout.exam == "omr-calibration" and layout.n_pages == 1
    assert len(layout.boxes_on(1, "cal-outline")) == len(printconfig.OUTLINES)
    assert len(layout.boxes_on(1, "cal-line")) == len(printconfig.LINES)
    fonts = {b.label for b in layout.boxes_on(1, "cal-font")}
    samples = {f"{f}{s}" for f in [*printconfig.FONTS, "code"] for s in ("", "-bold")}
    assert fonts == samples | {f"gs-{s}" for s in samples}   # as built, and rewritten by Ghostscript
    # the sheet's only text is the font samples: the rest is an image
    doc = pymupdf.open(calibrate.SHEET_PDF)
    assert len(doc) == 1 and doc[0].get_images()
    spans = [s for b in doc[0].get_text("dict")["blocks"] for line in b.get("lines", []) for s in line["spans"]]
    assert {s["text"].strip() for s in spans} <= {"Q1 0123 @ àé fill", "Q1 0123 @ àé ﬁll", "Q1 0123 @ àé", "Q1",
                                                   "0123", "@", "àé", "fill", "ﬁll", ""}
    # the fonts of the samples: the text fonts and the code font, in both columns
    names = {f[3].split("+")[-1] for f in doc[0].get_fonts()}
    assert {n.split("-")[0] for n in names} == {"LibertinusSerif", "NewCM10", "DejaVuSansMono"}
    # the QR code drawn into the square: the scan finds the sheet by it
    from omr.align import read_qr
    assert read_qr(calibrate.render(calibrate.SHEET_PDF, 1, layout), layout) == "omr-calibration/1"


def test_good_print(tmp_path):
    scan = tmp_path / "scan.pdf"
    fake_scan(scan)
    cal = calibrate.read_calibration(scan, gs_available=True)
    assert set(cal.pages) == {1} and len(cal.fonts) == 12
    assert all(cal.font_ok(p, s) for (p, s) in cal.fonts), calibrate.report(cal)
    assert (cal.config.font, cal.config.embedding) == ("libertinus", "as-built")
    t = cal.config.thresholds()
    sample = [Bubble(b.box, b.fill, b.outside) for b in cal.bubbles.values()]
    classify(sample, t)
    assert {b.box.label: b.cls for b in sample}["cross-1"] == "crossed"
    assert all(b.cls == "filled" for b in sample if b.box.label.startswith("fill"))
    assert not [w for w in cal.warnings if "bubbles" in w or "circles" in w], cal.warnings


def test_broken_font_and_faint_outlines(tmp_path):
    scan = tmp_path / "scan.pdf"
    fake_scan(scan, broken={"libertinus"}, faint_outlines=True)
    cal = calibrate.read_calibration(scan, gs_available=True)
    assert not cal.font_ok(1, "libertinus") and cal.font_ok(1, "newcm")
    assert cal.font_ok(2, "libertinus")
    # the first font that printed as built, before any rewritten by Ghostscript
    assert (cal.config.font, cal.config.embedding) == ("newcm", "as-built")
    assert cal.config.outline > 0 and cal.config.line > 0   # darker than the default


def test_only_rewritten_fonts_print(tmp_path):
    scan = tmp_path / "scan.pdf"
    fake_scan(scan, broken={"libertinus", "newcm"})
    cal = calibrate.read_calibration(scan, gs_available=True)
    assert (cal.config.font, cal.config.embedding) == ("libertinus", "ghostscript")
    cal = calibrate.read_calibration(scan, gs_available=False)
    assert cal.config.embedding == "image" and any("not installed" in w for w in cal.warnings)


def test_everything_broken_and_small_cross(tmp_path):
    scan = tmp_path / "scan.pdf"
    fake_scan(scan, broken={"libertinus", "newcm", "code"}, cross_big=False)
    cal = calibrate.read_calibration(scan, gs_available=False)
    assert cal.config.embedding == "image"
    assert any("X larger" in w for w in cal.warnings)


def test_unreadable_qr_code(tmp_path):
    """The sheet is still found by its markers, with a warning about the print or scan quality."""
    scan = tmp_path / "scan.pdf"
    fake_scan(scan, hide_qr=True)
    cal = calibrate.read_calibration(scan, gs_available=True)
    assert set(cal.pages) == {1} and any("QR code" in w and "did not read" in w for w in cal.warnings)
    ok = tmp_path / "ok.pdf"
    fake_scan(ok)
    assert not any("QR code" in w for w in calibrate.read_calibration(ok, gs_available=True).warnings)


def test_not_a_calibration_scan(tmp_path):
    img = np.full((3508, 2480), 250, np.uint8)
    write_png(tmp_path / "blank.png", img)
    with pytest.raises(ValueError, match="calibration sheet not found"):
        calibrate.read_calibration(tmp_path / "blank.png", gs_available=True)


def test_config_roundtrip_and_typst(tmp_path, monkeypatch):
    monkeypatch.setenv("OMR_CONFIG", str(tmp_path / "gui.toml"))
    assert printconfig.load() is None
    cfg = printconfig.PrintConfig(printer="Office Ricoh", date="2026-10-24T16:00", font="newcm",
                                  embedding="ghostscript", outline=3, line=2, filled_min=0.3,
                                  warnings=["it's faint"],
                                  benchmark=[{"model": "m:2b", "task": "cursive", "error": 0.1, "seconds": 3.0,
                                              "text": "line one\nline 'two'"}])
    assert printconfig.save(cfg) == tmp_path / "print.toml"
    back = printconfig.load()
    assert back.printer == "Office Ricoh" and back.font == "newcm" and back.outline == 3
    assert back.filled_min == 0.3 and back.benchmark[0]["model"] == "m:2b" and len(back.warnings) == 1
    assert printconfig.typst_inputs(back) == {"font": "New Computer Modern", "box-gray": "#4B5563",
                                              "rule-gray": "#6B7280", "outline": "0.6"}
    assert printconfig.typst_inputs(None) == {}


def test_rasterize(tmp_path):
    out = tmp_path / "img.pdf"
    printconfig.rasterize(calibrate.SHEET_PDF, out, dpi=100)
    doc = pymupdf.open(out)
    assert len(doc) == 1 and not doc[0].get_fonts() and doc[0].get_images()


@pytest.mark.skipif(printconfig.ghostscript() is None, reason="Ghostscript not installed")
def test_rewrite_fonts(tmp_path):
    out = tmp_path / "gs.pdf"
    printconfig.rewrite_fonts(calibrate.SHEET_PDF, out)
    # same formats as Typst embeds (CFF, TrueType), but every font object written again: the
    # "as built" column too (Typst's own objects are named ...-Identity-H)
    fonts = pymupdf.open(out)[0].get_fonts()
    assert {f[1] for f in fonts} == {"cid", "ttf"} and not any(f[3].endswith("-Identity-H") for f in fonts)


def test_benchmark_with_fake_model(tmp_path):
    scan = tmp_path / "scan.pdf"
    fake_scan(scan)
    cal = calibrate.read_calibration(scan, gs_available=True)

    class Fake:
        def chat_image(self, model, prompt, image, schema=None):
            if schema:
                return ('{"first_name": "MARY ANNE", "last_name": "OCONNOR", '
                        '"identifier": "S26104578"}', 1.5)
            return "This software is going to make grading your exams child's play!", 2.0

    rows = calibrate.benchmark(cal, ["fake:2b"], Fake(), log=lambda s: None)
    by_task = {r["task"]: r for r in rows}
    assert 0 < by_task["capitals"]["error"] < 0.05 and by_task["cursive"]["error"] == 0
    assert by_task["cursive"]["seconds"] == 2.0
