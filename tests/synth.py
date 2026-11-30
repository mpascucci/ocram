"""Synthetic "scans" of filled-in exams, for testing without real exams.

Renders pages of an exam copies PDF, writes fake answers on them (letters in the name
boxes, filled bubbles, scribbles in answer areas), then distorts them like a
copier would: small rotation, shift, scale and perspective, blur, noise and
JPEG artefacts. Each output image comes with the true transform from the
reference raster to the scan, so alignment can be checked independently.

Also runnable, to produce a demo working folder for the correction app:

    python tests/synth.py --out ~/Downloads/ocram-demo

By default: the exam template (one question of each kind) built with Typst, 3
copies, the first two printed with the student's name, the last one with the name
written by hand (identified by the local model). --layout uses an exam already
built instead; --copies and --named change the counts. --graded also reads the
scans (no model: every name printed, so it implies --named = --copies) and grades
them at random, to look at Results:

    python tests/synth.py --out ~/Downloads/ocram-results-demo --copies 18 --graded

--series makes four such exams of one class instead (quiz1, midterm, quiz2, final, each
in its own folder, fully graded, the class average rising), to look at Aggregate:

    python tests/synth.py --out ~/Downloads/ocram-aggregate-demo --copies 18 --series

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
from ocram.align import PX_PER_MM, REF_DPI, ref_size  # noqa: E402
from ocram.layout import Layout, load_layout  # noqa: E402
from ocram.printing import make_print_pdf  # noqa: E402
from ocram.scanio import write_png  # noqa: E402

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


def make_exam(out: Path, layout_file: str | None, info=None, name: str = "demo_CS101-F26.typ") -> tuple[Path, Layout]:
    """The demo exam in the working folder `out`: by default a new exam from the package's
    template (one question of each kind), built (`info`: its ExamInfo, by default CS101 Midterm
    Fall 2026); with `layout_file`, that exam as already built (its .typ, proof-reading exam PDF
    and items file next to the layout file)."""
    from ocram.examfolder import BUILD, STYLE, STYLE_SOURCE, ExamInfo, init_exam
    if layout_file is None:
        from ocram.gui.common import build
        exam = init_exam(out, name, info or ExamInfo("CS101", "Introduction to Programming", "Midterm", "Fall", 2026))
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


def read_and_grade(out: Path, seed: int) -> list[int]:
    """--graded: scan and read as the app does (no model: names printed, no transcription),
    every student confirmed, every answer graded with 0 to its error budget errors in steps of a
    half (X and ~ marks; a truncated geometric distribution: 0 the most likely, each error more
    half as likely; an answer on a separate sheet: the same as a typed score);
    about one sheet in eight graded only in its first half. Returns those sheets."""
    from ocram import grading as g, snapshot
    from ocram.examfolder import CLASS_LIST, read_dir
    from ocram.printing import read_copies
    from ocram.read import run_read
    from ocram.roster import load_roster
    from ocram.scan import run_scan
    from ocram.store import Store
    snap = snapshot.current(out)
    path = snapshot.extract(snap, out)
    info = snapshot.info(snap)
    layout = load_layout(path)
    work = read_dir(out)
    run_scan(layout, work, [out / "scans"], log=lambda _: None, drop_missing=True)
    store = Store(work)
    with store.db:
        store.db.execute("INSERT OR REPLACE INTO meta VALUES ('snapshot', ?)", (snap.name,))
    store.close()
    run_read(layout, work, load_roster(out / CLASS_LIST), source=path.with_name(path.name.removesuffix(".omr.csv") + ".typ"),
             identify_students=False, printed=read_copies(path.parent / "copies.csv"), log=lambda _: None,
             texts=snapshot.item_texts(info), thresholds=info.get("print", {}).get("bubbles"))
    store = Store(work)
    try:
        rng = np.random.default_rng(seed)
        items = g.items(store)
        copies = store.copies()
        partial = sorted(rng.choice(copies, size=max(1, len(copies) // 8), replace=False).tolist())
        with store.db:
            store.db.execute("DELETE FROM marks")   # the reading's automatic marks: the random ones instead
        for c in copies:
            sheet = g.sheet(store, c)
            if sheet and sheet["identifier"]:
                g.confirm_student(store, c, sheet["identifier"])
            for n, item in enumerate(items):
                if g.answer_status(store, c, item) == "absent" or (c in partial and n >= len(items) // 2):
                    continue
                crop = g.crops_of(store, c, item)
                page, x, y = (crop[0]["page"], crop[0]["x"] + 5, crop[0]["y"] + 3) if crop else (1, 20, 20)
                odds = 0.5 ** (np.arange(int(item.error_budget * 2) + 1) / 2)   # by half errors
                halves = int(rng.choice(len(odds), p=odds / odds.sum()))
                if item.separate:   # answered on a separate sheet (no crop): a typed score, as the corrector does
                    lost = halves / 2 / item.error_budget if item.error_budget else 0
                    g.set_manual_score(store, c, item, round(item.weight * (1 - lost), 2))
                    g.set_done(store, c, item)
                    continue
                for kind in ["X"] * (halves // 2) + ["~"] * (halves % 2):
                    g.add_mark(store, c, item, page, x, y, kind)
                g.set_done(store, c, item)
    finally:
        store.close()
    return partial


def grade_without_scans(out: Path, seed: int, percents: dict[int, float]) -> None:
    """--series: a results store as Read and Grading would leave it, without scans: the items and the class
    list (Read's own functions), every page of every copy recorded as scanned (no image), the copies confirmed
    from their printed names, every answer done with a typed score: around the copy's percent (`percents`,
    {copy: %}), the scores varying from question to question but adding up to it. Enough for Aggregate and
    Results, not for Grading's crops."""
    from ocram import grading as g, snapshot
    from ocram.examfolder import CLASS_LIST, read_dir
    from ocram.printing import read_copies
    from ocram.read import apply_printed, load_items, save_roster
    from ocram.roster import load_roster
    from ocram.store import Store
    snap = snapshot.current(out)
    path = snapshot.extract(snap, out)
    layout = load_layout(path)
    roster = load_roster(out / CLASS_LIST)
    store = Store(read_dir(out))
    try:
        store.bind_exam(layout)
        with store.db:
            store.db.execute("INSERT OR REPLACE INTO meta VALUES ('snapshot', ?)", (snap.name,))
        load_items(store, layout, None, lambda _: None, texts=snapshot.item_texts(snapshot.info(snap)))
        save_roster(store, roster)
        printed = read_copies(path.parent / "copies.csv")
        file_id = store.start_file(out / "scans" / "none", f"series-{out.name}")
        for n, (copy, page) in enumerate((c, p) for c in sorted(printed) for p in range(1, layout.n_pages + 1)):
            store.add_page(file_id, n, "ok", copy=copy, page=page, aligned=True)
        store.finish_file(file_id, len(printed) * layout.n_pages)
        apply_printed(store, printed, roster)
        rng = np.random.default_rng(seed)
        items = g.items(store)
        weights = np.array([0.0 if it.bonus else it.weight for it in items])   # a bonus doesn't count in the percent
        for c in store.copies():
            target = percents[c] / 100
            share = np.clip(target + rng.normal(0, 0.12, len(items)), 0, 1)   # of each question's weight
            for _ in range(50):   # shifted until the weighted sum is the target
                share = np.clip(share + target - (weights @ share) / weights.sum(), 0, 1)
            for item, s in zip(items, share):
                g.set_manual_score(store, c, item, 0.0 if item.bonus else round(item.weight * s, 2))
                g.set_done(store, c, item)
    finally:
        store.close()


# the --series exams: folder, kind, number, date, weight (% of the final score, to type in Aggregate) and offset
# (% above or below the student's final score: rising, so that the class average rises; the weighted offsets add up to 0)
SERIES = [("quiz1", "Quiz", 1, "2026-09-25", 10, -12), ("midterm", "Midterm", None, "2026-10-16", 30, -4),
          ("quiz2", "Quiz", 2, "2026-11-13", 20, 2), ("final", "Final", None, "2026-12-15", 40, 5)]


def series_targets(n: int, rng: np.random.Generator) -> list[float]:
    """The final (weighted) score of each of `n` students, on the A–F scale (A 90, B 80, C 70): about 10% A,
    two C, all the others B; away from the thresholds, so that no rounding changes a letter."""
    a = max(1, round(n / 10))
    targets = [float(v) for v in rng.uniform(91.5, 93.5, a)] + [74.0, 77.5] \
        + [float(v) for v in rng.uniform(81.5, 88.5, n - a - 2)]
    return [targets[i] for i in rng.permutation(n)]


def series_percents(targets: list[float], rng: np.random.Generator) -> list[list[float]]:
    """Per exam of SERIES, each student's percent: the target plus the exam's offset and a little noise, the
    last exam's chosen so that the weighted sum is exactly the target."""
    weights = [s[4] for s in SERIES]
    out = [[0.0] * len(targets) for _ in SERIES]
    for k, t in enumerate(targets):
        for e, s in enumerate(SERIES[:-1]):
            out[e][k] = float(np.clip(t + s[5] + rng.normal(0, 3), 0, 100))
        last = (t * sum(weights) - sum(w * out[e][k] for e, w in enumerate(weights[:-1]))) / weights[-1]
        out[-1][k] = float(np.clip(last, 0, 100))
    return out


def make_series(out: Path, copies: int, seed: int) -> list[str]:
    """--series: the four exams of SERIES, each in its own working folder under `out`, ready for Aggregate:
    the same class (the same students, each with a copy of every exam, every name printed), every sheet
    confirmed and fully graded (`series_percents`: with the weights of SERIES, mostly B, about 10% A, two C), with
    no scans (`grade_without_scans`: fast). Returns a line per exam (its class average)."""
    from ocram import aggregate, snapshot
    from ocram.examfolder import BUILD, CLASS_LIST, ExamInfo, ensure_password_key, save_class_list
    from ocram.printing import write_copies
    students = demo_students(copies, seed, extra_students=0)
    per_copy = as_students(students)
    rng = np.random.default_rng(seed)
    percents = series_percents(series_targets(copies, rng), rng)
    lines = []
    for n, (name, kind, number, date, _, _) in enumerate(SERIES):
        folder = out / name
        folder.mkdir(parents=True)
        save_class_list(folder, demo_class_list(students, seed), "Email")
        info = ExamInfo("CS101", "Introduction to Programming", kind, "Fall", 2026, number, date)
        exam, layout = make_exam(folder, None, info, f"CS101_{name}.typ")
        print_pdf = folder / "export" / f"{exam.stem}_copies_to_print.pdf"
        print_pdf.parent.mkdir(exist_ok=True)
        make_print_pdf(layout, layout.pdf_path(), copies, print_pdf, students=per_copy,
                       password_key=ensure_password_key(folder))
        write_copies(folder / BUILD / "copies.csv", per_copy)
        snapshot.make(folder, exam, layout, print_pdf, copies, copies, folder / CLASS_LIST)
        grade_without_scans(folder, seed + n, {c: percents[n][c - 1] for c in range(1, copies + 1)})
        problem = aggregate.exam_problem(folder)
        if problem:
            lines.append(f"  {name}/  NOT ready for Aggregate: {problem}")
            continue
        scores = [s[3] for s in aggregate.load_exam(folder).students if s[3] is not None]
        lines.append(f"  {name}/  {kind}{f' {number}' if number else ''}, {date}: {len(scores)} graded, "
                     f"class average {sum(scores) / len(scores):.1f}%")
    lines.append(write_attendance(out / "attendance.csv", as_students(students), seed))
    return lines


def write_attendance(path: Path, students: list, seed: int) -> str:
    """--series: an attendance table to import in Aggregate (one value per student, a percent): every student of
    the class, most above 90%, one at 78% and one at 84%. Returns a line for the summary."""
    if len(students) < 8:
        raise ValueError("--series: at least 8 copies (the attendance table sets students 4 and 8)")
    import csv
    rng = np.random.default_rng(seed)
    values = [int(v) for v in rng.integers(91, 101, len(students))]
    values[3], values[7] = 78, 84
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["First name", "Last name", "Email", "Attendance (%)"])
        w.writerows([s.first_name, s.last_name, s.identifier, v] for s, v in zip(students, values))
    return (f"  {path.name}  attendance of the {len(students)} students (most above 90%, "
            f"{students[3].name} 78%, {students[7].name} 84%): import it in Aggregate")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, help="the demo working folder (new): exam files, snapshot, scans/")
    parser.add_argument("--copies", type=int, default=3)
    parser.add_argument("--named", type=int, help="copies printed with the student's name "
                        "(default: all but the last, whose student writes it by hand)")
    parser.add_argument("--no-class-list", action="store_true", help="no class list (and no printed names): "
                        "the students write their names, the corrector types them in the Identification tab")
    parser.add_argument("--unused", type=int, default=0, help="the last copies printed but never scanned "
                        "(students who didn't come): a folder to try the late students of Identification")
    parser.add_argument("--layout", help="an exam already built (its layout file) instead of the template")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--graded", action="store_true", help="also read the scans and grade them at random "
                        "(every name printed; no model): a folder to look at Results")
    parser.add_argument("--series", action="store_true", help="four graded exams of one class (quiz1, midterm, "
                        "quiz2, final: folders in --out, the average rising), to look at Aggregate")
    args = parser.parse_args()
    if args.series:
        out = Path(args.out)
        if out.exists() and any(out.iterdir()):
            sys.exit(f"{out} is not empty: choose a new folder for the demo")
        lines = make_series(out, args.copies, args.seed)
        print(f"{out}: four graded exams of one class ({args.copies} copies each), to add in Aggregate "
              f"(weights {', '.join(f'{s[0]} {s[4]}%' for s in SERIES)}):\n" + "\n".join(lines))
        return
    if args.graded:
        args.named = args.copies
    if args.no_class_list:
        args.named = 0
    from ocram import snapshot
    from ocram.examfolder import BUILD, CLASS_LIST, save_class_list
    from ocram.printing import write_copies
    named = args.copies - 1 if args.named is None else min(args.named, args.copies)
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} is not empty: choose a new folder for the demo")
    # a working folder as the generation app leaves it: the class list (identifiers: email
    # addresses), source and PDFs at the root, the style and the layout file in build/, the
    # exam copies PDF in export/, the snapshot
    out.mkdir(parents=True, exist_ok=True)
    students = demo_students(args.copies, args.seed)
    if not args.no_class_list:
        save_class_list(out, demo_class_list(students, args.seed), "Email")
    exam, layout = make_exam(out, args.layout)
    per_copy: list = as_students(students[:named])
    per_copy += [None] * (args.copies - named)
    print_pdf = out / "export" / f"{exam.stem}_copies_to_print.pdf"
    print_pdf.parent.mkdir(exist_ok=True)
    from ocram.examfolder import ensure_password_key
    make_print_pdf(layout, layout.pdf_path(), args.copies, print_pdf, students=per_copy if named else None,
                   password_key=ensure_password_key(out))
    if named:
        write_copies(out / BUILD / "copies.csv", per_copy)
    filled = fill_print_pdf(layout, print_pdf, exam, students, args.copies, out, seed=args.seed, named=named)
    snap = snapshot.make(out, exam, layout, print_pdf, args.copies, named, out / CLASS_LIST)
    rng = np.random.default_rng(args.seed)
    missing = (min(2, args.copies), 2)
    upside = (1, min(3, layout.n_pages))
    scans = make_fake_scans(layout, filled, args.copies - min(args.unused, args.copies - 1), rng, missing={missing},
                            upside_down={upside}, blanks=1, extra_writing=1, scribble=False)
    order = rng.permutation(len(scans))
    for n, i in enumerate(order):
        write_png(out / "scans" / f"{n + 1:04d}.png", scans[i].image)
    print(f"{out}:\n  {exam.name}, {exam.stem}.pdf, {exam.stem}_solutions.pdf  the exam; build/: style, layout file\n"
          f"  {snap.name}  the snapshot (the exam as printed)\n"
          f"  export/     the exam copies PDF ({args.copies} numbered copies, "
          f"{named} with the name printed: build/copies.csv)\n"
          f"  filled.pdf  the copies filled in by fake students (handwriting fonts; "
          f"{args.copies - named} with the name written by hand)\n"
          f"  scans/      {len(scans)} fake scans (the last {min(args.unused, args.copies - 1)} copies not scanned, "
          f"copy {missing[0]} page {missing[1]} missing, copy {upside[0]} "
          f"page {upside[1]} upside down, 1 blank, 1 page of extra writing)\n"
          f"  {CLASS_LIST}  {len(students)} students (2 without a sheet; one with an email outside the university domain)\n"
          f"  truth.json  who wrote which copy, and their multiple-choice answers")
    if args.graded:
        partial = read_and_grade(out, args.seed)
        print(f"  build/read/  read and graded at random (0 to the error budget errors per answer, few more likely); "
              f"partly graded: copies {', '.join(map(str, partial))}")


if __name__ == "__main__":
    main()
