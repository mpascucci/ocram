"""Print settings from the calibration (plan/5-calibration.md): one setup per user,
in print.toml next to the GUI settings (%APPDATA%\\omr on Windows, ~/.config/omr
elsewhere; with OMR_CONFIG set, next to that file).

What they change: the exam font and how fonts are embedded in the exam copies PDF, the
outline colours and thickness (through build/latex/omr-print.tex, read by the
style), and the bubble reading thresholds (recorded in the snapshot's exam.json).
"""

import os
import shutil
import subprocess
import tempfile
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pymupdf

from .bubbles import CROSS_OUTSIDE, EMPTY_MAX, FILLED_MIN

# font sets: the LaTeX that loads them (serif text, sans headings)
FONTS = {"libertinus": r"\usepackage{libertinus}",
         "texgyre": r"\usepackage{tgpagella}\usepackage{tgheros}",
         "latinmodern": r"\usepackage{lmodern}"}
# how fonts reach the printer: as pdfTeX embeds them, rewritten by Ghostscript, or
# every page as an image
EMBEDDINGS = ("as-built", "ghostscript", "image")
IMAGE_DPI = 400
# outline samples of the calibration sheet, lightest first: (colour, thickness);
# the first one is the style's default
OUTLINES = [("9CA3AF", "0.4pt"), ("9CA3AF", "0.8pt"), ("6B7280", "0.6pt"), ("4B5563", "0.6pt"),
            ("1F2937", "0.6pt")]
LINES = ["D1D5DB", "9CA3AF", "6B7280", "4B5563"]
LATEX_FILE = "latex/omr-print.tex"   # in build/


@dataclass
class PrintConfig:
    printer: str = ""
    scanner: str = ""
    date: str = ""          # when the calibration was saved
    scan: str = ""          # the calibration scan it came from
    font: str = "libertinus"
    embedding: str = "as-built"
    outline: int = 0        # index in OUTLINES
    line: int = 0           # index in LINES
    filled_min: float = FILLED_MIN
    empty_max: float = EMPTY_MAX
    cross_outside: float = CROSS_OUTSIDE
    warnings: list[str] = field(default_factory=list)
    benchmark: list[dict] = field(default_factory=list)   # model, task, error, seconds, text

    def thresholds(self) -> dict:
        return {"filled_min": self.filled_min, "empty_max": self.empty_max, "cross_outside": self.cross_outside}

    def latex(self) -> str:
        colour, width = OUTLINES[self.outline]
        return ("% Print settings from the calibration (omr calibrate), written by the generation app:\n"
                "% font, outline colours and thickness. Delete this file to use the style's defaults.\n"
                f"\\providecommand{{\\omrfont}}{{{FONTS[self.font]}}}\n"
                f"\\providecommand{{\\omrboxgray}}{{{colour}}}\n"
                f"\\providecommand{{\\omrrulegray}}{{{LINES[self.line]}}}\n"
                f"\\providecommand{{\\omroutline}}{{{width}}}\n")

    def summary(self) -> str:
        colour, width = OUTLINES[self.outline]
        return (f"font {self.font} ({self.embedding}), outlines #{colour} {width}, lines #{LINES[self.line]}, "
                f"bubbles filled ≥ {self.filled_min:.2f}, empty < {self.empty_max:.2f}, "
                f"crossed outside ≥ {self.cross_outside:.3f}")


def path() -> Path:
    if os.environ.get("OMR_CONFIG"):
        return Path(os.environ["OMR_CONFIG"]).with_name("print.toml")
    base = Path(os.environ["APPDATA"]) if os.name == "nt" and os.environ.get("APPDATA") else Path.home() / ".config"
    return base / "omr" / "print.toml"


def load() -> PrintConfig | None:
    """The saved calibration; None if there is none (or it can't be read)."""
    try:
        data = tomllib.loads(path().read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    cfg = PrintConfig()
    for key, default in asdict(PrintConfig()).items():
        value = data.get(key, default)
        if isinstance(default, float) and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = float(value)
        if type(value) is type(default):
            setattr(cfg, key, value)
    if cfg.font not in FONTS:
        cfg.font = "libertinus"
    if cfg.embedding not in EMBEDDINGS:
        cfg.embedding = "as-built"
    cfg.outline = min(max(cfg.outline, 0), len(OUTLINES) - 1)
    cfg.line = min(max(cfg.line, 0), len(LINES) - 1)
    return cfg


def _toml(value) -> str:
    if isinstance(value, str):
        return "'" + value.replace("'", "’") + "'" if "\n" not in value else "'''" + value.replace("'", "’") + "'''"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.4f}"
    if isinstance(value, list):
        return "[" + ", ".join(_toml(v) for v in value) + "]"
    return str(value)


def save(cfg: PrintConfig) -> Path:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# omr print settings, from the calibration (Settings tab of the correction app)"]
    data = asdict(cfg)
    bench = data.pop("benchmark")
    lines += [f"{key} = {_toml(value)}" for key, value in data.items()]
    for row in bench:
        lines += ["", "[[benchmark]]"] + [f"{k} = {_toml(v)}" for k, v in row.items()]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def write_latex(build: Path, cfg: PrintConfig | None) -> Path | None:
    """build/latex/omr-print.tex from the calibration; removed without one (the style's
    defaults then apply)."""
    out = build / LATEX_FILE
    if cfg is None:
        out.unlink(missing_ok=True)
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(cfg.latex(), encoding="utf-8")
    return out


# -- embedding in the exam copies PDF ---------------------------------------------------------

def ghostscript() -> str | None:
    for name in ("gs", "gswin64c", "gswin32c"):
        if found := shutil.which(name):
            return found
    return None


def rewrite_fonts(pdf: Path, out: Path) -> None:
    """The PDF with its fonts rewritten by Ghostscript (embedded again as CFF)."""
    gs = ghostscript()
    if gs is None:
        raise RuntimeError("Ghostscript not found: install it, or calibrate again to print as images")
    proc = subprocess.run([gs, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite",
                           f"-sOutputFile={out}", str(pdf)], capture_output=True, text=True)
    if proc.returncode or not out.exists():
        raise RuntimeError(f"Ghostscript failed on {pdf.name}: {proc.stderr.strip()[:300]}")


def rasterize(pdf: Path, out: Path, dpi: int = IMAGE_DPI) -> None:
    """Every page as one image (no fonts left), same page size."""
    src = pymupdf.open(pdf)
    doc = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        new = doc.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=pix.tobytes("jpeg", jpg_quality=92))
    doc.save(out, garbage=4, deflate=True)


def prepared_pdf(pdf: Path, embedding: str, tmp: Path) -> Path:
    """The proof-reading exam PDF as it should go into the exam copies PDF, for this embedding."""
    if embedding == "as-built":
        return pdf
    out = tmp / f"{pdf.stem}-{embedding}.pdf"
    (rewrite_fonts if embedding == "ghostscript" else rasterize)(pdf, out)
    return out


def temp_dir() -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory(prefix="omr-print-")
