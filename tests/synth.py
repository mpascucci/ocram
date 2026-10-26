"""Synthetic "scans" of filled-in exams, for testing without real exams.

Renders pages of an exam copies PDF, writes fake answers on them (letters in the name
boxes, filled bubbles, scribbles in answer areas), then distorts them like a
copier would: small rotation, shift, scale and perspective, blur, noise and
JPEG artefacts. Each output image comes with the true transform from the
reference raster to the scan, so alignment can be checked independently.

Also runnable, to produce a demo working folder for the correction app:

    python tests/synth.py --out ~/Downloads/omr-demo

By default: the exam template (one question of each kind) built with Typst, 3
copies, the first two printed with the student's name, the last one with the name
written by hand (identified by the local model). --layout uses an exam already
built instead; --copies and --named change the counts.

(demos go in Downloads: local, not synced by OneDrive)
"""

import argparse
import math
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from omr.align import PX_PER_MM, REF_DPI, ref_size  # noqa: E402
from omr.layout import Layout, load_layout  # noqa: E402
from omr.printing import make_print_pdf  # noqa: E402
from omr.scanio import write_png  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from handwriting import as_students, demo_class_list, demo_students, fill_print_pdf  # noqa: E402


@dataclass(eq=False)
class FakeScan:
    image: np.ndarray
    copy: int | None        # None for pages that aren't exam pages
    page: int | None
    truth: np.ndarray | None  # 3x3, reference pixels -> scan pixels
    kind: str = "page"      # page | blank | extra-writing


def render(pdf: pymupdf.Document, index: int) -> np.ndarray:
    pix = pdf[index].get_pixmap(dpi=REF_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w].copy()


def scribble(img: np.ndarray, x: float, y: float, w: float, h: float, rng: np.random.Generator) -> None:
    """Handwriting-like strokes inside a box (mm)."""
    x0, y0, x1, y1 = (round(v * PX_PER_MM) for v in (x, y, x + w, y + h))
    for _ in range(rng.integers(1, 4)):
        n = rng.integers(8, 30)
        xs = np.linspace(x0 + 5, x0 + rng.uniform(0.3, 0.95) * (x1 - x0), n)
        ys = rng.uniform(y0 + 0.3 * (y1 - y0), y1 - 4, n)
        pts = np.stack([xs, ys], axis=1).astype(np.int32)
        cv2.polylines(img, [pts], False, int(rng.integers(20, 80)), thickness=int(rng.integers(2, 4)))


def fill_in(img: np.ndarray, layout: Layout, page: int, rng: np.random.Generator) -> None:
    """Write fake answers on an aligned page."""
    for b in layout.boxes_on(page):
        if b.kind in ("firstname", "lastname") and int(b.label) <= 6:
            cx, cy = (round(v * PX_PER_MM) for v in (b.x + 0.6, b.y + b.h - 1))
            cv2.putText(img, chr(65 + rng.integers(0, 26)), (cx, cy), cv2.FONT_HERSHEY_SIMPLEX,
                        1.4, 30, 3)
        elif b.kind in ("identifier", "answer-area"):
            scribble(img, b.x, b.y, b.w, b.h, rng)
        elif b.kind in ("choice", "multichoice") and rng.random() < 0.4:
            cx, cy = (round(v * PX_PER_MM) for v in b.center())
            cv2.circle(img, (cx, cy), round(1.6 * PX_PER_MM), 25, -1)


def write_identity(img: np.ndarray, layout: Layout, first: str, last: str, identifier: str) -> None:
    """Capital letters in the name boxes and the identifier on its line (page 1)."""
    for kind, text in (("firstname", first), ("lastname", last)):
        boxes = sorted(layout.boxes_on(1, kind), key=lambda b: int(b.label))
        for b, ch in zip(boxes, text.upper()):
            if ch != " ":
                cv2.putText(img, ch, (round((b.x + 0.6) * PX_PER_MM), round((b.y + b.h - 1) * PX_PER_MM)),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.4, 30, 3)
    (line,) = layout.boxes_on(1, "identifier")
    cv2.putText(img, identifier.upper(), (round((line.x + 2) * PX_PER_MM), round((line.y + line.h - 2) * PX_PER_MM)),
                cv2.FONT_HERSHEY_SIMPLEX, 1.6, 30, 3)


def mark_bubbles(img: np.ndarray, layout: Layout, page: int, filled: set[tuple[str, str, str]],
                 crossed: set[tuple[str, str, str]] = frozenset()) -> None:
    """Fill bubbles (question, part, label); crossed ones are filled, then crossed out
    with an X extending beyond the bubble."""
    px = lambda v: round(v * PX_PER_MM)
    for b in layout.boxes_on(page):
        key = (b.question, b.part, b.label)
        if b.kind not in ("choice", "multichoice") or key not in filled | crossed:
            continue
        cx, cy = b.center()
        cv2.circle(img, (px(cx), px(cy)), px(1.6), 30, -1)
        if key in crossed:
            for s in (1, -1):
                cv2.line(img, (px(cx - 3.6), px(cy - s * 3.6)), (px(cx + 3.6), px(cy + s * 3.6)), 40, 5)


def random_transform(shape: tuple[int, int], rng: np.random.Generator, upside_down: bool) -> np.ndarray:
    """Reference pixels -> scan pixels: rotation up to 2 degrees, shift up to 3 mm,
    scale +-1.5%, and a little perspective."""
    h, w = shape
    angle = math.radians(rng.uniform(-2, 2) + (180 if upside_down else 0))
    scale = rng.uniform(0.985, 1.015)
    tx, ty = rng.uniform(-3, 3, 2) * PX_PER_MM
    c, s = math.cos(angle) * scale, math.sin(angle) * scale
    cx, cy = w / 2, h / 2
    affine = np.array([[c, -s, cx - c * cx + s * cy + tx],
                       [s, c, cy - s * cx - c * cy + ty],
                       [0, 0, 1]])
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = cv2.perspectiveTransform(src.reshape(-1, 1, 2), affine).reshape(-1, 2)
    dst += rng.uniform(-1, 1, (4, 2)) * PX_PER_MM  # perspective: corners move up to 1 mm
    return cv2.getPerspectiveTransform(src, dst.astype(np.float32))


def degrade(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.5, 1.0))
    img = np.clip(img + rng.normal(0, 6, img.shape), 0, 255).astype(np.uint8)
    _, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(60, 90))])
    return cv2.imdecode(jpg, cv2.IMREAD_GRAYSCALE)


def scan_page(ref: np.ndarray, rng: np.random.Generator, upside_down: bool = False) -> tuple[np.ndarray, np.ndarray]:
    truth = random_transform(ref.shape, rng, upside_down)
    scanned = cv2.warpPerspective(ref, truth, (ref.shape[1], ref.shape[0]), borderValue=245)
    return degrade(scanned, rng), truth


def blank_page(shape: tuple[int, int], rng: np.random.Generator, writing: bool) -> np.ndarray:
    img = np.full(shape, 250, np.uint8)
    if writing:
        for _ in range(6):
            scribble(img, 30, rng.uniform(40, 200), 140, 30, rng)
    return degrade(img, rng)


def make_fake_scans(layout: Layout, print_pdf: Path, copies: int, rng: np.random.Generator,
                    missing: set[tuple[int, int]] = frozenset(), duplicates: set[tuple[int, int]] = frozenset(),
                    upside_down: set[tuple[int, int]] = frozenset(), blanks: int = 0,
                    extra_writing: int = 0, scribble: bool = True) -> list[FakeScan]:
    """Scans of the copies of `print_pdf` (scribble: add random fake answers first)."""
    pdf = pymupdf.open(print_pdf)
    scans: list[FakeScan] = []
    for copy in range(1, copies + 1):
        for page in range(1, layout.n_pages + 1):
            if (copy, page) in missing:
                continue
            ref = render(pdf, (copy - 1) * layout.n_pages + page - 1)
            if scribble:
                fill_in(ref, layout, page, rng)
            for _ in range(2 if (copy, page) in duplicates else 1):
                img, truth = scan_page(ref, rng, upside_down=(copy, page) in upside_down)
                scans.append(FakeScan(img, copy, page, truth))
    shape = ref_size(layout)[::-1]
    scans += [FakeScan(blank_page(shape, rng, False), None, None, None, "blank") for _ in range(blanks)]
    scans += [FakeScan(blank_page(shape, rng, True), None, None, None, "extra-writing")
              for _ in range(extra_writing)]
    return scans


def make_exam(out: Path, layout_file: str | None) -> tuple[Path, Layout]:
    """The demo exam in the working folder `out`: by default a new exam from the package's
    template (one question of each kind), built; with `layout_file`, that exam as already
    built (its .typ, proof-reading exam PDF and items file next to the layout file)."""
    from omr.examfolder import BUILD, STYLE, STYLE_SOURCE, ExamInfo, init_exam
    if layout_file is None:
        from omr.gui.common import build
        exam = init_exam(out, "demo_CS101-F26.typ", ExamInfo("CS101", "Introduction to Programming", "Midterm",
                                                              "Fall", 2026))
        for key in (False, True):
            build(exam, key)(print, lambda *a: None)
        return exam, load_layout(out / BUILD / f"{exam.stem}.omr.csv")
    given = load_layout(layout_file)
    (out / BUILD).mkdir(parents=True, exist_ok=True)
    stem = given.path.name.removesuffix(".omr.csv")
    exam = given.path.with_name(stem + ".typ")
    for f in (exam, given.pdf_path()):
        shutil.copy2(f, out / f.name)
    for f in (given.path, given.path.with_name(stem + ".items.json")):
        shutil.copy2(f, out / BUILD / f.name)
    shutil.copy2(STYLE_SOURCE, out / BUILD / STYLE)
    return out / exam.name, load_layout(out / BUILD / given.path.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, help="the demo working folder (new): exam files, snapshot, scans/")
    parser.add_argument("--copies", type=int, default=3)
    parser.add_argument("--named", type=int, help="copies printed with the student's name "
                        "(default: all but the last, whose student writes it by hand)")
    parser.add_argument("--layout", help="an exam already built (its layout file) instead of the template")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    from omr import snapshot
    from omr.examfolder import BUILD, CLASS_LIST, save_class_list
    from omr.printing import write_copies
    named = args.copies - 1 if args.named is None else min(args.named, args.copies)
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} is not empty: choose a new folder for the demo")
    # a working folder as the generation app leaves it: the class list (identifiers: email
    # addresses), source and PDFs at the root, the style and the layout file in build/, the
    # exam copies PDF in export/, the snapshot
    out.mkdir(parents=True, exist_ok=True)
    students = demo_students(args.copies, args.seed)
    save_class_list(out, demo_class_list(students, args.seed), "Email")
    exam, layout = make_exam(out, args.layout)
    per_copy: list = as_students(students[:named])
    per_copy += [None] * (args.copies - named)
    print_pdf = out / "export" / f"{exam.stem}_copies_to_print.pdf"
    print_pdf.parent.mkdir(exist_ok=True)
    make_print_pdf(layout, layout.pdf_path(), args.copies, print_pdf, students=per_copy if named else None)
    if named:
        write_copies(out / BUILD / "copies.csv", per_copy)
    filled = fill_print_pdf(layout, print_pdf, exam, students, args.copies, out, seed=args.seed, named=named)
    snap = snapshot.make(out, exam, layout, print_pdf, args.copies, named, out / CLASS_LIST)
    rng = np.random.default_rng(args.seed)
    missing = (min(2, args.copies), 2)
    upside = (1, min(3, layout.n_pages))
    scans = make_fake_scans(layout, filled, args.copies, rng, missing={missing},
                            upside_down={upside}, blanks=1, extra_writing=1, scribble=False)
    order = rng.permutation(len(scans))
    for n, i in enumerate(order):
        write_png(out / "scans" / f"{n + 1:04d}.png", scans[i].image)
    print(f"{out}:\n  {exam.name}, {exam.stem}.pdf, {exam.stem}_solutions.pdf  the exam; build/: style, layout file\n"
          f"  {snap.name}  the snapshot (the exam as printed)\n"
          f"  export/     exam.toml, the exam copies PDF ({args.copies} numbered copies, "
          f"{named} with the name printed: build/copies.csv)\n"
          f"  filled.pdf  the copies filled in by fake students (handwriting fonts; "
          f"{args.copies - named} with the name written by hand)\n"
          f"  scans/      {len(scans)} fake scans (copy {missing[0]} page {missing[1]} missing, copy {upside[0]} "
          f"page {upside[1]} upside down, 1 blank, 1 page of extra writing)\n"
          f"  {CLASS_LIST}  {len(students)} students (2 without a sheet; one with an email outside the university domain)\n"
          f"  truth.json  who wrote which copy, and their multiple-choice answers")


if __name__ == "__main__":
    main()
