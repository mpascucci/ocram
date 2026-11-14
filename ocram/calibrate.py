"""Print and scan calibration (plan/5-calibration.md): read the scan of the
calibration sheet, propose print settings (ocram/printconfig.py), and benchmark the
identification models on the two handwriting samples.

The sheet (ocram/calibration/) is prebuilt, one page: the handwriting, the bubbles to
mark, the outline samples, and the font samples as Typst embeds them. Its other text is
an image.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from .align import PX_PER_MM, REF_DPI, align, crop_mm, read_qr, warp
from .bubbles import Bubble, classify, measure
from .ident import PROMPT as IDENT_PROMPT, SCHEMA as IDENT_SCHEMA, id_crop, levenshtein, parse_reading
from .layout import Layout, load_layout
from .ollama import Ollama
from .printconfig import FONTS, LINES, OUTLINES, PrintConfig
from .qrcodes import parse_code
from .reference import Reference
from .scanio import read_images

SHEET_DIR = Path(__file__).resolve().parent / "calibration"
SHEET_PDF = SHEET_DIR / "calibration.pdf"
SHEET_LAYOUT = SHEET_DIR / "calibration.omr.csv"
# what the sheet asks to write (passed to calibration.typ by ocram/make_calibration.py)
TRUTH = {"first_name": "MARY ANNE", "last_name": "O'CONNOR", "identifier": "S26104578",
         "cursive": "This software is going to make grading your exams child's play!"}

FONT_MATCH = 0.6      # correlation with the PDF rendering above this: the sample printed correctly
VISIBLE_SHARE = 0.9   # an outline is visible enough at this share of the default's contrast on screen
SCALE_WARN = 0.015    # printed scale off by more than this: warn (fit to page)
WARP_WARN_MM = 0.5
PAPER = {"A4": (210.0, 297.0), "Letter": (215.9, 279.4)}


@dataclass
class Calibration:
    """What the scan shows, and the settings proposed from it."""
    scan: Path
    pages: dict[int, np.ndarray]                 # aligned pages of the sheet
    fonts: dict[str, float]                      # sample -> correlation with the PDF
    outlines: list[float]                        # contrast of each outline sample (OUTLINES order)
    lines: list[float]                           # same, answer lines (LINES order)
    outline_target: float
    line_target: float
    bubbles: dict[str, Bubble]                   # label -> measures (relative to the empty ones)
    squares: dict[str, Bubble]                   # the checkboxes, the same (relative to the empty squares)
    warnings: list[str] = field(default_factory=list)
    config: PrintConfig = field(default_factory=PrintConfig)

    def font_ok(self, sample: str) -> bool:
        return self.fonts.get(sample, 0.0) >= FONT_MATCH


def sheet_layout() -> Layout:
    return load_layout(SHEET_LAYOUT)


def render(pdf: Path, page: int, layout: Layout) -> np.ndarray:
    with pymupdf.open(pdf) as doc:
        pix = doc[page - 1].get_pixmap(dpi=REF_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w]
    w, h = round(layout.width * PX_PER_MM), round(layout.height * PX_PER_MM)
    return cv2.resize(img, (w, h)) if img.shape != (h, w) else img.copy()


def aligned_pages(scan: Path, layout: Layout, warnings: list[str]) -> dict[int, np.ndarray]:
    """Pages of the calibration sheet found in the scan, aligned; geometry warnings."""
    pages: dict[int, np.ndarray] = {}
    paper = _paper_size(scan)
    for n, gray in enumerate(read_images(scan), 1):
        a = align(gray, layout)
        if a is None:
            continue
        img = warp(gray, a, layout)
        code = parse_code(read_qr(img, layout) or "")
        if code is None and not pages and layout.n_pages == 1:
            # the corner markers found it: the sheet, but its QR code didn't read, as an exam
            # page would then not be recognised
            warnings.append("the QR code at the bottom right did not read: exam pages like this would not be "
                            "recognised. Print darker (toner) and scan at 300 dpi in grayscale, then calibrate again")
            code = parse_code(f"{layout.exam}/1")
        if code is None or code.exam != layout.exam or code.page in pages:
            continue
        pages[code.page] = img
        if len(a.markers) < 4:
            warnings.append(f"page {code.page}: only {len(a.markers)} corner markers found (corner cut off?)")
        if a.error_mm > WARP_WARN_MM:
            warnings.append(f"page {code.page}: alignment error {a.error_mm:.2f} mm (paper not flat, or a "
                            "phone photo with strong perspective?)")
        if paper and n <= len(paper) and paper[n - 1]:
            # scan pixels per mm are known (PDF rendered at 300 dpi of a known paper size):
            # the transform's scale is then the printed scale, inverted
            scale = 1 / float(np.sqrt(abs(np.linalg.det(a.transform[:2, :2]))))
            if abs(scale - 1) > SCALE_WARN:
                warnings.append(f"page {code.page}: printed at {scale:.1%} of its size: turn off \"fit to page\" "
                                "(or scaling) in the print dialog, and print at 100%")
    return pages


def _paper_size(scan: Path) -> list[bool] | None:
    """For a PDF scan: whether each page has a standard paper size (then its scale means
    something; a phone scan app crops the page to whatever it detects)."""
    if scan.suffix.lower() != ".pdf":
        return None
    with pymupdf.open(scan) as doc:
        sizes = [(p.rect.width / 72 * 25.4, p.rect.height / 72 * 25.4) for p in doc]
    return [any(abs(min(w, h) - a) < 3 and abs(max(w, h) - b) < 3 for a, b in PAPER.values()) for w, h in sizes]


def font_score(scan: np.ndarray, ref: np.ndarray, box) -> float:
    """Correlation of a font sample in the scan with its rendering (small shifts allowed)."""
    tpl = crop_mm(ref, box.x, box.y, box.w, box.h, pad=0.5).astype(np.float32)
    area = crop_mm(scan, box.x, box.y, box.w, box.h, pad=2.0).astype(np.float32)
    if tpl.size == 0 or area.shape[0] < tpl.shape[0] or area.shape[1] < tpl.shape[1] or tpl.std() < 1:
        return 0.0
    tpl, area = (cv2.GaussianBlur(x, (0, 0), 1.5) for x in (tpl, area))
    return float(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED).max())


def contrast(img: np.ndarray, ref: np.ndarray, box) -> float:
    """How dark a printed outline is: paper minus the darkest pixels of a band around
    where the rendering has ink, as a share of white."""
    r = crop_mm(ref, box.x, box.y, box.w, box.h, pad=1.0)
    s = crop_mm(img, box.x, box.y, box.w, box.h, pad=1.0)
    band = cv2.dilate((r < 245).astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
    if not band.any() or s.shape != r.shape:
        return 0.0
    paper = float(np.percentile(s[~band], 75)) if (~band).any() else 255.0
    return max(0.0, (paper - float(np.percentile(s[band], 10))) / 255)


def read_calibration(scan: Path) -> Calibration:
    """Measure the scan of the calibration sheet and propose print settings."""
    layout = sheet_layout()
    warnings: list[str] = []
    pages = aligned_pages(scan, layout, warnings)
    if 1 not in pages:
        raise ValueError(f"{scan.name}: page 1 of the calibration sheet not found (markers or QR code not "
                         "readable). Scan the printed calibration sheet at 300 dpi.")
    refs = {1: render(SHEET_PDF, 1, layout)}

    fonts = {b.label: font_score(pages[1], refs[1], b) for b in layout.boxes_on(1, "cal-font")}

    def by_label(kind: str):
        return sorted(layout.boxes_on(1, kind), key=lambda b: int(b.label))
    outlines = [contrast(pages[1], refs[1], b) for b in by_label("cal-outline")]
    lines = [contrast(pages[1], refs[1], b) for b in by_label("cal-line")]
    outline_target = contrast(refs[1], refs[1], by_label("cal-outline")[0])
    line_target = contrast(refs[1], refs[1], by_label("cal-line")[0])

    blank = Reference(layout, SHEET_PDF).page(1)

    def marks(kind: str) -> dict[str, Bubble]:
        """Circles or squares, relative to the empty ones of the same shape."""
        found = {b.label: measure(pages[1], blank, b) for b in layout.boxes_on(1, kind)}
        base_fill = float(np.median([b.fill for k, b in found.items() if k.startswith("empty")]))
        base_out = float(np.median([b.outside for k, b in found.items() if k.startswith("empty")]))
        for b in found.values():
            b.fill, b.outside = b.fill - base_fill, b.outside - base_out
        return found

    cal = Calibration(scan, pages, fonts, outlines, lines, outline_target, line_target, marks("cal-bubble"),
                      marks("cal-square"), warnings)
    cal.config = propose(cal)
    return cal


def _lightest_visible(values: list[float], target: float) -> int:
    for i, v in enumerate(values):
        if v >= VISIBLE_SHARE * target:
            return i
    return len(values) - 1


def choose_font(cal: Calibration) -> tuple[str, str]:
    """(font, embedding): the first font of the sheet (printconfig.FONTS: Libertinus, New
    Computer Modern) that printed as built; else the pages as images. A font counts with the
    code font, regular and bold."""
    for name in FONTS:
        if all(cal.font_ok(s) for s in [name, f"{name}-bold", "code", "code-bold"]):
            return name, "as-built"
    cal.warnings.append("no font printed correctly: exams will be printed as images (larger files)")
    return "libertinus", "image"


def _marks(cal: Calibration) -> list[tuple[str, Bubble]]:
    """Every mark of the sheet with its name: circles ("fill-1") and squares ("square fill-1")."""
    return ([(k, b) for k, b in cal.bubbles.items()]
            + [(f"square {k}", b) for k, b in cal.squares.items()])


def _kind(name: str) -> str:
    return name.removeprefix("square ").split("-")[0]   # fill, cross or empty


def bubble_thresholds(cal: Calibration) -> dict:
    """Thresholds between the marks filled, crossed and left empty on the sheet, circles and
    squares together (the reading uses one set for both); the defaults where the marks don't
    separate the classes."""
    d = PrintConfig()
    group = lambda kind: [b for k, b in _marks(cal) if _kind(k) == kind]
    filled, crossed, empty = group("fill"), group("cross"), group("empty")
    out = {"filled_min": d.filled_min, "empty_max": d.empty_max, "cross_outside": d.cross_outside}
    if min(b.fill for b in filled) < 0.15:
        cal.warnings.append("some circles or squares to fill look almost empty: fill them completely with a dark "
                            "pen and scan again (default bubble thresholds kept)")
        return out
    circles = [b for k, b in cal.bubbles.items() if _kind(k) == "fill"]
    squares = [b for k, b in cal.squares.items() if _kind(k) == "fill"]
    if squares and min(b.fill for b in squares) < 0.5 * min(b.fill for b in circles):
        # ticked, not filled: the threshold from the circles, filled as the instructions say
        cal.warnings.append("the squares to fill have much less ink than the circles (ticked?): fill them "
                            "completely, as the instructions on the exam say, and scan again")
        filled = circles
    out["filled_min"] = round(min(max(0.6 * min(b.fill for b in filled), 0.15), 0.5), 3)
    out["empty_max"] = round(min(max(max(b.fill for b in empty) + 0.05, 0.05), out["filled_min"] / 2), 3)
    lo = max(b.outside for b in filled + empty)
    hi = min(b.outside for b in crossed)
    if hi > lo + 0.01:
        out["cross_outside"] = round(min(max((lo + hi) / 2, 0.02), 0.2), 3)
    else:
        cal.warnings.append("the crossed-out circles or squares can't be told from the filled ones: draw the X "
                            "larger, beyond the mark (default cross-out threshold kept)")
    # check: the sheet's own marks read as intended with these thresholds
    wrong = [k for k, cls in _classified(cal, out) if cls != EXPECTED[_kind(k)]]
    if wrong:
        cal.warnings.append(f"marks not read as intended with the new thresholds: {', '.join(wrong)}")
    return out


EXPECTED = {"fill": "filled", "cross": "crossed", "empty": "empty"}


def _classified(cal: Calibration, thresholds: dict) -> list[tuple[str, str]]:
    """(name, class) of every mark of the sheet with these thresholds."""
    named = [(k, Bubble(b.box, b.fill, b.outside)) for k, b in _marks(cal)]
    classify([b for _, b in named], thresholds)
    return [(k, b.cls) for k, b in named]


def propose(cal: Calibration) -> PrintConfig:
    font, embedding = choose_font(cal)
    t = bubble_thresholds(cal)
    outline = _lightest_visible(cal.outlines, cal.outline_target)
    line = _lightest_visible(cal.lines, cal.line_target)
    if cal.outlines[outline] < VISIBLE_SHARE * cal.outline_target:
        cal.warnings.append("even the darkest outline sample is faint in the scan: check the toner and the "
                            "scanner's contrast (grayscale, not black and white)")
    return PrintConfig(date=datetime.now().isoformat(timespec="minutes"), scan=str(cal.scan), font=font,
                       embedding=embedding, outline=outline, line=line, filled_min=t["filled_min"],
                       empty_max=t["empty_max"], cross_outside=t["cross_outside"], warnings=list(cal.warnings))


FONT_NAMES = {"libertinus": "Libertinus", "newcm": "New Computer Modern", "code": "code"}
EMBEDDING_NAMES = {"as-built": "as built", "image": "pages printed as images"}


def _fonts_line(cal: Calibration) -> str:
    """Which fonts printed, by name; the failed samples of each."""
    bad: dict[str, list[str]] = {}
    for sample, v in cal.fonts.items():
        if v < FONT_MATCH:
            name, _, style = sample.partition("-")
            bad.setdefault(name, []).append(style.replace("-", " ") or "regular")
    good = [FONT_NAMES[n] for n in FONT_NAMES if n not in bad]
    if not bad:
        return "all printed correctly"
    return ("printed correctly: " + (", ".join(good) or "none") + "; not printed correctly: "
            + "; ".join(f"{FONT_NAMES[n]} ({', '.join(styles)})" for n, styles in bad.items()))


def _readable_line(values: list[float], target: float, chosen: int) -> str:
    """The sample chosen, numbered as printed on the sheet (1 = lightest)."""
    if values[chosen] >= VISIBLE_SHARE * target:
        return f"can be read, choosing thickness {chosen + 1}"
    return f"faint even at the darkest ({chosen + 1}): see the warnings"


def report(cal: Calibration) -> list[str]:
    """The measures and the proposal, as lines of text."""
    c = cal.config
    lines = [f"Fonts: {_fonts_line(cal)}",
             f"Outlines: {_readable_line(cal.outlines, cal.outline_target, c.outline)}",
             f"Answer lines: {_readable_line(cal.lines, cal.line_target, c.line)}"]
    classes = dict(_classified(cal, c.thresholds()))
    measures = dict(_marks(cal))
    for square in (False, True):
        for kind, what in (("fill", "Filled"), ("cross", "Crossed")):
            group = [k for k in classes if k.startswith("square ") == square and _kind(k) == kind]
            right = sum(classes[k] == EXPECTED[kind] for k in group)
            lines.append(f"{what} {'squares' if square else 'circles'}: correctly read {right}/{len(group)} "
                         "(fill/outside: " + ", ".join(f"{measures[k].fill:.2f}/{measures[k].outside:.3f}"
                                                        for k in group) + ")")
    lines.append(f"Proposed font: {FONT_NAMES[c.font]}, {EMBEDDING_NAMES[c.embedding]}")
    colour, width = OUTLINES[c.outline]
    lines.append(f"Other settings: outlines #{colour} {width}, answer lines #{LINES[c.line]}, bubbles filled "
                 f"≥ {c.filled_min:.2f}, empty < {c.empty_max:.2f}, crossed outside ≥ {c.cross_outside:.3f}")
    lines += [f"warning: {w}" for w in cal.warnings]
    return lines


# -- benchmark ---------------------------------------------------------------------

def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def char_error(read: str, truth: str) -> float:
    """Character error rate of a reading (0 = perfect), ignoring case and spacing."""
    a, b = _norm(read), _norm(truth)
    return levenshtein(a, b) / max(len(b), 1)


def cursive_crop(page1: np.ndarray, layout: Layout) -> np.ndarray:
    (area,) = [b for b in layout.boxes_on(1, "answer-area")]
    return crop_mm(page1, area.x - 4, area.y - 2, area.w + 8, area.h + 4)


def benchmark(cal: Calibration, models: list[str], ollama: Ollama, id_dpi: int = 150,
              log: Callable[[str], None] = print) -> list[dict]:
    """Each model on the identification block (the identification prompt) and on the
    cursive sample (the transcription prompt): character error rate and seconds."""
    from .assist import transcribe
    layout = sheet_layout()
    page1 = cal.pages[1]
    rows: list[dict] = []
    truth_id = " | ".join([TRUTH["first_name"], TRUTH["last_name"], TRUTH["identifier"]])
    for model in models:
        log(f"{model}: identification block...")
        start = time.time()
        try:
            raw, seconds = ollama.chat_image(model, IDENT_PROMPT, id_crop(page1, layout, id_dpi), IDENT_SCHEMA)
            reading = parse_reading(raw) or {}
            text = " | ".join([reading.get("first_name", ""), reading.get("last_name", ""), reading.get("identifier", "")])
            rows.append({"model": model, "task": "capitals", "error": round(char_error(text, truth_id), 3),
                         "seconds": round(seconds, 1), "text": text})
        except Exception as e:  # a model that fails is reported, the others still run
            rows.append({"model": model, "task": "capitals", "error": 1.0,
                         "seconds": round(time.time() - start, 1), "text": f"failed: {e}"})
        log(f"{model}: cursive sample...")
        start = time.time()
        try:
            text, seconds, _ = transcribe(ollama, model, cursive_crop(page1, layout))
            rows.append({"model": model, "task": "cursive", "error": round(char_error(text, TRUTH["cursive"]), 3),
                         "seconds": round(seconds, 1), "text": text})
        except Exception as e:
            rows.append({"model": model, "task": "cursive", "error": 1.0,
                         "seconds": round(time.time() - start, 1), "text": f"failed: {e}"})
    return rows
