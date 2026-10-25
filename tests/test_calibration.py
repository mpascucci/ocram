"""Print calibration (omr/calibrate.py, omr/printconfig.py) on synthetic scans of the
calibration sheet: fonts that print as boxes, faint outlines, marked bubbles."""

import os
import re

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
              seed: int = 3) -> None:
    """A scan of the sheet filled in; the fonts in `broken` print as boxes in the "as built" column."""
    layout = calibrate.sheet_layout()
    rng = np.random.default_rng(seed)
    img = calibrate.render(calibrate.SHEET_PDF, 1, layout)
    ref = img.copy()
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
    samples = {f"{f}-{s}" for f in printconfig.FONTS for s in ("serif", "serif-bold", "sans", "sans-bold")} \
        | {"code", "code-bold"}
    assert fonts == samples | {f"gs-{s}" for s in samples}   # as built, and rewritten by Ghostscript
    # the sheet's only text is the font samples: the rest is an image
    doc = pymupdf.open(calibrate.SHEET_PDF)
    assert len(doc) == 1 and doc[0].get_images()
    spans = [s for b in doc[0].get_text("dict")["blocks"] for line in b.get("lines", []) for s in line["spans"]]
    assert {s["text"].strip() for s in spans} <= {"Q1 0123 @ àé fill", "Q1 0123 @ àé ﬁll", "Q1", "0123", "@",
                                                   "àé", "fill", "ﬁll", ""}
    assert {f[1] for f in doc[0].get_fonts()} == {"pfa", "cff"}
    tex = (calibrate.SHEET_DIR / "calibration.tex").read_text(encoding="utf-8")
    for key in ("first_name", "last_name", "email", "cursive"):
        assert calibrate.TRUTH[key] in tex
    # the outline samples of the sheet are those of the settings, in the same order
    samples = re.findall(r"\\caloutline\{(\d)\}\{(\w+)\}\{([\d.]+pt)\}", tex)
    assert [(c, w) for _, c, w in samples] == printconfig.OUTLINES
    assert re.findall(r"\\calline\{\d\}\{(\w+)\}", tex) == printconfig.LINES


def test_good_print(tmp_path):
    scan = tmp_path / "scan.pdf"
    fake_scan(scan)
    cal = calibrate.read_calibration(scan, gs_available=True)
    assert set(cal.pages) == {1} and len(cal.fonts) == 28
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
    assert not cal.font_ok(1, "libertinus-serif") and cal.font_ok(1, "texgyre-serif")
    assert cal.font_ok(2, "libertinus-serif")
    # the first font that printed as built, before any rewritten by Ghostscript
    assert (cal.config.font, cal.config.embedding) == ("texgyre", "as-built")
    assert cal.config.outline > 0 and cal.config.line > 0   # darker than the default


def test_only_rewritten_fonts_print(tmp_path):
    scan = tmp_path / "scan.pdf"
    fake_scan(scan, broken={"libertinus", "texgyre", "latinmodern"})
    cal = calibrate.read_calibration(scan, gs_available=True)
    assert (cal.config.font, cal.config.embedding) == ("libertinus", "ghostscript")
    cal = calibrate.read_calibration(scan, gs_available=False)
    assert cal.config.embedding == "image" and any("not installed" in w for w in cal.warnings)


def test_everything_broken_and_small_cross(tmp_path):
    scan = tmp_path / "scan.pdf"
    fake_scan(scan, broken={"libertinus", "texgyre", "latinmodern", "code"}, cross_big=False)
    cal = calibrate.read_calibration(scan, gs_available=False)
    assert cal.config.embedding == "image"
    assert any("X larger" in w for w in cal.warnings)


def test_not_a_calibration_scan(tmp_path):
    img = np.full((3508, 2480), 250, np.uint8)
    write_png(tmp_path / "blank.png", img)
    with pytest.raises(ValueError, match="calibration sheet not found"):
        calibrate.read_calibration(tmp_path / "blank.png", gs_available=True)


def test_config_roundtrip_and_latex(tmp_path, monkeypatch):
    monkeypatch.setenv("OMR_CONFIG", str(tmp_path / "gui.toml"))
    assert printconfig.load() is None
    cfg = printconfig.PrintConfig(printer="Office Ricoh", date="2026-10-24T16:00", font="texgyre",
                                  embedding="ghostscript", outline=3, line=2, filled_min=0.3,
                                  warnings=["it's faint"],
                                  benchmark=[{"model": "m:2b", "task": "cursive", "error": 0.1, "seconds": 3.0,
                                              "text": "line one\nline 'two'"}])
    assert printconfig.save(cfg) == tmp_path / "print.toml"
    back = printconfig.load()
    assert back.printer == "Office Ricoh" and back.font == "texgyre" and back.outline == 3
    assert back.filled_min == 0.3 and back.benchmark[0]["model"] == "m:2b" and len(back.warnings) == 1
    build = tmp_path / "build"
    out = printconfig.write_latex(build, back)
    text = out.read_text(encoding="utf-8")
    assert r"\usepackage{tgpagella}" in text and "4B5563" in text and "6B7280" in text
    assert printconfig.write_latex(build, None) is None and not out.exists()


def test_rasterize(tmp_path):
    out = tmp_path / "img.pdf"
    printconfig.rasterize(calibrate.SHEET_PDF, out, dpi=100)
    doc = pymupdf.open(out)
    assert len(doc) == 1 and not doc[0].get_fonts() and doc[0].get_images()


@pytest.mark.skipif(printconfig.ghostscript() is None, reason="Ghostscript not installed")
def test_rewrite_fonts(tmp_path):
    out = tmp_path / "gs.pdf"
    printconfig.rewrite_fonts(calibrate.SHEET_PDF, out)
    assert all(f[1] == "cff" for f in pymupdf.open(out)[0].get_fonts())   # the "as built" column too


def test_benchmark_with_fake_model(tmp_path):
    scan = tmp_path / "scan.pdf"
    fake_scan(scan)
    cal = calibrate.read_calibration(scan, gs_available=True)

    class Fake:
        def chat_image(self, model, prompt, image, schema=None):
            if schema:
                return ('{"first_name": "MARY ANNE", "last_name": "OCONNOR", '
                        '"email": "MARYANNE.OCONNOR26@GMAIL.COM"}', 1.5)
            return "This software is going to make grading your exams child's play!", 2.0

    rows = calibrate.benchmark(cal, ["fake:2b"], Fake(), log=lambda s: None)
    by_task = {r["task"]: r for r in rows}
    assert 0 < by_task["capitals"]["error"] < 0.05 and by_task["cursive"]["error"] == 0
    assert by_task["cursive"]["seconds"] == 2.0
